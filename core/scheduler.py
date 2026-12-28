"""Collector frequency and scheduling policy (Africa/Nairobi aware)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

try:
    NAIROBI = ZoneInfo("Africa/Nairobi")
except Exception:  # pragma: no cover - tzdata missing fallback
    NAIROBI = timezone(timedelta(hours=3))  # type: ignore[name-defined]


def now_nairobi(now: Optional[datetime] = None) -> datetime:
    return (now or datetime.now(timezone.utc)).astimezone(NAIROBI)


def is_due(
    frequency: str,
    last_success: Optional[datetime],
    now: Optional[datetime] = None,
    weekly_day: int = 0,  # Monday
) -> bool:
    """Decide whether a collector should run at this moment."""
    if frequency == "every_run":
        return True
    if last_success is None:
        return True

    now_nrb = now_nairobi(now)
    last_nrb = now_nairobi(last_success)

    if frequency == "daily":
        return last_nrb.date() < now_nrb.date()

    if frequency == "weekly":
        if last_nrb.date() == now_nrb.date():
            return False
        if now_nrb.weekday() != weekly_day:
            return False
        return last_nrb.date() < now_nrb.date()

    logger.warning("Unknown frequency %r; treating as every_run", frequency)
    return True


def due_collectors(
    collector_states: dict[str, tuple[str, Optional[datetime]]],
    now: Optional[datetime] = None,
) -> list[str]:
    """Given {name: (frequency, last_success)}, return names due now."""
    return [
        name for name, (frequency, last_success) in collector_states.items()
        if is_due(frequency, last_success, now)
    ]
