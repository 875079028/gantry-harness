"""Gantry backend application package."""

# Ubuntu 22.04's system SQLite is 3.37; pysqlite3-binary ships a current
# SQLite (3.51) statically linked. Swap it in before anything imports
# sqlite3 (aiosqlite / SQLAlchemy dialects). Process-local: the system
# libsqlite3 and other services stay untouched. Same pattern as Chroma's
# documented workaround for old system SQLite.
__import__("pysqlite3")

import sys

sys.modules["sqlite3"] = sys.modules.pop("pysqlite3")