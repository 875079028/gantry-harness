"""Offline smoke test for services.knowledge (fake embeddings, no network).

Run: backend/.venv/bin/python3.12 scripts/test_knowledge.py
Covers: create -> upload/index -> sqlite persistence -> reopen search ->
document delete -> base delete. Uses a throwaway user id and cleans up.
"""

import asyncio
import io
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import UploadFile  # noqa: E402

from app.services import knowledge as kb  # noqa: E402

USER = 999999
VOCAB = ["报销", "考勤", "架构", "发票", "审批"]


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


FAKE_CONFIG = SimpleNamespace(
    model_name="fake-embed", embed_dim=len(VOCAB), provider="other", id=1, updated_at=None
)


class SlowFakeEmbeddings(FakeEmbeddings):
    """Simulates a slow encoder to prove uploads never wait on embedding."""

    async def aembed_documents(self, texts):
        await asyncio.sleep(1.0)
        return self.embed_documents(texts)


async def main() -> None:
    kb.get_embedding_config = lambda db: asyncio.sleep(0, result=FAKE_CONFIG)
    kb.make_embeddings = lambda config: FakeEmbeddings()

    meta = await kb.create_base(None, USER, "冒烟测试库", "测试用")
    kb_id = meta["id"]
    try:
        text = "报销流程：提交发票后由主管审批。\n\n考勤规定：每日打卡两次。"
        upload = UploadFile(file=io.BytesIO(text.encode()), filename="制度.md")
        doc = await kb.add_document(None, USER, kb_id, upload)
        await asyncio.gather(*kb._tasks)
        detail = kb._read_meta(kb._kb_dir(USER, kb_id))
        d = detail["documents"][0]
        assert d["status"] == "done", d
        assert d["chunks"] > 0
        assert (kb._kb_dir(USER, kb_id) / "vectors.db").is_file()
        print(f"index ok: {d['chunks']} chunks")

        # Simulate restart: drop the cached handle, search must reopen the db.
        kb._evict_conn(USER, kb_id)
        hits, notes = await kb.search(None, USER, "报销发票怎么审批")
        assert hits and hits[0]["document"] == "制度.md", (hits, notes)
        assert "报销" in hits[0]["text"]
        print(f"search ok: score={hits[0]['score']} text={hits[0]['text'][:20]}…")

        # Wrong base name -> helpful note, no crash.
        _, notes = await kb.search(None, USER, "报销", kb_name="不存在的库")
        assert notes and "未找到" in notes[0]

        await kb.delete_document(USER, kb_id, doc["id"])
        kb._evict_conn(USER, kb_id)
        hits, _ = await kb.search(None, USER, "报销发票")
        assert not hits, hits
        assert not list((kb._kb_dir(USER, kb_id) / "files").glob("*"))
        print("delete doc ok")

        # Concurrency: while A is in its slow embed phase, uploading B must
        # return immediately (the lock no longer spans vectorization).
        kb._emb_cache.clear()
        kb.make_embeddings = lambda config: SlowFakeEmbeddings()
        await kb.add_document(
            None, USER, kb_id, UploadFile(file=io.BytesIO(text.encode()), filename="A.md")
        )
        await asyncio.sleep(0.2)  # let A enter its slow embed phase
        t0 = time.perf_counter()
        await kb.add_document(
            None, USER, kb_id, UploadFile(file=io.BytesIO(text.encode()), filename="B.md")
        )
        latency = time.perf_counter() - t0
        assert latency < 0.5, latency
        await asyncio.gather(*kb._tasks)
        detail = kb._read_meta(kb._kb_dir(USER, kb_id))
        assert all(d["status"] == "done" for d in detail["documents"]), detail
        print(f"concurrent upload ok: B returned in {latency * 1000:.0f} ms while A embedding")
    finally:
        shutil.rmtree(kb.knowledge_dir(USER), ignore_errors=True)
    print("ALL PASS")


if __name__ == "__main__":
    asyncio.run(main())