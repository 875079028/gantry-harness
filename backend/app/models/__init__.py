"""SQLAlchemy models for app.db.

LangGraph checkpoint / memory schemas live in their own databases and are
managed by LangGraph itself, not here.
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Role(StrEnum):
    ADMIN = "admin"
    MEMBER = "member"


class ModelKind(StrEnum):
    CHAT = "chat"
    EMBEDDING = "embedding"
    # Reserved: config CRUD only, generation feature not implemented yet.
    IMAGE = "image"


class ThinkingMode(StrEnum):
    """Per-model thinking toggle; maps to provider-specific request params."""

    DEFAULT = "default"
    ON = "on"
    OFF = "off"


class InputModality(StrEnum):
    TEXT = "text"
    IMAGE = "image"


class PermissionMode(StrEnum):
    ASK = "ask"
    ALLOW_ALL = "allow_all"


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class MessageStatus(StrEnum):
    RUNNING = "running"
    DONE = "done"
    STOPPED = "stopped"
    ERROR = "error"


class RunStatus(StrEnum):
    RUNNING = "running"
    WAITING_USER = "waiting_user"
    DONE = "done"
    STOPPED = "stopped"
    ERROR = "error"


# A tuple assigned in a StrEnum body would become a member, so ACTIVE is
# attached after the class: statuses that keep a run occupying its slot.
RunStatus.ACTIVE = (RunStatus.RUNNING, RunStatus.WAITING_USER)


class InterruptDecision(StrEnum):
    """User's answer to a pending interrupt card."""

    APPROVE = "approve"
    REJECT = "reject"
    EDIT = "edit"
    ANSWER = "answer"


class ScheduledTaskStatus(StrEnum):
    """Summary of a task's latest trigger, shown on the task card."""

    DONE = "done"
    ERROR = "error"
    SKIPPED = "skipped"  # conversation busy at fire time
    WAITING_USER = "waiting_user"  # run paused on an approval / question


class McpTransport(StrEnum):
    SSE = "sse"
    STREAMABLE_HTTP = "streamable_http"


class FileKind(StrEnum):
    IMAGE = "image"
    DOCUMENT = "document"


class DocStatus(StrEnum):
    """Indexing lifecycle of a knowledge-base document."""

    PENDING = "pending"
    INDEXING = "indexing"
    DONE = "done"
    ERROR = "error"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Login account: an email address for registrations; the seeded admin
    # may hold a plain name (login does not enforce the format).
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    nickname: Mapped[str] = mapped_column(String(32), default="", server_default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default=Role.MEMBER)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class ModelConfig(Base):
    __tablename__ = "model_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)  # chat | embedding | image
    name: Mapped[str] = mapped_column(String(64), unique=True)
    base_url: Mapped[str] = mapped_column(String(255))
    api_key_enc: Mapped[str] = mapped_column(Text)
    model_name: Mapped[str] = mapped_column(String(128))
    params_json: Mapped[dict] = mapped_column(JSON, default=dict)
    embed_dim: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Provider id from services.model_providers; drives thinking param injection.
    provider: Mapped[str] = mapped_column(
        String(32), default="other", server_default="other"
    )
    # ["text", "image"]; None = unknown, treated as text+image for compatibility.
    input_modalities: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Context window; feeds the model profile so summarization uses fractions.
    max_input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    thinking: Mapped[str] = mapped_column(
        String(16), default=ThinkingMode.DEFAULT, server_default="default"
    )
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(128), default="新对话")
    model_config_id: Mapped[int | None] = mapped_column(
        ForeignKey("model_configs.id"), nullable=True
    )
    # ask = approve sensitive calls per global security settings;
    # allow_all = skip all approvals (read-only baselines still apply).
    permission_mode: Mapped[str] = mapped_column(
        String(16), default=PermissionMode.ASK, server_default=PermissionMode.ASK
    )
    # Shell start directory, fixed at creation: a posix path relative to the
    # user's workspace root ("" = root). It never changes what the file tools
    # can see, only where ``execute`` starts.
    workdir: Mapped[str] = mapped_column(String(512), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (UniqueConstraint("conversation_id", "seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text, default="")
    # Ordered block sequence; history replay renders exactly like live streaming.
    blocks_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default=MessageStatus.DONE)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    usage_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), default=RunStatus.RUNNING)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[dict] = mapped_column(JSON)
    updated_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class Skill(Base):
    __tablename__ = "skills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class McpServer(Base):
    __tablename__ = "mcp_servers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    transport: Mapped[str] = mapped_column(String(32))  # sse | streamable_http
    config_json: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class ScheduledTask(Base):
    """A cron-scheduled chat trigger bound to its creating conversation.

    Firing sends ``prompt`` as a user message into the conversation via the
    normal chat pipeline, so the chat history IS the execution log; the
    last_run_* columns are only a card-facing summary.
    """

    __tablename__ = "scheduled_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(64))
    prompt: Mapped[str] = mapped_column(Text)
    # 5-field cron expression, evaluated in the server's local timezone.
    cron: Mapped[str] = mapped_column(String(64))
    schedule_text: Mapped[str] = mapped_column(String(64), default="", server_default="")
    run_once: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    # Naive UTC, like every DateTime column here; NULL while paused.
    next_run_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_run_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )