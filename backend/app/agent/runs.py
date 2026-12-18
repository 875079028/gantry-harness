"""In-process run management.

One active run per conversation. A run owns an event buffer plus live
subscribers (SSE connections); disconnecting a subscriber does NOT stop the
run -- only the explicit stop endpoint does.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from app.models import RunStatus

FinalizeFn = Callable[[str, str | None], Awaitable[None]]

_TERMINAL_STATUS = {
    "run_done": RunStatus.DONE,
    "run_stopped": RunStatus.STOPPED,
    "run_error": RunStatus.ERROR,
}


@dataclass
class RunHandle:
    run_id: int
    conversation_id: int
    message_id: int
    status: str = RunStatus.RUNNING
    finalize: FinalizeFn | None = None
    task: asyncio.Task | None = None
    buffer: list[dict] = field(default_factory=list)
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    pending_interrupts: dict[str, dict] = field(default_factory=dict)
    _seq: int = 0
    _finalized: bool = False

    @property
    def active(self) -> bool:
        return self.status in RunStatus.ACTIVE

    def publish(self, event_type: str, payload: dict | None = None) -> None:
        self._seq += 1
        event = {
            "type": event_type,
            "run_id": self.run_id,
            "seq": self._seq,
            "ts": int(time.time() * 1000),
            "payload": payload or {},
        }
        self.buffer.append(event)
        for queue in list(self.subscribers):
            queue.put_nowait(event)
        if event_type in _TERMINAL_STATUS:
            self.status = _TERMINAL_STATUS[event_type]
            self._close_subscribers()

    def _close_subscribers(self) -> None:
        for queue in list(self.subscribers):
            queue.put_nowait(None)  # sentinel: stream finished
        self.subscribers.clear()

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        for event in self.buffer:
            queue.put_nowait(event)
        if self.active:
            self.subscribers.add(queue)
        else:
            queue.put_nowait(None)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self.subscribers.discard(queue)

    async def finish(self, status: str, error: str | None = None) -> None:
        """Idempotent terminal transition; persists via the finalize callback."""
        if self._finalized:
            return
        self._finalized = True
        if self.finalize is not None:
            await self.finalize(status, error)


class RunManager:
    def __init__(self) -> None:
        self._runs: dict[int, RunHandle] = {}

    def get(self, conversation_id: int) -> RunHandle | None:
        return self._runs.get(conversation_id)

    def get_active(self, conversation_id: int) -> RunHandle | None:
        handle = self._runs.get(conversation_id)
        return handle if handle is not None and handle.active else None

    def register(self, handle: RunHandle) -> None:
        if self.get_active(handle.conversation_id) is not None:
            raise RuntimeError("conversation already has an active run")
        self._runs[handle.conversation_id] = handle

    async def stop(self, conversation_id: int) -> bool:
        handle = self.get_active(conversation_id)
        if handle is None:
            return False
        if handle.status == RunStatus.WAITING_USER:
            # Paused on an interrupt: no task to cancel, finalize directly.
            await handle.finish(RunStatus.STOPPED)
            return True
        if handle.task is not None and not handle.task.done():
            handle.task.cancel()
        return True