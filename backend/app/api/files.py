"""Browsing, download and deletion of the user's file space (workspace + uploads).

Paths are confined to the requesting user's directories.
"""

import asyncio
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.core.config import settings
from app.core.deps import get_current_user
from app.models import User

router = APIRouter(prefix="/files", tags=["files"])

ROOTS = {"workspace", "uploads"}


class FileEntry(BaseModel):
    name: str
    path: str  # relative to the root, posix style
    is_dir: bool
    size: int
    modified: datetime


class MemoryUsage(BaseModel):
    total: int
    used: int
    percent: float


class DiskUsage(BaseModel):
    total: int  # total capacity of the disk holding the workspace
    used: int  # bytes occupied by the user's workspace directory
    percent: float


class UsageStats(BaseModel):
    memory: MemoryUsage
    disk: DiskUsage


def _root_dir(user_id: int, root: str) -> Path:
    if root not in ROOTS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "未知根目录")
    base = (
        settings.workspace_dir(user_id)
        if root == "workspace"
        else settings.uploads_dir(user_id)
    )
    base.mkdir(parents=True, exist_ok=True)
    return base


def _memory_usage() -> MemoryUsage:
    """System RAM usage from /proc/meminfo (used = total - available)."""
    info: dict[str, int] = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, _, rest = line.partition(":")
        fields = rest.split()
        if fields:
            info[key] = int(fields[0]) * 1024  # kB -> bytes
    total = info.get("MemTotal", 0)
    available = info.get("MemAvailable", info.get("MemFree", 0))
    used = max(total - available, 0)
    percent = round(used / total * 100, 1) if total else 0.0
    return MemoryUsage(total=total, used=used, percent=percent)


def _dir_size(base: Path) -> int:
    """Iterative scandir walk: one stat per file, no stat for directories."""
    total = 0
    stack = [str(base)]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


# Walking the workspace is O(file count); cache per user so frequent polls
# rescan at most once per TTL window.
_DISK_CACHE_TTL = 60.0
_disk_cache: dict[int, tuple[float, DiskUsage]] = {}


def _disk_usage(user_id: int) -> DiskUsage:
    now = time.monotonic()
    cached = _disk_cache.get(user_id)
    if cached and now - cached[0] < _DISK_CACHE_TTL:
        return cached[1]
    workspace = settings.workspace_dir(user_id)
    workspace.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(workspace)
    used = _dir_size(workspace)
    result = DiskUsage(
        total=usage.total,
        used=used,
        percent=round(used / usage.total * 100, 1) if usage.total else 0.0,
    )
    _disk_cache[user_id] = (now, result)
    return result


@router.get("/usage", response_model=UsageStats)
async def usage_stats(user: User = Depends(get_current_user)):
    memory = await asyncio.to_thread(_memory_usage)
    disk = await asyncio.to_thread(_disk_usage, user.id)
    return UsageStats(memory=memory, disk=disk)


@router.get("/entries", response_model=list[FileEntry])
async def list_entries(
    root: str,
    path: str = "",
    user: User = Depends(get_current_user),
):
    base = _root_dir(user.id, root)
    target = (base / path).resolve() if path else base.resolve()
    if not target.is_relative_to(base.resolve()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "非法路径")
    if not target.is_dir():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "目录不存在")

    entries: list[FileEntry] = []
    for child in target.iterdir():
        stat = child.stat()
        entries.append(
            FileEntry(
                name=child.name,
                path=str(child.relative_to(base)).replace("\\", "/"),
                is_dir=child.is_dir(),
                size=stat.st_size if child.is_file() else 0,
                modified=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
            )
        )
    entries.sort(key=lambda e: (not e.is_dir, e.name.lower()))
    return entries


@router.get("/download")
async def download_file(
    root: str,
    path: str,
    user: User = Depends(get_current_user),
):
    base = _root_dir(user.id, root)
    target = (base / path).resolve() if path else base.resolve()
    if not target.is_relative_to(base.resolve()) or target == base.resolve():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "非法路径")
    if not target.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "文件不存在")
    return FileResponse(target, filename=target.name)


@router.delete("/entry", status_code=204)
async def delete_entry(
    root: str,
    path: str,
    user: User = Depends(get_current_user),
):
    base = _root_dir(user.id, root)
    target = (base / path).resolve() if path else base.resolve()
    if not target.is_relative_to(base.resolve()) or target == base.resolve():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "非法路径")
    if not target.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "文件不存在")
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()