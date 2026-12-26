"""Knowledge-graph sidecar for RAG bases (GraphRAG, phase 1).

Bases created with graph_enabled extract entity-relation triples at ingest
time (default chat model) and store them in three plain SQLite tables inside
the per-KB vectors.db, next to the vec0 chunk table:

    kg_entities(id, name, norm, mentions)
        norm = whitespace-stripped + lowercased name; the cross-document
        merge key so one subject from two documents becomes one node.
    kg_chunks(chunk_id, doc_id, doc_name, text)
        Snapshot of the chunks that yielded triples. Keeping our own copy
        makes retrieval immune to chunk-boundary drift after a reindex with
        a different encoder.
    kg_edges(src, dst, relation, doc_id, chunk_id)
        PRIMARY KEY dedupes repeated extraction per document; doc_id makes
        document deletion an exact DELETE.

The module is connection-based and never touches KB locks or meta.json:
the package's ingest / retrieval modules own locks and orchestration and
call in under the lock via asyncio.to_thread - the same contract as the
vec0 helpers.
"""

import asyncio
import json
import logging
import re
import sqlite3
from collections import defaultdict

from cachetools import LRUCache
from langchain_core.messages import HumanMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import decrypt_secret
from app.models import ModelConfig, ModelKind
from app.services.model_providers import merge_model_kwargs, thinking_kwargs

log = logging.getLogger(__name__)

# Chunks per extraction call: fewer calls than one-per-chunk while a single
# bad chunk can still only poison its own batch.
GRAPH_BATCH = 3
# Global cap on in-flight extraction calls across all indexing jobs.
MAX_CONCURRENT_EXTRACTS = 3
MAX_ENTITY_LEN = 64
MAX_RELATION_LEN = 32
# Retrieval budgets: graph context supplements the vector hits, never floods.
MAX_RELATIONS_PER_HIT = 6
MAX_GRAPH_HITS = 3
# Expanded hits inherit the best vector score decayed below every real hit.
GRAPH_SCORE_DECAY = 0.6

_semaphore = asyncio.Semaphore(MAX_CONCURRENT_EXTRACTS)
# Cached like knowledge._emb_cache; config edits invalidate via updated_at.
_model_cache: LRUCache = LRUCache(maxsize=4)

EXTRACT_PROMPT = """从下面的文本片段中抽取知识三元组（主体、关系、客体）。

要求：
- 只抽取文中明确陈述的事实，不要推测或补充常识。
- 实体必须是文中有具体指向的名称（人名、机构、产品、系统、制度、地点等），不要抽取「公司」「问题」这类泛化词。
- 关系用简短的动词或短语表达（如「隶属于」「部署在」「负责」）。
- 主体和客体不超过 {max_entity} 字，关系不超过 {max_relation} 字。
- 每个片段最多 8 个三元组；没有可抽取内容的片段不输出。

片段列表（每段开头的 [数字] 是片段编号）：
{chunks}

只输出 JSON 数组，不要任何解释、前后缀或 Markdown 围栏，格式：
[{{"c": 片段编号, "s": "主体", "p": "关系", "o": "客体"}}]"""

_RETRY_HINT = "上面的输出不是合法的 JSON 数组。请重新输出，且只输出 JSON 数组本身。"

