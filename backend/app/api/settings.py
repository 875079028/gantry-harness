"""System settings routes."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_admin
from app.db import get_db
from app.models import User
from app.schemas import SystemSettingsOut, SystemSettingsUpdate
from app.services.settings import get_setting, set_setting

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("/public", response_model=SystemSettingsOut)
async def public_settings(db: AsyncSession = Depends(get_db)):
    """Unauthenticated subset needed by the login/register page."""
    return SystemSettingsOut(
        registration_open=await get_setting(db, "registration_open"),
    )


@router.get("", response_model=SystemSettingsOut)
async def read_settings(
    db: AsyncSession = Depends(get_db), _: User = Depends(require_admin)
):
    return SystemSettingsOut(
        registration_open=await get_setting(db, "registration_open"),
    )


@router.put("", response_model=SystemSettingsOut)
async def update_settings(
    body: SystemSettingsUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    if body.registration_open is not None:
        await set_setting(db, "registration_open", body.registration_open, admin.id)
    return SystemSettingsOut(
        registration_open=await get_setting(db, "registration_open"),
    )