"""FastAPI application entrypoint."""

import asyncio
import logging
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.store.sqlite import AsyncSqliteStore
from sqlalchemy import select, update

from app.agent.factory import AgentFactory
from app.agent.runs import RunManager
from app.agent.sandbox import ensure_sandbox_ready
from app.api import (
    auth,
    conversations,
    files,
    mcp_servers,
    model_configs,
    scheduled_tasks,
    settings as settings_api,
    skills,
    uploads,
)
from app.core.config import BACKEND_DIR, settings
from app.db import SessionLocal
from app.models import Message, MessageStatus, Run, RunStatus
from app.services.scheduler import TaskScheduler
from app.services.scheduling import utcnow
from app.services.seed import ensure_default_admin
from app.services.settings import get_setting

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)


def _run_migrations() -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    command.upgrade(cfg, "head")


async def _mark_stale_runs() -> None:
    """In-process tasks do not survive restarts; close their DB records."""
    now = utcnow()
    async with SessionLocal() as db:
        await db.execute(
            update(Run)
            .where(Run.status.in_(RunStatus.ACTIVE))
            .values(status=RunStatus.ERROR, error="服务重启，运行中断", ended_at=now)
        )
        stale_msgs = (
            await db.scalars(select(Message).where(Message.status == MessageStatus.RUNNING))
        ).all()
        for msg in stale_msgs:
            blocks = [dict(b) for b in (msg.blocks_json or [])]
            for block in blocks:
                if block.get("type") in ("tool", "subagent") and block.get("status") == "running":
                    block["status"] = "stopped"
                elif block.get("type") == "interrupt" and not block.get("resolved"):
                    # Pending approvals die with the process: invalidate the card
                    # so the frontend hides its action buttons.
                    block["resolved"] = True
                    block["decision"] = "expired"
            msg.blocks_json = blocks
            msg.status = MessageStatus.ERROR
            msg.error = "服务重启，回答已中断"
        await db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(_run_migrations)
    async with AsyncExitStack() as stack:
        checkpointer = await stack.enter_async_context(
            AsyncSqliteSaver.from_conn_string(settings.checkpoints_db_path)
        )
        store = await stack.enter_async_context(
            AsyncSqliteStore.from_conn_string(settings.memory_db_path)
        )
        await checkpointer.setup()
        await store.setup()
        app.state.checkpointer = checkpointer
        app.state.store = store
        app.state.factory = AgentFactory(checkpointer, store)
        app.state.run_manager = RunManager()
        await _mark_stale_runs()
        await ensure_default_admin()
        # Warm the sandbox image in the background so the first chat does not
        # block on a build; failures only mean falling back to the local shell.
        async with SessionLocal() as db:
            security = await get_setting(db, "security_settings") or {}
        if security.get("sandbox_enabled", True):
            app.state.sandbox_warmup = asyncio.create_task(ensure_sandbox_ready())
        scheduler = TaskScheduler(app)
        app.state.scheduler = scheduler
        scheduler.start()
        log.info("Gantry backend ready (data dir: %s)", settings.data_dir)
        yield
        await scheduler.stop()
        warmup = getattr(app.state, "sandbox_warmup", None)
        if warmup is not None and not warmup.done():
            warmup.cancel()


app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api")
app.include_router(model_configs.router, prefix="/api")
app.include_router(conversations.router, prefix="/api")
app.include_router(settings_api.router, prefix="/api")
app.include_router(uploads.router, prefix="/api")
app.include_router(skills.router, prefix="/api")
app.include_router(mcp_servers.router, prefix="/api")
app.include_router(scheduled_tasks.router, prefix="/api")
app.include_router(files.router, prefix="/api")


@app.get("/api/health")
async def health():
    return {"status": "ok", "app": settings.app_name}