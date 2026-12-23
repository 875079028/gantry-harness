"""System settings KV helpers (app.db)."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import SystemSetting

DEFAULTS: dict[str, Any] = {
    "registration_open": True,
    # Global approval policy for the "ask" permission mode. execute_rules are
    # glob patterns matched against the full command; first hit wins, "ask"
    # rules pause for approval and unmatched commands run without approval.
    "security_settings": {
        "execute_policy": "always_ask",
        "execute_rules": [],
        "delete_approval": True,
        "memory_write_approval": True,
        "schedule_approval": True,
        # Run execute in a per-user Docker container; falls back to local
        # shell when Docker is unavailable on the server.
        "sandbox_enabled": True,
        "sandbox_network": True,
    },
}


async def get_setting(db: AsyncSession, key: str) -> Any:
    row = await db.get(SystemSetting, key)
    if row is None:
        return DEFAULTS.get(key)
    return row.value_json.get("value", DEFAULTS.get(key))


async def get_security_settings(db: AsyncSession) -> dict[str, Any]:
    """Security settings with demo-mode overrides applied.

    Demo deployments force the sandbox on, so a stale stored ``false`` cannot
    disable isolation; regular deployments use the stored value as-is.
    """
    security = dict(await get_setting(db, "security_settings") or {})
    if settings.demo_mode:
        security["sandbox_enabled"] = True
    return security


async def get_registration_open(db: AsyncSession) -> bool:
    """Registration flag with demo-mode override: demo deployments stay closed."""
    if settings.demo_mode:
        return False
    return bool(await get_setting(db, "registration_open"))


async def set_setting(
    db: AsyncSession, key: str, value: Any, user_id: int | None
) -> None:
    row = await db.get(SystemSetting, key)
    if row is None:
        row = SystemSetting(key=key, value_json={"value": value}, updated_by=user_id)
        db.add(row)
    else:
        row.value_json = {"value": value}
        row.updated_by = user_id
    await db.commit()