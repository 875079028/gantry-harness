"""Per-user RAG knowledge bases.

Each base is a self-contained directory under ``data/knowledge/{user}/``
holding its document registry (meta.json), a sqlite-vec vector store
(vectors.db) and the original uploads; the module layout mirrors the data
flow:

    store.py       meta.json + vectors.db primitives, per-KB locks, job registry
    embeddings.py  embedding model resolution, encoder cache, chunk splitting
    ingest.py      base CRUD and the index / reindex / graph-build pipelines
    retrieval.py   cross-base search (vector KNN + graph expansion)
    graph.py       knowledge-graph sidecar (triples extraction and expansion)

This package is the public surface: API routes, agent tools and the agent
factory import from here, never from the submodules.
"""

from app.services.knowledge.embeddings import (
    clear_embedding_cache,
    get_embedding_config,
    identity_matches,
    make_embeddings,
)
from app.services.knowledge.ingest import (
    add_document,
    create_base,
    delete_base,
    delete_document,
    reindex_base,
    update_base,
)
from app.services.knowledge.retrieval import search
from app.services.knowledge.store import (
    background_tasks,
    conn,
    evict_conn,
    kb_dir,
    knowledge_dir,
    list_base_metas,
    list_bases,
    load_base,
    read_meta,
    write_meta,
)

__all__ = [
    "add_document",
    "background_tasks",
    "clear_embedding_cache",
    "conn",
    "create_base",
    "delete_base",
    "delete_document",
    "evict_conn",
    "get_embedding_config",
    "identity_matches",
    "kb_dir",
    "knowledge_dir",
    "list_base_metas",
    "list_bases",
    "load_base",
    "make_embeddings",
    "read_meta",
    "reindex_base",
    "search",
    "update_base",
    "write_meta",
]
