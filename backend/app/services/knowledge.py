"""Lightweight per-user RAG knowledge bases (no app.db involvement).

Each base lives in its own directory, mirroring how checkpoints.db /
memory.db stay outside the alembic-managed business database:

    data/knowledge/{user_id}/{kb_id}/
        meta.json   - base info, document registry, embedding identity
        vectors.db  - sqlite-vec store (vectors + chunks + metadata)
        files/      - original uploads, kept so the index can be rebuilt

Vectors are computed once at ingest and inserted into a vec0 virtual
table; restarts reopen the database without re-embedding. Query-time
retrieval embeds the query outside the KB lock, then runs a cosine KNN
MATCH under it, exposed to the agent as the search_knowledge tool.

Bases created with graph_enabled also carry a knowledge-graph sidecar
(knowledge_graph): triples are extracted after the vectors commit and the
graph expands the vector hits at search time.
"""

import asyncio
import json
import logging
import shutil
import sqlite3
import uuid
from collections import defaultdict
from pathlib import Path

import sqlite_vec
from cachetools import LRUCache
from fastapi import HTTPException, UploadFile, status
from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import decrypt_secret
from app.db import SessionLocal
from app.models import ModelConfig
from app.services import knowledge_graph as graph
from app.services.files import DOCUMENT_EXTS, extract_text
from app.services.scheduling import utcnow

log = logging.getLogger(__name__)

MAX_BASES_PER_USER = 20
MAX_DOCS_PER_BASE = 200
CHUNK_SIZE = 800
CHUNK_OVERLAP = 120
# Retrieval granularity cap: even 8k-context encoders chunk finer than this.
MAX_CHUNK_CHARS = 1000
# Chinese-aware boundaries: default separators split on spaces, which
# rarely exist in CJK text; sentence punctuation keeps chunks coherent.
SPLIT_SEPARATORS = ["\n\n", "\n", "。", "！", "？", "；", " ", ""]

# Open connections stay hot for retrieval. Every access happens under the
# per-KB lock, so one check_same_thread=False handle per base is safe;
# eviction must close it, not just drop the reference.
class _ConnCache(LRUCache):
    def popitem(self):
        key, conn = super().popitem()
        conn.close()
        return key, conn


_conn_cache: _ConnCache = _ConnCache(maxsize=16)
# Encoder instances are expensive to build (ONNX session load); config
# edits invalidate the entry via updated_at.
_emb_cache: LRUCache = LRUCache(maxsize=4)
_locks: dict[tuple[int, str], asyncio.Lock] = defaultdict(asyncio.Lock)
# In-process indexing jobs; reads use this to detect restart-interrupted
# documents (status stuck at pending/indexing with no live task).
_active_docs: set[tuple[int, str, str]] = set()
# In-process graph builds; same restart-detection shape as _active_docs.
_active_graph: set[tuple[int, str, str]] = set()
_active_reindex: set[tuple[int, str]] = set()
_tasks: set[asyncio.Task] = set()


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def knowledge_dir(user_id: int) -> Path:
    return settings.data_dir / "knowledge" / str(user_id)


def _kb_dir(user_id: int, kb_id: str) -> Path:
    # kb_id is server-generated uuid hex; reject anything path-like.
    if "/" in kb_id or "\\" in kb_id or ".." in kb_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "非法知识库 ID")
    return knowledge_dir(user_id) / kb_id


def _read_meta(kb_dir: Path) -> dict | None:
    path = kb_dir / "meta.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        log.warning("corrupt knowledge meta: %s", path)
        return None


def _write_meta(kb_dir: Path, meta: dict) -> None:
    meta["updated_at"] = utcnow().isoformat()
    tmp = kb_dir / "meta.json.tmp"
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(kb_dir / "meta.json")


def _now_iso() -> str:
    return utcnow().isoformat()


