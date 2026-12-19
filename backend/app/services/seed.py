"""First-run initialization: seed the default admin account."""

import logging

from sqlalchemy import func, select

from app.core.config import settings
from app.core.security import hash_password
from app.db import SessionLocal
from app.models import Role, User

log = logging.getLogger(__name__)


async def ensure_default_admin() -> None:
    """Create the default admin only when the user table is empty (idempotent)."""
    async with SessionLocal() as db:
        count = await db.scalar(select(func.count()).select_from(User))
        if count:
            return
        db.add(
            User(
                username=settings.default_admin_username,
                nickname="管理员",
                password_hash=hash_password(settings.default_admin_password),
                role=Role.ADMIN,
            )
        )
        await db.commit()
        log.info(
            "Seeded default admin '%s' — change the password after first login",
            settings.default_admin_username,
        )