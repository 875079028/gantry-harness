"""Offline smoke test for the knowledge-graph sidecar (fake chat + embeddings).

Run: backend/.venv/bin/python3.12 scripts/test_knowledge_graph.py
Covers: graph-enabled create -> triple extraction at ingest -> fused search
(anchored relations + graph-expanded hit) -> toggle off (tables dropped) ->
toggle on (background rebuild) -> document delete cleanup.
"""

import asyncio
import io
import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import UploadFile  # noqa: E402

from app.services import knowledge as kb  # noqa: E402
from app.services import knowledge_graph as graph  # noqa: E402

USER = 999998
VOCAB = ["报销", "考勤"]

# Two paragraphs under the 800-char chunk size: the splitter keeps them as
# two chunks so the graph can expand from chunk 0 to chunk 1.
TEXT = (
    "报销流程：员工提交发票后由财务部审批。" + "报销单据需附原始凭证，逾期不予受理。" * 30
    + "\n\n"
    + "考勤规定：每日打卡两次，由人事部统计。" + "迟到早退按制度扣减当月绩效。" * 30
)


class FakeEmbeddings:
    """Deterministic bag-of-words vectors so retrieval is testable offline."""

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        return self._vec(text)

    async def aembed_documents(self, texts):
        return self.embed_documents(texts)

    async def aembed_query(self, text):
        return self.embed_query(text)

    def _vec(self, text):
        return [float(text.count(w)) + 0.01 for w in VOCAB]


FAKE_EMBED = SimpleNamespace(
    model_name="fake-embed", embed_dim=len(VOCAB), provider="other", id=1, updated_at=None
)

FAKE_CHAT = SimpleNamespace(model_name="fake-chat", provider="other", id=2, updated_at=None)


class FakeChat:
    """Returns fixed triples; chunk 1 shares the 财务部 entity with chunk 0."""

    async def ainvoke(self, messages):
        return SimpleNamespace(
            content=json.dumps(
                [
                    {"c": 0, "s": "报销流程", "p": "审批方是", "o": "财务部"},
                    {"c": 1, "s": "财务部", "p": "负责", "o": "考勤统计"},
                ],
                ensure_ascii=False,
            )
        )


def _count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


async def main() -> None:
    kb.get_embedding_config = lambda db: asyncio.sleep(0, result=FAKE_EMBED)
    kb.make_embeddings = lambda config: FakeEmbeddings()
    graph.get_chat_config = lambda db: asyncio.sleep(0, result=FAKE_CHAT)
    graph.model_for = lambda config: FakeChat()

    meta = await kb.create_base(None, USER, "图谱冒烟库", "测试", graph_enabled=True)
    assert meta["graph_enabled"] is True
    kb_id = meta["id"]
    try:
        upload = UploadFile(file=io.BytesIO(TEXT.encode()), filename="制度.md")
        doc = await kb.add_document(None, USER, kb_id, upload)
        await asyncio.gather(*kb._tasks)
        detail = kb._read_meta(kb._kb_dir(USER, kb_id))
        d = detail["documents"][0]
        assert d["status"] == "done", d
        assert d["triples"] == 2, d
        assert not d["graph_error"], d
        conn = kb._conn(USER, kb_id)
        assert _count(conn, "kg_edges") == 2
        assert _count(conn, "kg_entities") == 3  # 报销流程 / 财务部 / 考勤统计
        assert _count(conn, "kg_chunks") == 2
        print(f"graph build ok: {d['triples']} triples, 3 entities")

        # k=1 surfaces only chunk 0; the graph must anchor its relation and
        # pull chunk 1 in as an expanded hit via the shared 财务部 entity.
        hits, notes = await kb.search(None, USER, "报销发票审批", k=1)
        assert not notes, notes
        assert hits[0]["via"] == "vector" and "报销" in hits[0]["text"], hits
        assert hits[0]["relations"] == ["报销流程 -审批方是-> 财务部"], hits
        assert len(hits) == 2, hits
        assert hits[1]["via"] == "graph" and "考勤" in hits[1]["text"], hits
        assert hits[1]["relations"] == ["财务部 -负责-> 考勤统计"], hits
        assert hits[1]["score"] < hits[0]["score"], hits
        print(f"fused search ok: anchored={hits[0]['relations']} + "
              f"graph hit「{hits[1]['text'][:12]}…」")

        # Toggle off: tables dropped, doc counters reset, search back to plain.
        meta = await kb.update_base(None, USER, kb_id, None, None, graph_enabled=False)
        assert meta["graph_enabled"] is False
        assert meta["documents"][0]["triples"] == 0
        assert not graph.tables_exist(kb._conn(USER, kb_id))
        hits, _ = await kb.search(None, USER, "报销发票审批", k=1)
        assert len(hits) == 1 and hits[0]["relations"] == [], hits
        print("toggle off ok: tables dropped, plain vector search")

        # Toggle on: existing documents rebuild their graph in the background.
        meta = await kb.update_base(None, USER, kb_id, None, None, graph_enabled=True)
        assert meta["graph_enabled"] is True
        await asyncio.gather(*kb._tasks)
        detail = kb._read_meta(kb._kb_dir(USER, kb_id))
        assert detail["documents"][0]["triples"] == 2, detail
        print("toggle on ok: graph rebuilt for existing docs")

        # Deleting the document removes its edges/chunks and orphan entities.
        await kb.delete_document(USER, kb_id, doc["id"])
        conn = kb._conn(USER, kb_id)
        assert _count(conn, "kg_edges") == 0
        assert _count(conn, "kg_chunks") == 0
        assert _count(conn, "kg_entities") == 0
        print("graph cleanup ok")
    finally:
        shutil.rmtree(kb.knowledge_dir(USER), ignore_errors=True)
    print("ALL PASS")


if __name__ == "__main__":
    asyncio.run(main())
