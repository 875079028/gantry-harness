"""Uploaded file handling: storage, text extraction, multimodal message parts.

Images are embedded as base64 image blocks (model sees them directly).
Documents are text-extracted and injected as text (provider-agnostic), while
the original file stays readable by the agent under /uploads/.
"""

import asyncio
import base64
import uuid
from datetime import date
from pathlib import Path

from fastapi import UploadFile

from app.core.config import settings
from app.core.exceptions import InvalidInput, NotFound, PayloadTooLarge
from app.models import FileKind

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
DOCUMENT_EXTS = {".pdf", ".txt", ".md", ".docx"}
ALLOWED_EXTS = IMAGE_EXTS | DOCUMENT_EXTS

IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def file_kind(ext: str) -> FileKind:
    return FileKind.IMAGE if ext in IMAGE_EXTS else FileKind.DOCUMENT


async def read_upload(upload: UploadFile, limit_mb: int, *, empty_message: str) -> bytes:
    """Read an upload to memory with a hard size cap.

    Streams in chunks and aborts as soon as the limit is crossed, instead of
    buffering an arbitrarily large body before the size check.
    """
    limit = limit_mb * 1024 * 1024
    chunks: list[bytes] = []
    size = 0
    while chunk := await upload.read(1024 * 1024):
        size += len(chunk)
        if size > limit:
            raise PayloadTooLarge(f"文件超过 {limit_mb}MB 限制")
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise InvalidInput(empty_message)
    return data


async def save_upload(user_id: int, upload: UploadFile) -> dict:
    """Validate and persist an upload under the user's isolated directory."""
    original = upload.filename or "file"
    ext = Path(original).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise InvalidInput(
            f"不支持的文件类型 {ext or '(无扩展名)'}，支持：图片(png/jpg/webp/gif) 与文档(pdf/txt/md/docx)",
        )
    kind = file_kind(ext)
    limit_mb = settings.max_image_mb if kind == FileKind.IMAGE else settings.max_document_mb
    data = await read_upload(upload, limit_mb, empty_message="文件为空")

    # Shard into YYYY/MM subdirectories so long-lived deployments don't end
    # up with thousands of files in one flat directory.
    directory = settings.uploads_dir(user_id) / date.today().strftime("%Y/%m")
    directory.mkdir(parents=True, exist_ok=True)
    file_id = f"{uuid.uuid4().hex}{ext}"
    await asyncio.to_thread((directory / file_id).write_bytes, data)
    return {
        "id": file_id,
        "name": original,
        "mime": IMAGE_MIME.get(ext, "application/octet-stream"),
        "size": len(data),
        "kind": kind,
    }


def _user_file(user_id: int, file_id: str) -> Path:
    # file_id is a server-generated uuid + ext; reject anything path-like.
    if "/" in file_id or "\\" in file_id or ".." in file_id:
        raise InvalidInput("非法附件引用")
    root = settings.uploads_dir(user_id)
    path = root / file_id
    if path.is_file():
        return path
    # Uploads live in YYYY/MM shards; scan them for the file.
    for shard in root.glob("????/??"):
        candidate = shard / file_id
        if candidate.is_file():
            return candidate
    raise NotFound(f"附件不存在：{file_id}")


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in (".txt", ".md"):
        return path.read_text(encoding="utf-8", errors="replace")
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return "\n\n".join(page.extract_text() or "" for page in reader.pages)
    if ext == ".docx":
        from docx import Document

        document = Document(str(path))
        return "\n".join(p.text for p in document.paragraphs)
    return ""


def build_message_content(
    user_id: int, text: str, attachments: list[dict]
) -> str | list[dict]:
    """Build the HumanMessage content: plain text, or multimodal blocks."""
    if not attachments:
        return text

    parts: list[dict] = [{"type": "text", "text": text}]
    doc_texts: list[str] = []
    for att in attachments:
        path = _user_file(user_id, att["id"])
        if att.get("kind") == FileKind.IMAGE:
            encoded = base64.b64encode(path.read_bytes()).decode()
            mime = att.get("mime") or IMAGE_MIME.get(path.suffix.lower(), "image/png")
            parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{encoded}"},
                }
            )
        else:
            content = extract_text(path)[: settings.max_document_chars]
            doc_texts.append(f"【文档：{att.get('name', path.name)}】\n{content}")
    if doc_texts:
        parts.append(
            {
                "type": "text",
                "text": "以下是用户随消息上传的文档内容：\n\n" + "\n\n---\n\n".join(doc_texts),
            }
        )
    return parts
