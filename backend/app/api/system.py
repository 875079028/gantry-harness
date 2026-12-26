"""System monitoring: host memory and per-user workspace disk usage."""

import asyncio
import os
import shutil
from threading import Lock

import psutil
from cachetools import TTLCache, cached
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.config import settings
from app.core.deps import get_current_user
from app.models import User

router = APIRouter(prefix="/system", tags=["system"])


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


def _memory_usage() -> MemoryUsage:
    """System RAM usage (used = total - available)."""
    mem = psutil.virtual_memory()
    return MemoryUsage(
        total=mem.total, used=mem.total - mem.available, percent=mem.percent
    )


def _dir_size(base) -> int:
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
# rescan at most once per TTL window. Called from worker threads -> locked.
@cached(TTLCache(maxsize=256, ttl=60.0), lock=Lock())
def _disk_usage(user_id: int) -> DiskUsage:
    workspace = settings.workspace_dir(user_id)
    workspace.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(workspace)
    used = _dir_size(workspace)
    return DiskUsage(
        total=usage.total,
        used=used,
        percent=round(used / usage.total * 100, 1) if usage.total else 0.0,
    )


@router.get("/usage", response_model=UsageStats)
async def usage_stats(user: User = Depends(get_current_user)):
    memory = await asyncio.to_thread(_memory_usage)
    disk = await asyncio.to_thread(_disk_usage, user.id)
    return UsageStats(memory=memory, disk=disk)
