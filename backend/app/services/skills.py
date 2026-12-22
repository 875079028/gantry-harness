"""Skill installation from zip archives.

Layout:
- data/skills/{name}/        actual skill directories (SKILL.md + assets)
- data/skills-enabled/       copy view of enabled skills, mounted at /skills/
                             in the agent backend (deepagents scans subdirs)

A zip must contain SKILL.md (root or a single top-level folder). The skill
name comes from the frontmatter, falling back to the folder / zip name.
Installing a skill with an existing name replaces it.
"""

import io
import re
import shutil
import zipfile
from pathlib import Path

import frontmatter
import yaml
from fastapi import HTTPException, status

from app.core.config import settings

SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
MAX_ZIP_MB = 20
MAX_UNZIP_MB = 100  # zip-bomb guard: cap the declared uncompressed total


def skills_dir() -> Path:
    path = settings.data_dir / "skills"
    path.mkdir(parents=True, exist_ok=True)
    return path


def enabled_view_dir() -> Path:
    path = settings.data_dir / "skills-enabled"
    path.mkdir(parents=True, exist_ok=True)
    return path


def parse_skill_md(text: str) -> tuple[str | None, str]:
    """Extract (name, description) from SKILL.md YAML frontmatter."""
    try:
        meta = frontmatter.loads(text).metadata
    except yaml.YAMLError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    name = str(meta.get("name") or "").strip() or None
    description = str(meta.get("description") or "").strip()
    return name, description[:1024]


def install_skill_zip(filename: str, data: bytes) -> tuple[str, str]:
    """Validate + extract a skill zip; returns (name, description)."""
    if len(data) > MAX_ZIP_MB * 1024 * 1024:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"压缩包超过 {MAX_ZIP_MB}MB 限制"
        )
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "不是有效的 zip 压缩包")

    with zf:
        if sum(i.file_size for i in zf.infolist()) > MAX_UNZIP_MB * 1024 * 1024:
            raise HTTPException(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                f"解压后体积超过 {MAX_UNZIP_MB}MB 限制",
            )
        entries = [n for n in zf.namelist() if not n.startswith("__MACOSX")]
        candidates = [
            n for n in entries if n.rsplit("/", 1)[-1] == "SKILL.md" and n.count("/") <= 1
        ]
        if not candidates:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "压缩包内必须包含 SKILL.md（根目录或单层文件夹内）",
            )
        skill_md = min(candidates, key=lambda n: n.count("/"))
        base = skill_md[: -len("SKILL.md")]  # "" or "folder/"
        name, description = parse_skill_md(
            zf.read(skill_md).decode("utf-8", errors="replace")
        )
        if not name:
            name = base.strip("/").split("/")[-1] if base else Path(filename).stem
        name = name.lower()
        if not SKILL_NAME_RE.match(name):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "skill 名称须为小写字母/数字/连字符（可在 SKILL.md frontmatter 的 name 字段指定）",
            )

        target = skills_dir() / name
        if target.exists():
            shutil.rmtree(target)  # same name -> replace
        target.mkdir(parents=True)
        root_resolved = target.resolve()
        for member in entries:
            if not member.startswith(base) or member.endswith("/"):
                continue
            rel = member[len(base):]
            if not rel:
                continue
            dest = (target / rel).resolve()
            if not dest.is_relative_to(root_resolved):  # zip-slip guard
                shutil.rmtree(target)
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT, "压缩包含非法路径"
                )
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(zf.read(member))
    return name, description


def read_skill_md(name: str) -> tuple[dict, str]:
    """Read SKILL.md, split into (frontmatter meta, markdown body)."""
    path = skills_dir() / name / "SKILL.md"
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "SKILL.md 不存在")
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        post = frontmatter.loads(text)
        meta = post.metadata if isinstance(post.metadata, dict) else {}
        return meta, post.content
    except yaml.YAMLError:
        return {}, text


def remove_skill_files(name: str) -> None:
    target = skills_dir() / name
    if target.exists():
        shutil.rmtree(target)


def sync_enabled_view(enabled_names: list[str]) -> None:
    """Rebuild the enabled-skills view so only enabled skills are visible to agents.

    Copies instead of symlinking: FilesystemBackend(virtual_mode=True) resolves
    each child path and silently drops entries whose real target lies outside
    its root_dir, so symlinks into data/skills/ would make /skills/ appear empty.
    """
    view = enabled_view_dir()
    for child in view.iterdir():
        if child.is_symlink() or child.is_file():
            child.unlink()
        elif child.is_dir():
            shutil.rmtree(child)
    for name in enabled_names:
        source = skills_dir() / name
        if not source.is_dir():
            continue
        shutil.copytree(source, view / name)