def list_base_metas(user_id: int) -> list[dict]:
    """Raw meta scan (no DB): used by the agent factory and API layer."""
    root = knowledge_dir(user_id)
    if not root.is_dir():
        return []
    metas = []
    for kb_dir in sorted(root.iterdir()):
        meta = _read_meta(kb_dir) if kb_dir.is_dir() else None
        if meta:
            metas.append(meta)
    return metas


async def get_embedding_config(db: AsyncSession) -> ModelConfig | None:
    """Default embedding model config, falling back to the first one."""
    configs = (
        await db.scalars(
            select(ModelConfig)
            .where(ModelConfig.kind == "embedding")
            .order_by(ModelConfig.is_default.desc(), ModelConfig.id)
        )
    ).all()
    return configs[0] if configs else None


def make_embeddings(config: ModelConfig) -> Embeddings:
    # provider="local" runs a vendored ONNX encoder in-process; the registry
    # owns pooling / prefixes / sequence ceiling per model family.
    if config.provider == "local":
        from app.services.local_embeddings import OnnxEmbeddings, get_spec

        return OnnxEmbeddings(get_spec(config.model_name))
    kwargs = {}
    if config.embed_dim:
        kwargs["dimensions"] = config.embed_dim
    # Same construction as services.model_test: raw tokenization disabled
    # so non-OpenAI providers accept the input as-is.
    return OpenAIEmbeddings(
        base_url=config.base_url,
        api_key=decrypt_secret(config.api_key_enc),
        model=config.model_name,
        check_embedding_ctx_length=False,
        **kwargs,
    )


def _max_tokens(config: ModelConfig | None) -> int | None:
    """Sequence ceiling of the encoder, when it has one (local ONNX)."""
    if config is not None and config.provider == "local":
        from app.services.local_embeddings import get_spec

        return get_spec(config.model_name).max_length
    return None


def _embedding_identity(config: ModelConfig) -> dict:
    return {"model_name": config.model_name, "dim": config.embed_dim}


def _embeddings_for(config: ModelConfig) -> Embeddings:
    key = (config.id, config.updated_at.isoformat() if config.updated_at else "")
    emb = _emb_cache.get(key)
    if emb is None:
        emb = make_embeddings(config)
        _emb_cache[key] = emb
    return emb


def _insert_vectors(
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
    conn = _conn(user_id, kb_id)
    conn.execute(
        f"""CREATE VIRTUAL TABLE IF NOT EXISTS chunks USING vec0(
            chunk_id TEXT PRIMARY KEY,
            doc_id TEXT PARTITION KEY,
            embedding float[{len(vectors[0])}] distance_metric=cosine,
            +text TEXT, +doc_name TEXT
        )"""
    )
    conn.executemany(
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
    conn.commit()


def _identity_matches(meta: dict, config: ModelConfig | None) -> bool:
    return config is not None and meta.get("embedding") == _embedding_identity(config)


def _sweep_interrupted(meta: dict, user_id: int, kb_id: str) -> bool:
    """Mark docs whose in-process indexing job died (e.g. restart) as error."""
    changed = False
    reindexing = (user_id, kb_id) in _active_reindex
    for doc in meta.get("documents", []):
        if doc["status"] not in ("pending", "indexing"):
            continue
        if reindexing or (user_id, kb_id, doc["id"]) in _active_docs:
            continue
        doc["status"] = "error"
        doc["error"] = "服务重启导致索引中断，请重建索引"
        changed = True
    return changed


def _find_doc(meta: dict, doc_id: str) -> dict | None:
    return next((d for d in meta.get("documents", []) if d["id"] == doc_id), None)


def _doc_path(kb_dir: Path, doc_id: str) -> Path:
    path = next((kb_dir / "files").glob(f"{doc_id}.*"), None)
    if path is None:
        raise ValueError("原始文档文件已丢失，请删除后重新上传")
    return path


def _conn(user_id: int, kb_id: str) -> sqlite3.Connection:
    """Cached per-KB handle; callers must hold the KB lock."""
    key = (user_id, kb_id)
    conn = _conn_cache.get(key)
    if conn is None:
        conn = sqlite3.connect(
            _kb_dir(user_id, kb_id) / "vectors.db", check_same_thread=False
        )
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
        _conn_cache[key] = conn
    return conn


def _evict_conn(user_id: int, kb_id: str) -> None:
    conn = _conn_cache.pop((user_id, kb_id), None)
    if conn is not None:
        conn.close()


def _table_exists(conn: sqlite3.Connection) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'chunks'"
        ).fetchone()
        is not None
    )


