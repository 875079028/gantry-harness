"""One-off migration: knowledge index.json (InMemoryVectorStore dump) -> vectors.db.

Vectors are copied verbatim (no re-embedding). Run with the backend stopped:
    systemctl stop gantry-backend
    backend/.venv/bin/python scripts/migrate_knowledge_vec.py
    systemctl start gantry-backend

Each index.json is removed only after its vectors.db row count matches.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import sqlite_vec  # noqa: E402

from app.services import knowledge as kb  # noqa: E402


def migrate_kb(user_id: int, kb_dir: Path) -> None:
    index = kb_dir / "index.json"
    if not index.is_file():
        return
    entries = json.loads(index.read_text(encoding="utf-8"))
    if not entries:
        index.unlink()
        print(f"{user_id}/{kb_dir.name}: empty index.json removed")
        return
    conn = kb._conn(user_id, kb_dir.name)
    first = next(iter(entries.values()))
    conn.execute("DROP TABLE IF EXISTS chunks")
    conn.execute(
        f"""CREATE VIRTUAL TABLE chunks USING vec0(
            chunk_id TEXT PRIMARY KEY,
            doc_id TEXT PARTITION KEY,
            embedding float[{len(first['vector'])}] distance_metric=cosine,
            +text TEXT, +doc_name TEXT
        )"""
    )
    conn.executemany(
        "INSERT INTO chunks(chunk_id, doc_id, embedding, text, doc_name) "
        "VALUES (?, ?, ?, ?, ?)",
        [
            (
                entry_id,
                e["metadata"]["doc_id"],
                sqlite_vec.serialize_float32(e["vector"]),
                e["text"],
                e["metadata"].get("doc_name", ""),
            )
            for entry_id, e in entries.items()
        ],
    )
    conn.commit()
    n = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
    assert n == len(entries), f"row count mismatch: {n} != {len(entries)}"
    kb._evict_conn(user_id, kb_dir.name)
    index.unlink()
    print(f"{user_id}/{kb_dir.name}: migrated {n} chunks, index.json removed")


def main() -> None:
    root = kb.knowledge_dir(0).parent  # data/knowledge
    if not root.is_dir():
        print("no knowledge data, nothing to do")
        return
    count = 0
    for user_dir in sorted(root.iterdir()):
        if not user_dir.is_dir() or not user_dir.name.isdigit():
            continue
        for kb_dir in sorted(user_dir.iterdir()):
            if kb_dir.is_dir() and (kb_dir / "meta.json").is_file():
                migrate_kb(int(user_dir.name), kb_dir)
                count += 1
    print(f"done: {count} bases scanned")


if __name__ == "__main__":
    main()