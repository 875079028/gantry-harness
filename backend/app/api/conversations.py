"""Conversation / message CRUD + chat SSE / stop / resume endpoints."""

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.factory import AgentFactory
from app.agent.runs import RunManager
from app.core.config import settings
from app.core.deps import (
    get_agent_factory,
    get_checkpointer,
    get_current_user,
    get_run_manager,
)
from app.db import get_db
from app.models import (
    Conversation,
    Message,
    ModelConfig,
    ModelKind,
    Run,
    User,
)
from app.schemas import (
    ChatRequest,
    ConversationCreate,
    ConversationOut,
    ConversationUpdate,
    MessageOut,
    ResumeRequest,
    RunOut,
)
from app.schemas.blocks import Block
from app.services.chat import (
    resume_run,
    sse_events,
    start_chat,
    thread_id,
)
from app.services.workspace import validate_workdir

router = APIRouter(prefix="/conversations", tags=["conversations"])

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",  # disable nginx buffering
    "Connection": "keep-alive",
}


async def _get_owned(
    db: AsyncSession, conversation_id: int, user: User
) -> Conversation:
    conv = await db.get(Conversation, conversation_id)
    if conv is None or conv.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "会话不存在")
    return conv


async def _validate_chat_config(db: AsyncSession, config_id: int) -> None:
    config = await db.get(ModelConfig, config_id)
    if config is None or config.kind != ModelKind.CHAT:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "对话模型配置无效")


