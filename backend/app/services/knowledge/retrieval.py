"""Cross-base retrieval: cosine KNN per base, expanded by the graph sidecar.

The query is embedded once outside the KB locks (network / ONNX work must not
block concurrent uploads), then each base runs a KNN MATCH under its own
lock. Graph-enabled bases additionally attach relations to the hits and
append graph-expanded chunks beyond the k real hits.
"""

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.knowledge import graph
from app.services.knowledge.embeddings import (
    embeddings_for,
    get_embedding_config,
    identity_matches,
)
from app.services.knowledge.store import conn, kb_lock, knn, list_base_metas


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
        if not identity_matches(meta, config):
            notes.append(
                f"知识库「{meta['name']}」的建库 Embedding 模型与当前默认模型不一致，"
                "已跳过，请在知识库页面重建索引"
            )
            continue
        if query_vector is None:
            # Embed outside the KB lock; one embed serves all bases.
            embeddings = await asyncio.to_thread(embeddings_for, config)
            query_vector = await embeddings.aembed_query(query)
        async with kb_lock(user_id, meta["id"]):
            rows = await asyncio.to_thread(
                knn, user_id, meta["id"], query_vector, k
            )
            pack = None
            if meta.get("graph_enabled") is True and rows:
                pack = await asyncio.to_thread(
                    graph.expand_for_hits,
                    conn(user_id, meta["id"]),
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
