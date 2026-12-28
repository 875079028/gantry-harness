"""FastAPI dependencies: DB session, current user, admin guard, lifespan singletons."""

from typing import Any

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.factory import AgentFactory
from app.agent.runs import RunManager
from app.core.security import decode_token
from app.db import get_db
from app.models import Role, User

_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "未登录")
    try:
        user_id = decode_token(credentials.credentials, "access")
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "登录已过期，请重新登录")
    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "账号不存在或已禁用")
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != Role.ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "需要管理员权限")
    return user


def get_run_manager(request: Request) -> RunManager:
    """Lifespan-created run registry; a Depends() seam so tests can override
    it instead of monkeypatching app.state."""
    return request.app.state.run_manager


def get_agent_factory(request: Request) -> AgentFactory:
    """Lifespan-created agent cache; skill / MCP / knowledge APIs bump it."""
    return request.app.state.factory


def get_checkpointer(request: Request) -> Any:
    """Lifespan-created LangGraph checkpointer (thread cleanup on delete)."""
    return request.app.state.checkpointer