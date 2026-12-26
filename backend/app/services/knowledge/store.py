"""File-backed storage for knowledge bases: meta.json + per-KB vectors.db.

Each base lives in its own directory, mirroring how checkpoints.db /
memory.db stay outside the alembic-managed business database:

    data/knowledge/{user_id}/{kb_id}/
        meta.json   - base info, document registry, embedding identity
        vectors.db  - sqlite-vec store (vectors + chunks + metadata)
        files/      - original uploads, kept so the index can be rebuilt

This module owns every piece of shared in-process state for the KB subsystem
(per-KB locks, cached connections, in-flight job registries) plus the meta /
vec0 primitives. Indexing and retrieval live in ``ingest`` / ``retrieval``
and call in here; the graph sidecar lives in ``graph``.
"""

import asyncio
import json
import logging
import sqlite3
from pathlib import Path

import sqlite_vec
from cachetools import LRUCache

from app.core.config import settings
from app.core.exceptions import InvalidInput, NotFound
from app.models import DocStatus
from app.services.scheduling import utcnow

log = logging.getLogger(__name__)


class ConnCache(LRUCache):
    def popitem(self):
        key, conn = super().popitem()
        conn.close()
        return key, conn


# Open connections stay hot for retrieval. Every access happens under the
# per-KB lock, so one check_same_thread=False handle per base is safe;
# eviction must close it, not just drop the reference.
conn_cache: ConnCache = ConnCache(maxsize=16)
# Per-KB async locks; entries are dropped when a base is deleted.
_locks: dict[tuple[int, str], asyncio.Lock] = {}
# In-process indexing jobs; reads use this to detect restart-interrupted
# documents (status stuck at pending/indexing with no live task).
active_docs: set[tuple[int, str, str]] = set()
# In-process graph builds; same restart-detection shape as active_docs.
active_graph: set[tuple[int, str, str]] = set()
active_reindex: set[tuple[int, str]] = set()
# Fire-and-forget indexing tasks; tracked so tests and shutdown can drain them.
background_tasks: set[asyncio.Task] = set()


def spawn(coro) -> None:
    task = asyncio.create_task(coro)
    background_tasks.add(task)
    task.add_done_callback(background_tasks.discard)


def kb_lock(user_id: int, kb_id: str) -> asyncio.Lock:
    key = (user_id, kb_id)
    lock = _locks.get(key)
    if lock is None:
        lock = _locks[key] = asyncio.Lock()
    return lock


def forget_kb(user_id: int, kb_id: str) -> None:
    """Drop per-KB in-process state once the base is deleted."""
    _locks.pop((user_id, kb_id), None)
    evict_conn(user_id, kb_id)


def knowledge_dir(user_id: int) -> Path:
    return settings.data_dir / "knowledge" / str(user_id)


def kb_dir(user_id: int, kb_id: str) -> Path:
    # kb_id is server-generated uuid hex; reject anything path-like.
    if "/" in kb_id or "\\" in kb_id or ".." in kb_id:
        raise InvalidInput("非法知识库 ID")
    return knowledge_dir(user_id) / kb_id


def read_meta(directory: Path) -> dict | None:
    path = directory / "meta.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        log.warning("corrupt knowledge meta: %s", path)
        return None


def write_meta(directory: Path, meta: dict) -> None:
    meta["updated_at"] = utcnow().isoformat()
    tmp = directory / "meta.json.tmp"
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(directory / "meta.json")


def now_iso() -> str:
    return utcnow().isoformat()


def list_base_metas(user_id: int) -> list[dict]:
    """Raw meta scan (no repair); used when freshness of job state is not
    critical, e.g. baking base names into the agent prompt."""
    root = knowledge_dir(user_id)
    if not root.is_dir():
        return []
    metas = []
    for directory in sorted(root.iterdir()):
        meta = read_meta(directory) if directory.is_dir() else None
        if meta:
            metas.append(meta)
    return metas


def sweep_interrupted(meta: dict, user_id: int, kb_id: str) -> bool:
    """Mark docs whose in-process indexing job died (e.g. restart) as error."""
    changed = False
    reindexing = (user_id, kb_id) in active_reindex
    for doc in meta.get("documents", []):
        if doc["status"] not in (DocStatus.PENDING, DocStatus.INDEXING):
            continue
        if reindexing or (user_id, kb_id, doc["id"]) in active_docs:
            continue
        doc["status"] = DocStatus.ERROR
        doc["error"] = "服务重启导致索引中断，请重建索引"
        changed = True
    return changed


