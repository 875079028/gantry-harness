"""One-off smoke: verify vec0 features the migration design relies on."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app  # noqa: F401,E402 - swap in pysqlite3 (3.51)

import sqlite3  # noqa: E402

import sqlite_vec  # noqa: E402

conn = sqlite3.connect(":memory:")
conn.enable_load_extension(True)
sqlite_vec.load(conn)
conn.enable_load_extension(False)
print("vec_version:", conn.execute("select vec_version()").fetchone()[0])

conn.execute(
    """CREATE VIRTUAL TABLE chunks USING vec0(
        chunk_id TEXT PRIMARY KEY,
        doc_id TEXT PARTITION KEY,
        embedding float[4] distance_metric=cosine,
        +text TEXT, +doc_name TEXT
    )"""
)
rows = [
    ("d1:0", "d1", [1.0, 0.0, 0.0, 0.0], "报销流程", "制度.md"),
    ("d1:1", "d1", [0.0, 1.0, 0.0, 0.0], "考勤规定", "制度.md"),
    ("d2:0", "d2", [0.9, 0.1, 0.0, 0.0], "发票审批", "手册.md"),
]
for cid, did, vec, text, name in rows:
    conn.execute(
        "INSERT INTO chunks(chunk_id, doc_id, embedding, text, doc_name) VALUES (?,?,?,?,?)",
        (cid, did, sqlite_vec.serialize_float32(vec), text, name),
    )

# KNN with auxiliary columns returned directly.
q = sqlite_vec.serialize_float32([1.0, 0.05, 0.0, 0.0])
res = conn.execute(
    "SELECT chunk_id, text, doc_name, distance FROM chunks "
    "WHERE embedding MATCH ? AND k = 2 ORDER BY distance",
    (q,),
).fetchall()
print("knn:", res)
assert res[0][0] == "d1:0" and res[0][1] == "报销流程"
assert abs(res[0][3] - (1 - 1.0 / (1.0 * (1.0025**0.5)))) < 1e-5  # cosine distance

# Partition-key delete (whole document) must work.
conn.execute("DELETE FROM chunks WHERE doc_id = ?", ("d1",))
left = conn.execute("SELECT chunk_id FROM chunks").fetchall()
print("after doc delete:", left)
assert left == [("d2:0",)]

# Reindex path: drop + recreate with a different dimension.
conn.execute("DROP TABLE chunks")
conn.execute(
    "CREATE VIRTUAL TABLE chunks USING vec0(embedding float[8] distance_metric=cosine, +text TEXT)"
)
conn.execute(
    "INSERT INTO chunks(rowid, embedding, text) VALUES (?,?,?)",
    (1, sqlite_vec.serialize_float32([0.1] * 8), "x"),
)
print("recreate dim ok")

# Empty-table KNN must return [] (not error).
conn.execute("DELETE FROM chunks")
empty = conn.execute(
    "SELECT rowid, distance FROM chunks WHERE embedding MATCH ? AND k=5",
    (sqlite_vec.serialize_float32([0.0] * 8),),
).fetchall()
print("empty knn:", empty)
assert empty == []
print("ALL SMOKE PASS")