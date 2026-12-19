"""Browsing, download and deletion of the user's file space (workspace + uploads).

Paths are confined to the requesting user's directories.
"""

import shutil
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