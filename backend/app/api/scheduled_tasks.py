"""Scheduled task list / edit / pause / delete endpoints.

Creation deliberately has no POST here: tasks are created by the agent's
manage_scheduled_task tool from inside a conversation.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.db import get_db
from app.models import Conversation, ScheduledTask, User
from app.schemas import ScheduledTaskOut, ScheduledTaskUpdate
from app.services.scheduling import is_too_frequent, is_valid_cron, next_run

router = APIRouter(prefix="/scheduled-tasks", tags=["scheduled-tasks"])


async def _get_owned(db: AsyncSession, task_id: int, user: User) -> ScheduledTask:
    task = await db.get(ScheduledTask, task_id)
    if task is None or task.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "定时任务不存在")
    return task


@router.get("", response_model=list[ScheduledTaskOut])
async def list_tasks(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stmt = (
        select(ScheduledTask, Conversation.title)
        .join(Conversation, Conversation.id == ScheduledTask.conversation_id)
        .where(ScheduledTask.user_id == user.id)
        .order_by(ScheduledTask.id.desc())
    )
    out = []
    for task, title in (await db.execute(stmt)).all():
        item = ScheduledTaskOut.model_validate(task)
        item.conversation_title = title
        out.append(item)
    return out


@router.patch("/{task_id}", response_model=ScheduledTaskOut)
async def update_task(
    task_id: int,
    body: ScheduledTaskUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    task = await _get_owned(db, task_id, user)
    reschedule = False
    if body.name is not None:
        task.name = body.name.strip()
    if body.prompt is not None:
        task.prompt = body.prompt
    if body.cron is not None and body.cron != task.cron:
        if not is_valid_cron(body.cron):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "cron 表达式无效，需为 5 段（分 时 日 月 周）",
            )
        if is_too_frequent(body.cron):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "调度频率过高，最小间隔 1 小时，秒级/分钟级任务被禁止",
            )
        task.cron = body.cron
        task.schedule_text = ""  # stale description; card falls back to cron
        reschedule = True
    if body.enabled is not None and body.enabled != task.enabled:
        task.enabled = body.enabled
        reschedule = True
    if reschedule:
        # Cron edit or pause/resume: recompute from now, or clear while paused.
        task.next_run_at = next_run(task.cron) if task.enabled else None
    await db.commit()
    await db.refresh(task)
    out = ScheduledTaskOut.model_validate(task)
    conv = await db.get(Conversation, task.conversation_id)
    out.conversation_title = conv.title if conv else ""
    return out


@router.delete("/{task_id}", status_code=204)
async def delete_task(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    task = await _get_owned(db, task_id, user)
    await db.delete(task)
    await db.commit()