def _delete_vectors(user_id: int, kb_id: str, doc_id: str) -> None:
    conn = _conn(user_id, kb_id)
    if _table_exists(conn):
        conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
        conn.commit()


def _reset_vectors(user_id: int, kb_id: str) -> None:
    """Drop the vec0 table so reindex can rebuild it at a new dimension."""
    conn = _conn(user_id, kb_id)
    conn.execute("DROP TABLE IF EXISTS chunks")
    conn.commit()


def _knn(
    user_id: int, kb_id: str, query_vector: list[float], k: int
) -> list[tuple]:
    """Cosine top-k under the KB lock; distance = 1 - similarity.

    chunk_id leads each row so the graph phase can anchor relations to the
    exact vector hit.
    """
    conn = _conn(user_id, kb_id)
    if not _table_exists(conn):
        return []
    return conn.execute(
        "SELECT chunk_id, text, doc_name, distance FROM chunks "
        "WHERE embedding MATCH ? AND k = ? ORDER BY distance",
        (sqlite_vec.serialize_float32(query_vector), k),
    ).fetchall()


def _splitter(max_tokens: int | None = None) -> RecursiveCharacterTextSplitter:
    # Chinese runs ~1 char/token: keep chunks under the encoder's ceiling
    # (minus prefix/special-token margin) or tails get silently truncated.
    if max_tokens:
        size = min(max_tokens - 50, MAX_CHUNK_CHARS)
        overlap = max(1, size // 7)
    else:
        size, overlap = CHUNK_SIZE, CHUNK_OVERLAP
    return RecursiveCharacterTextSplitter(
        chunk_size=size,
        chunk_overlap=overlap,
        separators=SPLIT_SEPARATORS,
    )


# ---------- base CRUD ----------


async def create_base(
    db: AsyncSession,
    user_id: int,
    name: str,
    description: str,
    graph_enabled: bool = False,
) -> dict:
    config = await get_embedding_config(db)
    if config is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "尚未配置 Embedding 模型，请先在「设置 → 模型配置」中添加",
        )
    if graph_enabled and await graph.get_chat_config(db) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "启用知识图谱需先在「设置 → 模型配置」中添加并设为默认对话模型",
        )
    metas = list_base_metas(user_id)
    if len(metas) >= MAX_BASES_PER_USER:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"知识库数量已达上限 {MAX_BASES_PER_USER}",
        )
    if any(m["name"] == name for m in metas):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"知识库「{name}」已存在"
        )
    kb_id = uuid.uuid4().hex
    kb_dir = _kb_dir(user_id, kb_id)
    (kb_dir / "files").mkdir(parents=True)
    meta = {
        "id": kb_id,
        "name": name,
        "description": description,
        "embedding": _embedding_identity(config),
        "graph_enabled": graph_enabled,
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "documents": [],
    }
    _write_meta(kb_dir, meta)
    return meta


