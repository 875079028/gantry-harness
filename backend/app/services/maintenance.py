"""Startup repair of run / message state left behind by a process restart.

In-process runs do not survive restarts: their LangGraph tasks are gone, so
their DB records must be closed and any mid-run blocks settled, or the UI
would show cards spinning forever.
"""

import copy
import logging

from sqlalchemy import select, update

from app.agent.events import EventTranslator
from app.db import SessionLocal
from app.models import Message, MessageStatus, Run, RunStatus
from app.schemas.blocks import Block
from app.services.scheduling import utcnow

log = logging.getLogger(__name__)


def _has_unsettled_blocks(blocks: list[Block]) -> bool:
    """True when any block still looks mid-run (tool card spinning, todo
    in progress, or an interrupt waiting for a user who will never come)."""
    for block in blocks:
        if block.get("type") in ("tool", "subagent") and block.get("status") == "running":
            return True
        if block.get("type") == "plan" and any(
            todo.get("status") == "in_progress" for todo in block.get("todos") or []
        ):
            return True
        if block.get("type") == "interrupt" and not block.get("resolved"):
            return True
    return False


async def mark_stale_runs() -> None:
    """Close DB records of runs that died with the process.

    Terminal messages are swept too: blocks are mutated in place by
    EventTranslator, so a restart must settle them explicitly.
    """
    now = utcnow()
    async with SessionLocal() as db:
        await db.execute(
            update(Run)
            .where(Run.status.in_(RunStatus.ACTIVE))
            .values(status=RunStatus.ERROR, error="服务重启，运行中断", ended_at=now)
        )
        stale_msgs = (
            await db.scalars(
                select(Message).where(
                    Message.status.in_(
                        [MessageStatus.RUNNING, MessageStatus.ERROR, MessageStatus.STOPPED]
                    )
                )
            )
        ).all()
        for msg in stale_msgs:
            blocks = msg.blocks_json or []
            is_running = msg.status == MessageStatus.RUNNING
            if not is_running and not _has_unsettled_blocks(blocks):
                continue
            # deepcopy: EventTranslator mutates block dicts in place. Sharing
            # them with the loaded JSON value makes SQLAlchemy's change
            # detection compare the mutated old value against itself, see no
            # diff, and silently skip persisting blocks_json.
            translator = EventTranslator(copy.deepcopy(blocks))
            translator.mark_unfinished("stopped", expire_interrupts=True)
            msg.blocks_json = translator.blocks
            if is_running:
                msg.status = MessageStatus.ERROR
                msg.error = "后端服务重启，回答已中断"
        await db.commit()
    log.info("stale run sweep complete")
