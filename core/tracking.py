"""Application tracking: move opportunities through the pipeline.

Kept separate from collection: tracking operates on rows already stored by
collectors and never triggers network requests.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from core.database import Database
from core.models import TRACKING_STATUSES

logger = logging.getLogger(__name__)


class ApplicationTracker:
    def __init__(self, db: Database) -> None:
        self.db = db

    def ensure_application(self, opportunity_id: str) -> None:
        self.db.upsert_application(opportunity_id, {})

    def update_status(self, opportunity_id: str, status: str, **fields: Any) -> bool:
        if status not in TRACKING_STATUSES:
            logger.error("Invalid tracking status %r", status)
            return False
        row = self.db.conn.execute(
            "SELECT id FROM opportunities WHERE id = ?", (opportunity_id,)
        ).fetchone()
        if not row:
            logger.error("Unknown opportunity id %s", opportunity_id)
            return False
        self.db.upsert_application(opportunity_id, {"status": status, **fields})
        return True

    def search(
        self,
        category: Optional[str] = None,
        min_score: Optional[int] = None,
        location: Optional[str] = None,
        deadline_within_days: Optional[int] = None,
        min_reward: Optional[float] = None,
        status: Optional[str] = None,
        keyword: Optional[str] = None,
    ) -> list:
        """Filter opportunities by common criteria."""
        query = "SELECT * FROM opportunities WHERE 1=1"
        params: list[Any] = []
        if category:
            query += " AND category = ?"
            params.append(category)
        if min_score is not None:
            query += " AND priority_score >= ?"
            params.append(min_score)
        if location:
            query += " AND (location LIKE ? OR country LIKE ?)"
            params.extend([f"%{location}%", f"%{location}%"])
        if min_reward is not None:
            query += " AND (reward_amount >= ?)"
            params.append(min_reward)
        if status:
            query += " AND status = ?"
            params.append(status)
        if keyword:
            query += " AND (title LIKE ? OR description LIKE ?)"
            params.extend([f"%{keyword}%", f"%{keyword}%"])
        if deadline_within_days is not None:
            cutoff = (datetime.now(timezone.utc) + timedelta(days=deadline_within_days)).isoformat()
            query += " AND application_deadline IS NOT NULL AND application_deadline <= ?"
            params.append(cutoff)
        query += " ORDER BY priority_score DESC LIMIT 200"
        return self.db.conn.execute(query, params).fetchall()

    def deadline_reminders(self, within_days: int = 7) -> list[dict[str, Any]]:
        cutoff = datetime.now(timezone.utc) + timedelta(days=within_days)
        rows = self.db.conn.execute(
            "SELECT id, title, application_deadline, source_url FROM opportunities "
            "WHERE application_deadline IS NOT NULL AND application_deadline >= ? "
            "AND application_deadline <= ? AND status NOT IN ('expired', 'rejected', 'accepted') "
            "ORDER BY application_deadline",
            (datetime.now(timezone.utc).isoformat(), cutoff.isoformat()),
        ).fetchall()
        return [dict(row) for row in rows]