async def update_base(
    db: AsyncSession,
    user_id: int,
    kb_id: str,
    name: str | None,
    description: str | None,
    graph_enabled: bool | None = None,
) -> dict:
    kb_dir = _kb_dir(user_id, kb_id)
    rebuild: list[str] = []
    async with _locks[(user_id, kb_id)]:
        meta = _read_meta(kb_dir)
        if meta is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "知识库不存在")
        if name is not None and name != meta["name"]:
            if any(m["name"] == name for m in list_base_metas(user_id)):
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT, f"知识库「{name}」已存在"
                )
            meta["name"] = name
        if description is not None:
            meta["description"] = description
        if graph_enabled is not None and graph_enabled != (
            meta.get("graph_enabled") is True
        ):
            if graph_enabled:
                if await graph.get_chat_config(db) is None:
                    raise HTTPException(
                        status.HTTP_422_UNPROCESSABLE_CONTENT,
                        "启用知识图谱需先在「设置 → 模型配置」中添加并设为默认对话模型",
                    )
                meta["graph_enabled"] = True
                # Existing documents get their graph built in the background.
                rebuild = [d["id"] for d in meta["documents"] if d["status"] == "done"]
            else:
                meta["graph_enabled"] = False
                await asyncio.to_thread(graph.clear_graph, _conn(user_id, kb_id))
                for doc in meta["documents"]:
                    doc["triples"] = 0
                    doc["graph_error"] = None
        _write_meta(kb_dir, meta)
    for doc_id in rebuild:
        _spawn(_build_doc_graph(user_id, kb_id, doc_id))
    return meta


async def delete_base(user_id: int, kb_id: str) -> None:
    kb_dir = _kb_dir(user_id, kb_id)
    async with _locks[(user_id, kb_id)]:
        if not kb_dir.is_dir():
            raise HTTPException(status.HTTP_404_NOT_FOUND, "知识库不存在")
        _evict_conn(user_id, kb_id)
        await asyncio.to_thread(shutil.rmtree, kb_dir)


# ---------- document ingest ----------


async def add_document(
    db: AsyncSession, user_id: int, kb_id: str, upload: UploadFile
) -> dict:
    kb_dir = _kb_dir(user_id, kb_id)
    config = await get_embedding_config(db)
    async with _locks[(user_id, kb_id)]:
        meta = _read_meta(kb_dir)
        if meta is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "知识库不存在")
        if not _identity_matches(meta, config):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "当前默认 Embedding 模型与建库时不一致，请先重建索引",
            )
        if len(meta["documents"]) >= MAX_DOCS_PER_BASE:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"单库文档数已达上限 {MAX_DOCS_PER_BASE}",
            )
        if (user_id, kb_id) in _active_reindex:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "重建索引进行中，请稍后再上传",
            )
        original = upload.filename or "file"
        ext = Path(original).suffix.lower()
        if ext not in DOCUMENT_EXTS:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"不支持的文件类型 {ext or '(无扩展名)'}，支持：pdf/txt/md/docx",
            )
        limit = settings.max_document_mb * 1024 * 1024
        chunks: list[bytes] = []
        size = 0
        while chunk := await upload.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                raise HTTPException(
                    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    f"文件超过 {settings.max_document_mb}MB 限制",
                )
            chunks.append(chunk)
        data = b"".join(chunks)
        if not data:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "文件为空")
        doc_id = uuid.uuid4().hex
        await asyncio.to_thread(
            (kb_dir / "files" / f"{doc_id}{ext}").write_bytes, data
        )
        doc = {
            "id": doc_id,
            "name": original,
            "size": len(data),
            "chunks": 0,
            "status": "pending",
            "error": None,
            "created_at": _now_iso(),
        }
        meta["documents"].append(doc)
        _write_meta(kb_dir, meta)
    _active_docs.add((user_id, kb_id, doc_id))
    _spawn(_index_document(user_id, kb_id, doc_id))
    return doc


