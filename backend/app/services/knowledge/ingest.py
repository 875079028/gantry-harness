"""Base CRUD and document ingest pipelines.

Vectors are computed once at ingest and inserted into the vec0 table;
restarts reopen the database without re-embedding. The slow phase (extract /
split / embed) always runs OUTSIDE the per-KB lock so concurrent uploads
never wait on it; only the vector insert plus the meta update hold the lock.

Bases with ``graph_enabled`` also get a knowledge-graph sidecar: triples are
extracted after the vectors commit, so retrieval never waits on the graph
and a graph failure only costs the graph (recorded as graph_error).
"""

import asyncio
import logging
import shutil
import uuid
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import Conflict, InvalidInput, NotFound
from app.db import SessionLocal
from app.models import DocStatus
from app.services.files import DOCUMENT_EXTS, extract_text, read_upload
from app.services.knowledge import graph
from app.services.knowledge.embeddings import (
    embedding_identity,
    embeddings_for,
    get_embedding_config,
    identity_matches,
    max_tokens,
    splitter,
)
from app.services.knowledge.store import (
    active_docs,
    active_graph,
    active_reindex,
    conn,
    delete_vectors,
    doc_path,
    evict_conn,
    find_doc,
    forget_kb,
    insert_vectors,
    kb_dir,
    kb_lock,
    list_base_metas,
    now_iso,
    read_meta,
    reset_vectors,
    spawn,
    write_meta,
)

log = logging.getLogger(__name__)

MAX_BASES_PER_USER = 20
MAX_DOCS_PER_BASE = 200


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
        raise InvalidInput(
            "尚未配置 Embedding 模型，请先在「设置 → 模型配置」中添加",
        )
    if graph_enabled and await graph.get_chat_config(db) is None:
        raise InvalidInput(
            "启用知识图谱需先在「设置 → 模型配置」中添加并设为默认对话模型",
        )
    metas = list_base_metas(user_id)
    if len(metas) >= MAX_BASES_PER_USER:
        raise InvalidInput(f"知识库数量已达上限 {MAX_BASES_PER_USER}")
    if any(m["name"] == name for m in metas):
        raise InvalidInput(f"知识库「{name}」已存在")
    kb_id = uuid.uuid4().hex
    directory = kb_dir(user_id, kb_id)
    (directory / "files").mkdir(parents=True)
    meta = {
        "id": kb_id,
        "name": name,
        "description": description,
        "embedding": embedding_identity(config),
        "graph_enabled": graph_enabled,
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "documents": [],
    }
    write_meta(directory, meta)
    return meta


async def update_base(
    db: AsyncSession,
    user_id: int,
    kb_id: str,
    name: str | None,
    description: str | None,
    graph_enabled: bool | None = None,
) -> dict:
    directory = kb_dir(user_id, kb_id)
    rebuild: list[str] = []
    async with kb_lock(user_id, kb_id):
        meta = read_meta(directory)
        if meta is None:
            raise NotFound("知识库不存在")
        if name is not None and name != meta["name"]:
            if any(m["name"] == name for m in list_base_metas(user_id)):
                raise InvalidInput(f"知识库「{name}」已存在")
            meta["name"] = name
        if description is not None:
            meta["description"] = description
        if graph_enabled is not None and graph_enabled != (
            meta.get("graph_enabled") is True
        ):
            if graph_enabled:
                if await graph.get_chat_config(db) is None:
                    raise InvalidInput(
                        "启用知识图谱需先在「设置 → 模型配置」中添加并设为默认对话模型",
                    )
                meta["graph_enabled"] = True
                # Existing documents get their graph built in the background.
                rebuild = [d["id"] for d in meta["documents"] if d["status"] == "done"]
            else:
                meta["graph_enabled"] = False
                await asyncio.to_thread(graph.clear_graph, conn(user_id, kb_id))
                for doc in meta["documents"]:
                    doc["triples"] = 0
                    doc["graph_error"] = None
        write_meta(directory, meta)
    for doc_id in rebuild:
        spawn(_build_doc_graph(user_id, kb_id, doc_id))
    return meta


async def delete_base(user_id: int, kb_id: str) -> None:
    directory = kb_dir(user_id, kb_id)
    async with kb_lock(user_id, kb_id):
        if not directory.is_dir():
            raise NotFound("知识库不存在")
        await asyncio.to_thread(shutil.rmtree, directory)
    forget_kb(user_id, kb_id)


# ---------- document ingest ----------