@router.get("", response_model=list[ConversationOut])
async def list_conversations(
    q: str | None = Query(None, max_length=100),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stmt = select(Conversation).where(Conversation.user_id == user.id)
    keyword = (q or "").strip()
    if keyword:
        # Case-insensitive substring match; autoescape treats %/_ literally.
        stmt = stmt.where(
            func.lower(Conversation.title).contains(keyword.lower(), autoescape=True)
        )
    stmt = (
        stmt.order_by(Conversation.last_message_at.desc().nulls_last(), Conversation.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return (await db.scalars(stmt)).all()


@router.post("", response_model=ConversationOut, status_code=201)
async def create_conversation(
    body: ConversationCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if body.model_config_id is not None:
        await _validate_chat_config(db, body.model_config_id)
    conv = Conversation(
        user_id=user.id,
        title=body.title,
        model_config_id=body.model_config_id,
        permission_mode=body.permission_mode,
        workdir=validate_workdir(user.id, body.workdir),
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return conv


@router.get("/{conversation_id}", response_model=ConversationOut)
async def get_conversation(
    conversation_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return await _get_owned(db, conversation_id, user)


@router.patch("/{conversation_id}", response_model=ConversationOut)
async def update_conversation(
    conversation_id: int,
    body: ConversationUpdate,
    manager: RunManager = Depends(get_run_manager),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conv = await _get_owned(db, conversation_id, user)
    if (
        body.model_config_id is not None
        and body.model_config_id != conv.model_config_id
    ):
        # Detail rule: never switch models while an answer is in flight.
        if manager.get_active(conv.id) is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "回答进行中，不能切换模型，请先停止或等待完成"
            )
        await _validate_chat_config(db, body.model_config_id)
        conv.model_config_id = body.model_config_id
    if (
        body.permission_mode is not None
        and body.permission_mode != conv.permission_mode
    ):
        # Same guard as model switching: approval rules are baked into the
        # agent, so never change them mid-run (incl. pending approvals).
        if manager.get_active(conv.id) is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "回答进行中，不能切换权限模式，请先停止或等待完成",
            )
        conv.permission_mode = body.permission_mode
    if body.title is not None:
        conv.title = body.title
    await db.commit()
    await db.refresh(conv)
    return conv


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: int,
    manager: RunManager = Depends(get_run_manager),
    checkpointer: Any = Depends(get_checkpointer),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conv = await _get_owned(db, conversation_id, user)
    if manager.get_active(conv.id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "回答进行中，不能删除会话")
    # Runs, messages and scheduled tasks cascade via their FK ondelete rules.
    await db.delete(conv)
    await db.commit()
    manager.discard(conv.id)
    # Best-effort cleanup of the LangGraph thread.
    deleter = getattr(checkpointer, "adelete_thread", None)
    if deleter is not None:
        try:
            await deleter(thread_id(user.id, conv.id))
        except Exception:  # noqa: BLE001 - checkpoint cleanup is non-critical
            pass


def _slim_history_blocks(blocks: list[Block] | None) -> list[Block] | None:
    """Cap oversized tool args / reasoning text in history payloads.

    Tool results are already stored as previews; the remaining weight comes
    from full tool arguments (e.g. write_file contents) and long thinking
    text. Truncated blocks carry a flag so the frontend lazily fetches the
    full block on expand. Never mutate the ORM-owned dicts in place.
    """
    if not blocks:
        return blocks
    limit = settings.tool_result_preview_chars
    out: list[dict] = []
    for block in blocks:
        if block.get("type") == "tool":
            args = block.get("args") or {}
            if len(json.dumps(args, ensure_ascii=False)) > limit:
                block = {**block, "args": {}, "args_truncated": True}
        elif block.get("type") == "reasoning":
            text = block.get("text") or ""
            if len(text) > limit:
                block = {**block, "text": text[:limit], "text_truncated": True}
        out.append(block)
    return out


@router.get("/{conversation_id}/messages", response_model=list[MessageOut])
async def list_messages(
    conversation_id: int,
    limit: int = Query(20, ge=1, le=100),
    before_seq: int | None = Query(None, ge=1),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Latest page of history (ascending); older pages via before_seq."""
    await _get_owned(db, conversation_id, user)
    stmt = select(Message).where(Message.conversation_id == conversation_id)
    if before_seq is not None:
        stmt = stmt.where(Message.seq < before_seq)
    stmt = stmt.order_by(Message.seq.desc()).limit(limit)
    msgs = list(reversed((await db.scalars(stmt)).all()))
    out: list[MessageOut] = []
    for msg in msgs:
        item = MessageOut.model_validate(msg)
        item.blocks_json = _slim_history_blocks(item.blocks_json)
        out.append(item)
    return out


@router.get("/{conversation_id}/messages/{message_id}/blocks/{block_id}")
async def get_message_block(
    conversation_id: int,
    message_id: int,
    block_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Full (unslimmed) block, fetched lazily when a card is expanded."""
    await _get_owned(db, conversation_id, user)
    msg = await db.get(Message, message_id)
    if msg is None or msg.conversation_id != conversation_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "消息不存在")
    block = next(
        (b for b in (msg.blocks_json or []) if b.get("id") == block_id), None
    )
    if block is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "内容块不存在")
    return block


@router.get("/{conversation_id}/run", response_model=RunOut | None)
async def get_run_status(
    conversation_id: int,
    manager: RunManager = Depends(get_run_manager),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Latest run state; lets the frontend decide whether to reattach SSE."""
    await _get_owned(db, conversation_id, user)
    handle = manager.get(conversation_id)
    if handle is not None:
        return RunOut(
            id=handle.run_id,
            conversation_id=conversation_id,
            message_id=handle.message_id,
            status=handle.status,
            error=handle.error,
            started_at=handle.started_at,
            ended_at=handle.ended_at,
        )
    return await db.scalar(
        select(Run)
        .where(Run.conversation_id == conversation_id)
        .order_by(Run.id.desc())
        .limit(1)
    )


@router.post("/{conversation_id}/chat")
async def chat(
    conversation_id: int,
    body: ChatRequest,
    factory: AgentFactory = Depends(get_agent_factory),
    manager: RunManager = Depends(get_run_manager),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conv = await _get_owned(db, conversation_id, user)
    handle = await start_chat(
        factory,
        manager,
        db,
        user,
        conv,
        body.content,
        body.attachments,
    )
    return StreamingResponse(
        sse_events(handle), media_type="text/event-stream", headers=SSE_HEADERS
    )


@router.get("/{conversation_id}/stream")
async def reattach_stream(
    conversation_id: int,
    manager: RunManager = Depends(get_run_manager),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Reattach to an in-flight run (page refresh / reconnect)."""
    await _get_owned(db, conversation_id, user)
    handle = manager.get_active(conversation_id)
    if handle is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "当前没有进行中的回答")
    return StreamingResponse(
        sse_events(handle), media_type="text/event-stream", headers=SSE_HEADERS
    )


@router.post("/{conversation_id}/stop", status_code=204)
async def stop_run(
    conversation_id: int,
    manager: RunManager = Depends(get_run_manager),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    await _get_owned(db, conversation_id, user)
    stopped = await manager.stop(conversation_id)
    if not stopped:
        raise HTTPException(status.HTTP_409_CONFLICT, "当前没有进行中的回答")


@router.post("/{conversation_id}/resume")
async def resume(
    conversation_id: int,
    body: ResumeRequest,
    factory: AgentFactory = Depends(get_agent_factory),
    manager: RunManager = Depends(get_run_manager),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conv = await _get_owned(db, conversation_id, user)
    handle = await resume_run(
        factory,
        manager,
        db,
        user,
        conv,
        body,
    )
    return StreamingResponse(
        sse_events(handle), media_type="text/event-stream", headers=SSE_HEADERS
    )