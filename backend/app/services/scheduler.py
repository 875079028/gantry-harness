"""DB-driven task scheduler: fires due tasks as backend-triggered chats.

A single asyncio loop polls ``scheduled_tasks``; firing reuses the normal
chat pipeline (start_chat), so every execution is persisted as regular chat
messages in the task's conversation -- the chat history IS the execution log.
``next_run_at`` lives in the DB, so schedules survive restarts and missed
fires run once on the first tick after startup.
"""

import asyncio
import logging

from sqlalchemy import select

from app.agent.factory import AgentFactory
from app.agent.runs import RunHandle, RunManager
from app.db import SessionLocal
from app.models import (
    Conversation,
    PermissionMode,
    Run,
    ScheduledTask,
    ScheduledTaskStatus,
    User,
)
from app.services.chat import start_chat
from app.services.scheduling import next_run, utcnow

log = logging.getLogger(__name__)

TICK_SECONDS = 30


class TaskScheduler:
    def __init__(
        self,
        factory: AgentFactory,
        manager: RunManager,
        interval: int = TICK_SECONDS,
    ) -> None:
        self.factory = factory
        self.manager = manager
        self.interval = interval
        self._task: asyncio.Task | None = None
        self._watchers: set[asyncio.Task] = set()

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        for watcher in list(self._watchers):
            watcher.cancel()

    async def _loop(self) -> None:
        while True:
            try:
                await self._tick()
            except Exception:  # noqa: BLE001 - the loop must survive any tick error
                log.exception("scheduler tick failed")
            await asyncio.sleep(self.interval)

    async def _tick(self) -> None:
        now = utcnow()
        async with SessionLocal() as db:
            due = (
                await db.scalars(
                    select(ScheduledTask.id).where(
                        ScheduledTask.enabled.is_(True),
                        ScheduledTask.next_run_at.is_not(None),
                        ScheduledTask.next_run_at <= now,
                    )
                )
            ).all()
        for task_id in due:
            try:
                await self._fire(task_id)
            except Exception:  # noqa: BLE001 - one bad task must not block others
                log.exception("scheduled task %s failed to fire", task_id)

    async def _fire(self, task_id: int) -> None:
        async with SessionLocal() as db:
            task = await db.get(ScheduledTask, task_id)
            if (
                task is None
                or not task.enabled
                or task.next_run_at is None
                or task.next_run_at > utcnow()
            ):
                return  # paused / rescheduled between tick and fire
            conv = await db.get(Conversation, task.conversation_id)
            user = await db.get(User, task.user_id)
            if conv is None or user is None or not user.is_active:
                # Orphaned or deactivated owner: pause instead of retrying forever.
                task.enabled = False
                task.next_run_at = None
                await db.commit()
                return

            manager = self.manager
            if manager.get_active(conv.id) is not None:
                if task.run_once:
                    # Keep it due and retry next tick: a once-task must still run.
                    return
                task.last_run_at = utcnow()
                task.last_run_status = ScheduledTaskStatus.SKIPPED
                task.last_error = "会话正在回答中，本次跳过"
                task.next_run_at = next_run(task.cron)
                await db.commit()
                return

            # Advance the schedule BEFORE firing so a slow run never re-triggers.
            if task.run_once:
                task.enabled = False
                task.next_run_at = None
            else:
                task.next_run_at = next_run(task.cron)
            await db.commit()

            content = f"【定时任务：{task.name}】\n{task.prompt}"
            try:
                # Unattended run: default to allow_all for this run only, so it
                # never stalls on an approval card. The conversation's own
                # interactive mode stays untouched (read-only baselines apply).
                handle = await start_chat(
                    self.factory,
                    manager,
                    db,
                    user,
                    conv,
                    content,
                    permission_mode=PermissionMode.ALLOW_ALL,
                )
            except Exception as exc:  # noqa: BLE001 - e.g. no default model configured
                task.last_run_at = utcnow()
                task.last_run_status = ScheduledTaskStatus.ERROR
                task.last_error = str(exc)
                await db.commit()
                return
            self._spawn_watcher(task.id, handle)

    def _spawn_watcher(self, task_id: int, handle: RunHandle) -> None:
        watcher = asyncio.create_task(self._watch(task_id, handle))
        self._watchers.add(watcher)
        watcher.add_done_callback(self._watchers.discard)

    async def _watch(self, task_id: int, handle: RunHandle) -> None:
        """Record the run's outcome on the task card once the run settles.

        Approvals are auto-allowed for scheduled runs; a run can still settle
        as waiting_user if the agent calls ask_user, and the user opens the
        conversation to answer.
        """
        try:
            if handle.task is not None:
                await handle.task
        except Exception:  # noqa: BLE001 - _produce already persisted the error
            pass
        async with SessionLocal() as db:
            task = await db.get(ScheduledTask, task_id)
            if task is None:
                return  # deleted while running
            run = await db.get(Run, handle.run_id)
            task.last_run_at = utcnow()
            task.last_run_status = handle.status
            task.last_error = run.error if run else None
            await db.commit()