async def add_document(
    db: AsyncSession, user_id: int, kb_id: str, upload: UploadFile
) -> dict:
    directory = kb_dir(user_id, kb_id)
    config = await get_embedding_config(db)
    async with kb_lock(user_id, kb_id):
        meta = read_meta(directory)
        if meta is None:
            raise NotFound("知识库不存在")
        if not identity_matches(meta, config):
            raise InvalidInput(
                "当前默认 Embedding 模型与建库时不一致，请先重建索引",
            )
        if len(meta["documents"]) >= MAX_DOCS_PER_BASE:
            raise InvalidInput(f"单库文档数已达上限 {MAX_DOCS_PER_BASE}")
        if (user_id, kb_id) in active_reindex:
            raise Conflict("重建索引进行中，请稍后再上传")
        original = upload.filename or "file"
        ext = Path(original).suffix.lower()
        if ext not in DOCUMENT_EXTS:
            raise InvalidInput(
                f"不支持的文件类型 {ext or '(无扩展名)'}，支持：pdf/txt/md/docx",
            )
        data = await read_upload(
            upload, settings.max_document_mb, empty_message="文件为空"
        )
        doc_id = uuid.uuid4().hex
        await asyncio.to_thread(
            (directory / "files" / f"{doc_id}{ext}").write_bytes, data
        )
        doc = {
            "id": doc_id,
            "name": original,
            "size": len(data),
            "chunks": 0,
            "status": DocStatus.PENDING,
            "error": None,
            "created_at": now_iso(),
        }
        meta["documents"].append(doc)
        write_meta(directory, meta)
    active_docs.add((user_id, kb_id, doc_id))
    spawn(_index_document(user_id, kb_id, doc_id))
    return doc


async def _index_document(user_id: int, kb_id: str, doc_id: str) -> None:
    directory = kb_dir(user_id, kb_id)
    key = (user_id, kb_id, doc_id)
    lock = kb_lock(user_id, kb_id)
    try:
        async with lock:
            meta = read_meta(directory)
            doc = find_doc(meta, doc_id) if meta else None
            if doc is None:
                return
            doc["status"] = DocStatus.INDEXING
            write_meta(directory, meta)
            doc_name = doc["name"]
        # Slow phase (extract / split / embed) runs WITHOUT the lock, so
        # concurrent uploads and sibling index jobs never wait on it.
        async with SessionLocal() as db:
            config = await get_embedding_config(db)
        if config is None:
            raise ValueError("Embedding 模型配置已被删除")
        # Session load is sync CPU work (~0.4s first time): keep it off the
        # event loop or concurrent uploads stall behind it.
        embeddings = await asyncio.to_thread(embeddings_for, config)
        text = await asyncio.to_thread(extract_text, doc_path(directory, doc_id))
        if not text.strip():
            raise ValueError("未能从文档中提取到文本内容")
        pieces = splitter(max_tokens(config)).split_text(text)
        vectors = await embeddings.aembed_documents(pieces)
        async with lock:
            meta = read_meta(directory)
            doc = find_doc(meta, doc_id) if meta else None
            if doc is None:  # deleted while embedding
                return
            await asyncio.to_thread(
                insert_vectors, user_id, kb_id, doc_id, doc_name, pieces, vectors
            )
            doc["chunks"] = len(pieces)
            doc["status"] = DocStatus.DONE
            doc["error"] = None
            doc["triples"] = 0
            doc["graph_error"] = None
            write_meta(directory, meta)
            graph_enabled = meta.get("graph_enabled") is True
        # Graph phase: slow LLM extraction runs after the vectors commit, so
        # retrieval never waits on it and failures only cost the graph.
        if graph_enabled:
            await _build_doc_graph(user_id, kb_id, doc_id)
    except Exception as exc:  # noqa: BLE001 - surfaced on the doc card
        async with lock:
            meta = read_meta(directory)
            doc = find_doc(meta, doc_id) if meta else None
            if doc is not None:
                doc["status"] = DocStatus.ERROR
                doc["error"] = str(exc)[:300]
                write_meta(directory, meta)
        log.warning("index %s/%s failed: %s", kb_id, doc_id, exc)
    finally:
        active_docs.discard(key)


async def _build_doc_graph(user_id: int, kb_id: str, doc_id: str) -> None:
    """Graph phase of ingest: extract triples for one document (best-effort).

    Vectors are already searchable when this runs, so any failure only costs
    the graph sidecar and is recorded on the document (graph_error).
    """
    directory = kb_dir(user_id, kb_id)
    lock = kb_lock(user_id, kb_id)
    key = (user_id, kb_id, doc_id)
    if key in active_graph:
        return
    active_graph.add(key)
    try:
        async with lock:
            meta = read_meta(directory)
            doc = find_doc(meta, doc_id) if meta else None
            if doc is None or doc["status"] != DocStatus.DONE:
                return
            doc_name = doc["name"]
        async with SessionLocal() as db:
            chat_config = await graph.get_chat_config(db)
            emb_config = await get_embedding_config(db)
        if chat_config is None:
            raise ValueError("未配置默认对话模型，无法抽取知识图谱")
        if emb_config is None:
            raise ValueError("Embedding 模型配置已被删除")
        text = await asyncio.to_thread(extract_text, doc_path(directory, doc_id))
        # Same splitter settings as the vector phase so chunk_id lines up.
        pieces = splitter(max_tokens(emb_config)).split_text(text)
        model = await asyncio.to_thread(graph.model_for, chat_config)
        triples = await graph.extract_triples(model, doc_name, pieces)
        async with lock:
            meta = read_meta(directory)
            doc = find_doc(meta, doc_id) if meta else None
            if doc is None or meta.get("graph_enabled") is not True:
                return  # deleted or graph disabled while extracting
            count = await asyncio.to_thread(
                graph.upsert, conn(user_id, kb_id), doc_id, doc_name, pieces, triples
            )
            doc["triples"] = count
            doc["graph_error"] = None
            write_meta(directory, meta)
    except Exception as exc:  # noqa: BLE001 - surfaced on the doc card
        async with lock:
            meta = read_meta(directory)
            doc = find_doc(meta, doc_id) if meta else None
            if doc is not None:
                doc["graph_error"] = str(exc)[:300]
                write_meta(directory, meta)
        log.warning("graph build %s/%s failed: %s", kb_id, doc_id, exc)
    finally:
        active_graph.discard(key)


