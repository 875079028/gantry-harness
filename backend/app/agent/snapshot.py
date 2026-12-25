"""Workspace mtime snapshots: diff the two taken around an ``execute`` call to
learn which files the shell command created or modified.

Only the agent's file space is exposed to the frontend, so the result is
already in ``{root, path, name}`` form (root is always ``workspace`` here).
"""

import os
from pathlib import Path

# Dependency / VCS trees hold tens of thousands of entries the user will never
# click; skipping them keeps a snapshot at milliseconds.
SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "__pycache__", ".pytest_cache"}
# Hard cap on scanned entries so a huge workspace cannot stall the executor thread.
MAX_ENTRIES = 20000
# Per tool call cap on reported files (a build can touch hundreds of outputs).
MAX_REPORTED = 20

Snapshot = dict[str, tuple[int, int]]


def snapshot_workspace(base: Path) -> Snapshot:
    """Relative posix path -> (mtime_ns, size) for every file under ``base``."""
    out: Snapshot = {}
    scanned = 0
    stack = [str(base)]
    while stack and scanned < MAX_ENTRIES:
        directory = stack.pop()
        try:
            with os.scandir(directory) as it:
                for entry in it:
                    scanned += 1
                    if scanned >= MAX_ENTRIES:
                        break
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if not entry.name.startswith(".") and entry.name not in SKIP_DIRS:
                                stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            stat = entry.stat(follow_symlinks=False)
                            out[os.path.relpath(entry.path, base)] = (stat.st_mtime_ns, stat.st_size)
                    except OSError:
                        continue
        except OSError:
            continue
    return out


def diff_snapshot(before: Snapshot, after: Snapshot) -> list[dict]:
    """Files created or changed between the two snapshots, newest first."""
    changed = [
        (meta[0], rel)
        for rel, meta in after.items()
        if before.get(rel) != meta
    ]
    changed.sort(reverse=True)
    files = []
    for _, rel in changed[:MAX_REPORTED]:
        posix = rel.replace("\\", "/")
        files.append({"root": "workspace", "path": posix, "name": posix.rsplit("/", 1)[-1]})
    return files
