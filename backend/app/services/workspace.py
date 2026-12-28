"""Per-conversation working directories.

A conversation's ``workdir`` is a posix path relative to the user's workspace
root (``""`` = the root itself). The sandbox mounts the whole workspace, so
the path never changes what the agent can see: it only selects the directory
``execute`` starts in. The value is fixed when the conversation is created and
must name an existing sub-directory, because the frontend picker only offers
those.
"""

from app.core.config import settings
from app.core.exceptions import InvalidInput

# Mirrors the conversations.workdir column length.
WORKDIR_MAX_LENGTH = 512


def normalize_workdir(raw: str) -> str:
    """Canonical form of a client-supplied workdir: ``""`` or ``"a/b/c"``.

    Surrounding whitespace and slashes are tolerated (``"/a/b/"`` -> ``"a/b"``);
    absolute paths, ``.``/``..`` segments, backslashes and overlong values are
    rejected, so the result can only ever address a sub-directory.
    """
    text = raw.strip()
    if len(text) > WORKDIR_MAX_LENGTH:
        raise InvalidInput("工作目录路径过长")
    if "\\" in text:
        raise InvalidInput("工作目录不合法")
    parts = [part for part in text.split("/") if part]
    if any(part in (".", "..") for part in parts):
        raise InvalidInput("工作目录不合法")
    return "/".join(parts)


def validate_workdir(user_id: int, raw: str) -> str:
    """Normalized workdir that exists under the user's workspace, or 422.

    ``resolve()`` follows symlinks, so a link pointing outside the workspace
    fails the containment check instead of escaping it.
    """
    workdir = normalize_workdir(raw)
    root = settings.workspace_dir(user_id).resolve()
    target = (root / workdir).resolve() if workdir else root
    if not target.is_relative_to(root) or not target.is_dir():
        raise InvalidInput("工作目录不存在或不合法")
    return workdir