async def delete_document(user_id: int, kb_id: str, doc_id: str) -> None:
    directory = kb_dir(user_id, kb_id)
    async with kb_lock(user_id, kb_id):
        meta = read_meta(directory)
        doc = find_doc(meta, doc_id) if meta else None
        if doc is None:
            raise NotFound("文档不存在")
        if (directory / "vectors.db").is_file():
            await asyncio.to_thread(delete_vectors, user_id, kb_id, doc_id)
            await asyncio.to_thread(
                graph.delete_doc_graph, conn(user_id, kb_id), doc_id
            )
        for file in (directory / "files").glob(f"{doc_id}.*"):
            await asyncio.to_thread(file.unlink)
        meta["documents"] = [
            d for d in meta["documents"] if d["id"] != doc_id
        ]
        write_meta(directory, meta)


async def reindex_base(db: AsyncSession, user_id: int, kb_id: str) -> None:
    """Re-embed every document with the current default embedding model."""
    config = await get_embedding_config(db)
    if config is None:
        raise InvalidInput(
            "尚未配置 Embedding 模型，请先在「设置 → 模型配置」中添加",
        )
    directory = kb_dir(user_id, kb_id)
    async with kb_lock(user_id, kb_id):
        meta = read_meta(directory)
        if meta is None:
            raise NotFound("知识库不存在")
        if (user_id, kb_id) in active_reindex:
            raise Conflict("重建索引正在进行中")
        meta["embedding"] = embedding_identity(config)
        for doc in meta["documents"]:
            doc["status"] = DocStatus.INDEXING
            doc["error"] = None
        write_meta(directory, meta)
        evict_conn(user_id, kb_id)
        active_reindex.add((user_id, kb_id))
    spawn(_reindex_all(user_id, kb_id))


async def _reindex_all(user_id: int, kb_id: str) -> None:
    directory = kb_dir(user_id, kb_id)
    lock = kb_lock(user_id, kb_id)
    try:
        async with lock:
            meta = read_meta(directory)
            if meta is None:
                return
            snapshot = [(d["id"], d["name"]) for d in meta["documents"]]
        async with SessionLocal() as db:
            config = await get_embedding_config(db)
        if config is None:
            raise ValueError("Embedding 模型配置已被删除")
        embeddings = await asyncio.to_thread(embeddings_for, config)
        async with lock:
            await asyncio.to_thread(reset_vectors, user_id, kb_id)
        for doc_id, doc_name in snapshot:
            # Embed outside the lock; only the insert + meta update hold it.
            try:
                text = await asyncio.to_thread(
                    extract_text, doc_path(directory, doc_id)
                )
                if not text.strip():
                    raise ValueError("未能从文档中提取到文本内容")
                pieces = splitter(max_tokens(config)).split_text(text)
                vectors = await embeddings.aembed_documents(pieces)
            except Exception as exc:  # noqa: BLE001
                async with lock:
                    meta = read_meta(directory)
                    doc = find_doc(meta, doc_id) if meta else None
                    if doc is not None:
                        doc["status"] = DocStatus.ERROR
                        doc["error"] = str(exc)[:300]
                        write_meta(directory, meta)
                continue
            async with lock:
                meta = read_meta(directory)
                doc = find_doc(meta, doc_id) if meta else None
                if doc is None:  # deleted during reindex
                    continue
                await asyncio.to_thread(
                    insert_vectors, user_id, kb_id, doc_id, doc_name, pieces, vectors
                )
                doc["chunks"] = len(pieces)
                doc["status"] = DocStatus.DONE
                doc["error"] = None
                write_meta(directory, meta)
    except Exception as exc:  # noqa: BLE001
        async with lock:
            meta = read_meta(directory)
            if meta is not None:
                for doc in meta["documents"]:
                    if doc["status"] == DocStatus.INDEXING:
                        doc["status"] = DocStatus.ERROR
                        doc["error"] = str(exc)[:300]
                write_meta(directory, meta)
        log.warning("reindex %s failed: %s", kb_id, exc)
    finally:
        active_reindex.discard((user_id, kb_id))