async def _index_document(user_id: int, kb_id: str, doc_id: str) -> None:
    kb_dir = _kb_dir(user_id, kb_id)
    key = (user_id, kb_id, doc_id)
    lock = _locks[(user_id, kb_id)]
    try:
        async with lock:
            meta = _read_meta(kb_dir)
            doc = _find_doc(meta, doc_id) if meta else None
            if doc is None:
                return
            doc["status"] = "indexing"
            _write_meta(kb_dir, meta)
            doc_name = doc["name"]
        # Slow phase (extract / split / embed) runs WITHOUT the lock, so
        # concurrent uploads and sibling index jobs never wait on it.
        async with SessionLocal() as db:
            config = await get_embedding_config(db)
        if config is None:
            raise ValueError("Embedding 模型配置已被删除")
        # Session load is sync CPU work (~0.4s first time): keep it off the
        # event loop or concurrent uploads stall behind it.
        embeddings = await asyncio.to_thread(_embeddings_for, config)
        text = await asyncio.to_thread(extract_text, _doc_path(kb_dir, doc_id))
        if not text.strip():
            raise ValueError("未能从文档中提取到文本内容")
        pieces = _splitter(_max_tokens(config)).split_text(text)
        vectors = await embeddings.aembed_documents(pieces)
        async with lock:
            meta = _read_meta(kb_dir)
            doc = _find_doc(meta, doc_id) if meta else None
            if doc is None:  # deleted while embedding
                return
            await asyncio.to_thread(
                _insert_vectors, user_id, kb_id, doc_id, doc_name, pieces, vectors
            )
            doc["chunks"] = len(pieces)
            doc["status"] = "done"
            doc["error"] = None
            doc["triples"] = 0
            doc["graph_error"] = None
            _write_meta(kb_dir, meta)
            graph_enabled = meta.get("graph_enabled") is True
        # Graph phase: slow LLM extraction runs after the vectors commit, so
        # retrieval never waits on it and failures only cost the graph.
        if graph_enabled:
            await _build_doc_graph(user_id, kb_id, doc_id)
    except Exception as exc:  # noqa: BLE001 - surfaced on the doc card
        async with lock:
            meta = _read_meta(kb_dir)
            doc = _find_doc(meta, doc_id) if meta else None
            if doc is not None:
                doc["status"] = "error"
                doc["error"] = str(exc)[:300]
                _write_meta(kb_dir, meta)
        log.warning("index %s/%s failed: %s", kb_id, doc_id, exc)
    finally:
        _active_docs.discard(key)


async def _build_doc_graph(user_id: int, kb_id: str, doc_id: str) -> None:
    """Graph phase of ingest: extract triples for one document (best-effort).

    Vectors are already searchable when this runs, so any failure only costs
    the graph sidecar and is recorded on the document (graph_error).
    """
    kb_dir = _kb_dir(user_id, kb_id)
    lock = _locks[(user_id, kb_id)]
    key = (user_id, kb_id, doc_id)
    if key in _active_graph:
        return
    _active_graph.add(key)
    try:
        async with lock:
            meta = _read_meta(kb_dir)
            doc = _find_doc(meta, doc_id) if meta else None
            if doc is None or doc["status"] != "done":
                return
            doc_name = doc["name"]
        async with SessionLocal() as db:
            chat_config = await graph.get_chat_config(db)
            emb_config = await get_embedding_config(db)
        if chat_config is None:
            raise ValueError("未配置默认对话模型，无法抽取知识图谱")
        if emb_config is None:
            raise ValueError("Embedding 模型配置已被删除")
        text = await asyncio.to_thread(extract_text, _doc_path(kb_dir, doc_id))
        # Same splitter settings as the vector phase so chunk_id lines up.
        pieces = _splitter(_max_tokens(emb_config)).split_text(text)
        model = await asyncio.to_thread(graph.model_for, chat_config)
        triples = await graph.extract_triples(model, doc_name, pieces)
        async with lock:
            meta = _read_meta(kb_dir)
            doc = _find_doc(meta, doc_id) if meta else None
            if doc is None or meta.get("graph_enabled") is not True:
                return  # deleted or graph disabled while extracting
            count = await asyncio.to_thread(
                graph.upsert, _conn(user_id, kb_id), doc_id, doc_name, pieces, triples
            )
            doc["triples"] = count
            doc["graph_error"] = None
            _write_meta(kb_dir, meta)
    except Exception as exc:  # noqa: BLE001 - surfaced on the doc card
        async with lock:
            meta = _read_meta(kb_dir)
            doc = _find_doc(meta, doc_id) if meta else None
            if doc is not None:
                doc["graph_error"] = str(exc)[:300]
                _write_meta(kb_dir, meta)
        log.warning("graph build %s/%s failed: %s", kb_id, doc_id, exc)
    finally:
        _active_graph.discard(key)