def list_bases(user_id: int) -> list[dict]:
    """All base metas, repairing restart-interrupted document statuses."""
    metas = list_base_metas(user_id)
    for meta in metas:
        if sweep_interrupted(meta, user_id, meta["id"]):
            write_meta(kb_dir(user_id, meta["id"]), meta)
    return metas


def load_base(user_id: int, kb_id: str) -> dict:
    """One base's meta; repairs interrupted document statuses on read."""
    directory = kb_dir(user_id, kb_id)
    meta = read_meta(directory)
    if meta is None:
        raise NotFound("知识库不存在")
    if sweep_interrupted(meta, user_id, kb_id):
        write_meta(directory, meta)
    return meta


def find_doc(meta: dict, doc_id: str) -> dict | None:
    return next((d for d in meta.get("documents", []) if d["id"] == doc_id), None)


def doc_path(directory: Path, doc_id: str) -> Path:
    path = next((directory / "files").glob(f"{doc_id}.*"), None)
    if path is None:
        raise ValueError("原始文档文件已丢失，请删除后重新上传")
    return path


def conn(user_id: int, kb_id: str) -> sqlite3.Connection:
    """Cached per-KB handle; callers must hold the KB lock."""
    key = (user_id, kb_id)
    connection = conn_cache.get(key)
    if connection is None:
        connection = sqlite3.connect(
            kb_dir(user_id, kb_id) / "vectors.db", check_same_thread=False
        )
        connection.enable_load_extension(True)
        sqlite_vec.load(connection)
        connection.enable_load_extension(False)
        conn_cache[key] = connection
    return connection


def evict_conn(user_id: int, kb_id: str) -> None:
    connection = conn_cache.pop((user_id, kb_id), None)
    if connection is not None:
        connection.close()


def table_exists(connection: sqlite3.Connection) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'chunks'"
        ).fetchone()
        is not None
    )


def insert_vectors(
    user_id: int,
    kb_id: str,
    doc_id: str,
    doc_name: str,
    pieces: list[str],
    vectors: list[list[float]],
) -> None:
    """Insert precomputed vectors under the lock.

    The slow embedding phase runs outside the lock (uploads must not wait
    on it); the vec0 table is created lazily at the encoder's dimension.
    """
    if not vectors:
        return
    connection = conn(user_id, kb_id)
    connection.execute(
        f"""CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING vec0(
            chunk_id TEXT PRIMARY KEY,
            doc_id TEXT PARTITION KEY,
            embedding float[{len(vectors[0])}] distance_metric=cosine,
            +text TEXT, +doc_name TEXT
        )"""
    )
    connection.executemany(
        "INSERT INTO chunks(chunk_id, doc_id, embedding, text, doc_name) "
        "VALUES (?, ?, ?, ?, ?)",
        [
            (
                f"{doc_id}:{i}",
                doc_id,
                sqlite_vec.serialize_float32(vector),
                piece,
                doc_name,
            )
            for i, (piece, vector) in enumerate(zip(pieces, vectors))
        ],
    )
    connection.commit()


def delete_vectors(user_id: int, kb_id: str, doc_id: str) -> None:
    connection = conn(user_id, kb_id)
    if table_exists(connection):
        connection.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
        connection.commit()


def reset_vectors(user_id: int, kb_id: str) -> None:
    """Drop the vec0 table so reindex can rebuild it at a new dimension."""
    connection = conn(user_id, kb_id)
    connection.execute("DROP TABLE IF EXISTS chunks")
    connection.commit()


def knn(user_id: int, kb_id: str, query_vector: list[float], k: int) -> list[tuple]:
    """Cosine top-k under the KB lock; distance = 1 - similarity.

    chunk_id leads each row so the graph phase can anchor relations to the
    exact vector hit.
    """
    connection = conn(user_id, kb_id)
    if not table_exists(connection):
        return []
    return connection.execute(
        "SELECT chunk_id, text, doc_name, distance FROM chunks "
        "WHERE embedding MATCH ? AND k = ? ORDER BY distance",
        (sqlite_vec.serialize_float32(query_vector), k),
    ).fetchall()
