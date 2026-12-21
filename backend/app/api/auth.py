"""Authentication: register / login / refresh / me."""

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_current_user
from app.core.security import (
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.db import get_db
from app.models import Role, User
from app.schemas import (
    LoginRequest,
    PasswordChangeRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPair,
    UserOut,
)
from app.services.settings import get_registration_open

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_pair(user: User) -> TokenPair:
    return TokenPair(
        access_token=create_token(user.id, "access"),
        refresh_token=create_token(user.id, "refresh"),
        user=UserOut.model_validate(user),
    )


@router.post("/register", response_model=TokenPair, status_code=201)
async def register(body: RegisterRequest, db: AsyncSession = Depends(get_db)):
    if not await get_registration_open(db):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "注册已关闭，请联系管理员")
    exists = await db.scalar(
        select(func.count()).select_from(User).where(User.username == body.username)
    )
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, "该邮箱已注册")
    # The seeded admin always exists before registration opens, so every
    # registered account is a member.
    user = User(
        username=body.username,
        nickname=body.nickname,
        password_hash=hash_password(body.password),
        role=Role.MEMBER,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return _token_pair(user)


@router.post("/login", response_model=TokenPair)
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    user = await db.scalar(select(User).where(User.username == body.username))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "邮箱或密码错误")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "账号已禁用")
    return _token_pair(user)


@router.post("/refresh", response_model=TokenPair)
async def refresh(body: RefreshRequest, db: AsyncSession = Depends(get_db)):
    try:
        user_id = decode_token(body.refresh_token, "refresh")
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "refresh token 无效")
    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "账号不存在或已禁用")
    return _token_pair(user)


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)):
    return user


@router.post("/password", response_model=UserOut)
async def change_password(
    body: PasswordChangeRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Update nickname and/or password; changing password requires the old one.

    In demo mode the shared ``admin`` account must keep its documented
    credentials, so password changes for the admin role are refused (nickname
    edits are still allowed). Regular deployments allow admin password changes.
    """
    if body.new_password is None and body.nickname is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "没有需要修改的内容")
    if body.new_password is not None:
        if settings.demo_mode and user.role == Role.ADMIN:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "演示模式下管理员密码不支持在页面修改"
            )
        if not body.old_password or not verify_password(body.old_password, user.password_hash):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "原密码错误")
        user.password_hash = hash_password(body.new_password)
    if body.nickname is not None:
        user.nickname = body.nickname
    await db.commit()
    await db.refresh(user)
    return user