async def delete_document(user_id: int, kb_id: str, doc_id: str) -> None:
    kb_dir = _kb_dir(user_id, kb_id)
    async with _locks[(user_id, kb_id)]:
        meta = _read_meta(kb_dir)
        doc = _find_doc(meta, doc_id) if meta else None
        if doc is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "文档不存在")
        if (kb_dir / "vectors.db").is_file():
            await asyncio.to_thread(_delete_vectors, user_id, kb_id, doc_id)
            await asyncio.to_thread(
                graph.delete_doc_graph, _conn(user_id, kb_id), doc_id
            )
        for file in (kb_dir / "files").glob(f"{doc_id}.*"):
            await asyncio.to_thread(file.unlink)
        meta["documents"] = [
            d for d in meta["documents"] if d["id"] != doc_id
        ]
        _write_meta(kb_dir, meta)


async def reindex_base(db: AsyncSession, user_id: int, kb_id: str) -> None:
    """Re-embed every document with the current default embedding model."""
    config = await get_embedding_config(db)
    if config is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "尚未配置 Embedding 模型，请先在「设置 → 模型配置」中添加",
        )
    kb_dir = _kb_dir(user_id, kb_id)
    async with _locks[(user_id, kb_id)]:
        meta = _read_meta(kb_dir)
        if meta is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "知识库不存在")
        if (user_id, kb_id) in _active_reindex:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "重建索引正在进行中"
            )
        meta["embedding"] = _embedding_identity(config)
        for doc in meta["documents"]:
            doc["status"] = "indexing"
            doc["error"] = None
        _write_meta(kb_dir, meta)
        _evict_conn(user_id, kb_id)
        _active_reindex.add((user_id, kb_id))
    _spawn(_reindex_all(user_id, kb_id))


async def _reindex_all(user_id: int, kb_id: str) -> None:
    kb_dir = _kb_dir(user_id, kb_id)
    lock = _locks[(user_id, kb_id)]
    try:
        async with lock:
            meta = _read_meta(kb_dir)
            if meta is None:
                return
            snapshot = [(d["id"], d["name"]) for d in meta["documents"]]
        async with SessionLocal() as db:
            config = await get_embedding_config(db)
        if config is None:
            raise ValueError("Embedding 模型配置已被删除")
        embeddings = await asyncio.to_thread(_embeddings_for, config)
        async with lock:
            await asyncio.to_thread(_reset_vectors, user_id, kb_id)
        for doc_id, doc_name in snapshot:
            # Embed outside the lock; only the insert + meta update hold it.
            try:
                text = await asyncio.to_thread(
                    extract_text, _doc_path(kb_dir, doc_id)
                )
                if not text.strip():
                    raise ValueError("未能从文档中提取到文本内容")
                pieces = _splitter(_max_tokens(config)).split_text(text)
                vectors = await embeddings.aembed_documents(pieces)
            except Exception as exc:  # noqa: BLE001
                async with lock:
                    meta = _read_meta(kb_dir)
                    doc = _find_doc(meta, doc_id) if meta else None
                    if doc is not None:
                        doc["status"] = "error"
                        doc["error"] = str(exc)[:300]
                        _write_meta(kb_dir, meta)
                continue
            async with lock:
                meta = _read_meta(kb_dir)
                doc = _find_doc(meta, doc_id) if meta else None
                if doc is None:  # deleted during reindex
                    continue
                await asyncio.to_thread(
                    _insert_vectors, user_id, kb_id, doc_id, doc_name, pieces, vectors
                )
                doc["chunks"] = len(pieces)
                doc["status"] = "done"
                doc["error"] = None
                _write_meta(kb_dir, meta)
    except Exception as exc:  # noqa: BLE001
        async with lock:
            meta = _read_meta(kb_dir)
            if meta is not None:
                for doc in meta["documents"]:
                    if doc["status"] == "indexing":
                        doc["status"] = "error"
                        doc["error"] = str(exc)[:300]
                _write_meta(kb_dir, meta)
        log.warning("reindex %s failed: %s", kb_id, exc)
    finally:
        _active_reindex.discard((user_id, kb_id))