_DDL = (
    """CREATE TABLE IF NOT EXISTS kg_entities(
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        norm TEXT NOT NULL UNIQUE,
        mentions INTEGER NOT NULL DEFAULT 1
    )""",
    """CREATE TABLE IF NOT EXISTS kg_chunks(
        chunk_id TEXT PRIMARY KEY,
        doc_id TEXT NOT NULL,
        doc_name TEXT NOT NULL,
        text TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS kg_edges(
        src INTEGER NOT NULL,
        dst INTEGER NOT NULL,
        relation TEXT NOT NULL,
        doc_id TEXT NOT NULL,
        chunk_id TEXT NOT NULL,
        PRIMARY KEY (src, dst, relation, doc_id)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_edges_doc ON kg_edges(doc_id)",
    "CREATE INDEX IF NOT EXISTS idx_edges_dst ON kg_edges(dst)",
)


def _text_of(message) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if isinstance(b, dict))


def _norm(name: str) -> str:
    return re.sub(r"\s+", "", name).lower()


def _parse_triples(raw: str) -> list[tuple[int, str, str, str]] | None:
    """Defensive parse; None = no JSON array found (retry-worthy),
    [] = the model answered "nothing to extract"."""
    text = raw.strip()
    if text.startswith("```"):  # some providers fence despite instructions
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    triples = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            idx = int(item.get("c"))
            s, p, o = (str(item.get(k) or "").strip() for k in "spo")
        except (TypeError, ValueError):
            continue
        if not (s and p and o):
            continue
        if len(s) > MAX_ENTITY_LEN or len(o) > MAX_ENTITY_LEN or len(p) > MAX_RELATION_LEN:
            continue
        triples.append((idx, s, p, o))
    return triples


async def _extract_batch(
    model, batch: list[tuple[int, str]]
) -> list[tuple[int, str, str, str]]:
    body = "\n\n".join(f"[{i}]\n{text}" for i, text in batch)
    messages = [
        HumanMessage(
            content=EXTRACT_PROMPT.format(
                max_entity=MAX_ENTITY_LEN, max_relation=MAX_RELATION_LEN, chunks=body
            )
        )
    ]
    async with _semaphore:
        raw = await model.ainvoke(messages)
    triples = _parse_triples(_text_of(raw))
    if triples is None:  # unparseable output: one corrective retry
        async with _semaphore:
            raw = await model.ainvoke(messages + [raw, HumanMessage(content=_RETRY_HINT)])
        triples = _parse_triples(_text_of(raw))
    return triples or []


async def extract_triples(
    model, doc_name: str, pieces: list[str]
) -> list[tuple[int, str, str, str]]:
    """Batched extraction over one document's chunks (batch-level tolerance).

    Raises only when every batch failed, so a transient error on one batch
    degrades to a partial graph instead of no graph.
    """
    batches = [
        [(i, pieces[i]) for i in range(start, min(start + GRAPH_BATCH, len(pieces)))]
        for start in range(0, len(pieces), GRAPH_BATCH)
    ]
    outs = await asyncio.gather(
        *(_extract_batch(model, b) for b in batches), return_exceptions=True
    )
    triples: list[tuple[int, str, str, str]] = []
    failed = 0
    for out in outs:
        if isinstance(out, Exception):
            failed += 1
            log.warning("triple extraction batch failed for %s: %s", doc_name, out)
            continue
        triples.extend(out)
    if batches and failed == len(batches):
        raise RuntimeError(f"三元组抽取全部失败（{failed} 批）")
    return triples


def tables_exist(conn: sqlite3.Connection) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'kg_edges'"
        ).fetchone()
        is not None
    )


def upsert(
    conn: sqlite3.Connection,
    doc_id: str,
    doc_name: str,
    pieces: list[str],
    triples: list[tuple[int, str, str, str]],
) -> int:
    """Insert one document's triples; returns the stored edge count.

    Callers hold the KB lock. Entities merge on their normalized name; edges
    dedupe per document via the primary key.
    """
    if not triples:
        return 0
    for stmt in _DDL:
        conn.execute(stmt)
    entity_ids: dict[str, int] = {}

    def entity_id(name: str) -> int | None:
        norm = _norm(name)
        if not norm:
            return None
        eid = entity_ids.get(norm)
        if eid is None:
            row = conn.execute(
                "SELECT id FROM kg_entities WHERE norm = ?", (norm,)
            ).fetchone()
            if row is None:
                cur = conn.execute(
                    "INSERT INTO kg_entities(name, norm) VALUES (?, ?)", (name, norm)
                )
                eid = cur.lastrowid
            else:
                eid = row[0]
                conn.execute(
                    "UPDATE kg_entities SET mentions = mentions + 1 WHERE id = ?",
                    (eid,),
                )
            entity_ids[norm] = eid
        return eid

    used_chunks: dict[str, str] = {}
    edges = 0
    for idx, s, p, o in triples:
        if not 0 <= idx < len(pieces):
            continue
        src, dst = entity_id(s), entity_id(o)
        if not src or not dst or src == dst:
            continue
        chunk_id = f"{doc_id}:{idx}"
        used_chunks[chunk_id] = pieces[idx]
        cur = conn.execute(
            "INSERT OR IGNORE INTO kg_edges(src, dst, relation, doc_id, chunk_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (src, dst, p, doc_id, chunk_id),
        )
        edges += cur.rowcount > 0
    conn.executemany(
        "INSERT OR IGNORE INTO kg_chunks(chunk_id, doc_id, doc_name, text) "
        "VALUES (?, ?, ?, ?)",
        [(cid, doc_id, doc_name, text) for cid, text in used_chunks.items()],
    )
    conn.commit()
    return edges


def delete_doc_graph(conn: sqlite3.Connection, doc_id: str) -> None:
    """Drop a document's edges/chunks and any entities left unreferenced."""
    if not tables_exist(conn):
        return
    conn.execute("DELETE FROM kg_edges WHERE doc_id = ?", (doc_id,))
    conn.execute("DELETE FROM kg_chunks WHERE doc_id = ?", (doc_id,))
    conn.execute(
        "DELETE FROM kg_entities WHERE id NOT IN (SELECT src FROM kg_edges) "
        "AND id NOT IN (SELECT dst FROM kg_edges)"
    )
    conn.commit()


def clear_graph(conn: sqlite3.Connection) -> None:
    """Drop every kg table (graph disabled on the base)."""
    for table in ("kg_edges", "kg_chunks", "kg_entities"):
        conn.execute(f"DROP TABLE IF EXISTS {table}")
    conn.commit()


def expand_for_hits(
    conn: sqlite3.Connection,
    query: str,
    scored_chunk_ids: list[tuple[str, float]],
) -> tuple[dict[str, list[str]], list[tuple[str, str, str, float, str]]]:
    """Graph context for one base's vector hits; callers hold the KB lock.

    Returns (chunk_id -> relation lines for the hits themselves, expanded
    hits as (chunk_id, text, doc_name, score, relation)). Expansion walks one
    hop from the hit chunks' entities plus any entity named in the query;
    expanded scores are the best vector score decayed so supplements never
    outrank real hits.
    """
    if not scored_chunk_ids or not tables_exist(conn):
        return {}, []
    chunk_ids = [cid for cid, _ in scored_chunk_ids]
    marks = ",".join("?" * len(chunk_ids))
    relations: dict[str, list[str]] = defaultdict(list)
    seeds: set[int] = set()
    for cid, s_name, rel, d_name, src, dst in conn.execute(
        f"""SELECT e.chunk_id, s.name, e.relation, t.name, e.src, e.dst
            FROM kg_edges e
            JOIN kg_entities s ON s.id = e.src
            JOIN kg_entities t ON t.id = e.dst
            WHERE e.chunk_id IN ({marks})""",
        chunk_ids,
    ).fetchall():
        seeds.update((src, dst))
        line = f"{s_name} -{rel}-> {d_name}"
        if len(relations[cid]) < MAX_RELATIONS_PER_HIT and line not in relations[cid]:
            relations[cid].append(line)
    # Entity linking without an LLM: any entity whose normalized name appears
    # in the query seeds the walk too (covers multi-hop questions whose
    # chunks never surface in KNN).
    qnorm = _norm(query)
    if qnorm:
        for eid, name_norm in conn.execute("SELECT id, norm FROM kg_entities"):
            if name_norm and name_norm in qnorm:
                seeds.add(eid)
    if not seeds:
        return dict(relations), []
    marks = ",".join("?" * len(seeds))
    seed_list = list(seeds)
    decayed = round(max(score for _, score in scored_chunk_ids) * GRAPH_SCORE_DECAY, 4)
    hit_set = set(chunk_ids)
    extras: dict[str, tuple[str, str, str, float, str]] = {}
    for cid, text, doc_name, s_name, rel, d_name in conn.execute(
        f"""SELECT e.chunk_id, c.text, c.doc_name, s.name, e.relation, t.name
            FROM kg_edges e
            JOIN kg_entities s ON s.id = e.src
            JOIN kg_entities t ON t.id = e.dst
            JOIN kg_chunks c ON c.chunk_id = e.chunk_id
            WHERE e.src IN ({marks}) OR e.dst IN ({marks})
            ORDER BY e.rowid DESC LIMIT 120""",
        seed_list + seed_list,
    ).fetchall():
        if cid in hit_set or cid in extras:
            continue
        extras[cid] = (cid, text, doc_name, decayed, f"{s_name} -{rel}-> {d_name}")
        if len(extras) >= MAX_GRAPH_HITS:
            break
    return dict(relations), list(extras.values())


async def get_chat_config(db: AsyncSession) -> ModelConfig | None:
    """Default chat model, used for triple extraction."""
    return await db.scalar(
        select(ModelConfig).where(
            ModelConfig.kind == ModelKind.CHAT, ModelConfig.is_default.is_(True)
        )
    )


def model_for(config: ModelConfig):
    """Cached chat model for extraction; deterministic by default."""
    key = (config.id, config.updated_at.isoformat() if config.updated_at else "")
    model = _model_cache.get(key)
    if model is None:
        from app.agent.chat_model import ChatOpenAICompat

        model_kwargs = merge_model_kwargs(
            thinking_kwargs(config.provider, config.thinking), config.params_json or {}
        )
        # params_json stays the escape hatch; extraction wants determinism.
        model_kwargs.setdefault("temperature", 0)
        if config.max_output_tokens:
            model_kwargs.setdefault("max_tokens", config.max_output_tokens)
        model = ChatOpenAICompat(
            base_url=config.base_url,
            api_key=decrypt_secret(config.api_key_enc),
            model=config.model_name,
            **model_kwargs,
        )
        _model_cache[key] = model
    return model
