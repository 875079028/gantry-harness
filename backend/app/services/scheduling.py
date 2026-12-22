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


MIN_INTERVAL_SECONDS = 3600


def is_too_frequent(expr: str) -> bool:
    """Reject sub-hourly schedules (token-consumption abuse guard).

    Samples consecutive fire times instead of parsing fields so patterns
    like "0,1 9 * * *" (hourly-looking but 1-minute apart) are caught too.
    """
    it = croniter(expr, datetime.now().astimezone())
    prev = it.get_next(datetime)
    for _ in range(12):
        nxt = it.get_next(datetime)
        if (nxt - prev).total_seconds() < MIN_INTERVAL_SECONDS:
            return True
        prev = nxt
    return False


def next_run(expr: str, after: datetime | None = None) -> datetime:
    """Next fire time as naive UTC. ``after`` is naive UTC (default: now)."""
    base = (after or utcnow()).replace(tzinfo=timezone.utc).astimezone()
    fire = croniter(expr, base).get_next(datetime)
    return fire.astimezone(timezone.utc).replace(tzinfo=None)