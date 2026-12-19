"""Cron / time helpers shared by the schedule tool, REST API and scheduler.

All DateTime columns store naive UTC; cron expressions are evaluated in the
server's local timezone (matching the time injected into the system prompt).
"""

from datetime import datetime, timezone

from croniter import croniter


def utcnow() -> datetime:
    """Naive UTC now, comparable with values read back from DateTime columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def is_valid_cron(expr: str) -> bool:
    return croniter.is_valid(expr)


def next_run(expr: str, after: datetime | None = None) -> datetime:
    """Next fire time as naive UTC. ``after`` is naive UTC (default: now)."""
    base = (after or utcnow()).replace(tzinfo=timezone.utc).astimezone()
    fire = croniter(expr, base).get_next(datetime)
    return fire.astimezone(timezone.utc).replace(tzinfo=None)