# ---------- retrieval ----------


async def search(
    db: AsyncSession,
    user_id: int,
    query: str,
    kb_name: str | None = None,
    k: int = 5,
) -> tuple[list[dict], list[str]]:
    """Cosine top-k across the user's bases; returns (hits, notes)."""
    metas = list_base_metas(user_id)
    notes: list[str] = []
    if not metas:
        return [], ["当前用户还没有知识库，可在「知识库」页面创建并上传文档"]
    if kb_name:
        matched = [m for m in metas if m["name"] == kb_name]
        if not matched:
            names = "、".join(m["name"] for m in metas)
            return [], [f"未找到知识库「{kb_name}」，可用：{names}"]
        metas = matched
    config = await get_embedding_config(db)
    vector_hits: list[dict] = []
    graph_hits: list[dict] = []
    query_vector: list[float] | None = None
    for meta in metas:
        if not meta.get("documents"):
            continue
        if not _identity_matches(meta, config):
            notes.append(
                f"知识库「{meta['name']}」的建库 Embedding 模型与当前默认模型不一致，"
                "已跳过，请在知识库页面重建索引"
            )
            continue
        if query_vector is None:
            # Embed outside the KB lock: network / ONNX work must not block
            # concurrent uploads on this base. One embed serves all bases.
            embeddings = await asyncio.to_thread(_embeddings_for, config)
            query_vector = await embeddings.aembed_query(query)
        async with _locks[(user_id, meta["id"])]:
            rows = await asyncio.to_thread(
                _knn, user_id, meta["id"], query_vector, k
            )
            pack = None
            if meta.get("graph_enabled") is True and rows:
                pack = await asyncio.to_thread(
                    graph.expand_for_hits,
                    _conn(user_id, meta["id"]),
                    query,
                    [(r[0], round(1.0 - float(r[3]), 4)) for r in rows],
                )
        relations, extras = pack or ({}, [])
        for chunk_id, text, doc_name, distance in rows:
            vector_hits.append(
                {
                    "base": meta["name"],
                    "document": doc_name or "未知文档",
                    "text": text,
                    "score": round(1.0 - float(distance), 4),
                    "via": "vector",
                    "relations": relations.get(chunk_id, []),
                    "_chunk": chunk_id,
                }
            )
        for cid, text, doc_name, score, line in extras:
            graph_hits.append(
                {
                    "base": meta["name"],
                    "document": doc_name or "未知文档",
                    "text": text,
                    "score": score,
                    "via": "graph",
                    "relations": [line],
                    "_chunk": cid,
                }
            )
    vector_hits.sort(key=lambda h: h["score"], reverse=True)
    top = vector_hits[:k]
    # Graph supplements are appended beyond the k real hits, never displacing
    # them; chunks already surfaced by KNN are dropped from the expansion.
    seen = {h["_chunk"] for h in top}
    extras = [h for h in graph_hits if h["_chunk"] not in seen]
    extras.sort(key=lambda h: h["score"], reverse=True)
    hits = top + extras[: graph.MAX_GRAPH_HITS]
    for hit in hits:
        hit.pop("_chunk", None)
    return hits, notes
