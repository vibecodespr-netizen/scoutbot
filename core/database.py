"""SQLite persistence: schema, migrations, deduplication-aware upserts, backups."""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from core.models import OpportunityItem, utcnow

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS opportunities (
    id TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_url TEXT NOT NULL,
    canonical_url TEXT,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    category TEXT NOT NULL,
    subcategory TEXT,
    organization TEXT,
    location TEXT,
    country TEXT,
    remote_type TEXT DEFAULT 'unknown',
    eligible_countries TEXT DEFAULT '[]',
    kenya_eligible INTEGER,
    africa_eligible INTEGER,
    experience_level TEXT,
    required_skills TEXT DEFAULT '[]',
    reward_amount REAL,
    reward_currency TEXT,
    compensation_type TEXT DEFAULT 'unknown',
    funding_benefits TEXT DEFAULT '[]',
    event_date TEXT,
    application_deadline TEXT,
    deadline_timezone TEXT DEFAULT 'Africa/Nairobi',
    posted_at TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    last_verified_at TEXT,
    last_reported_at TEXT,
    verification_status TEXT DEFAULT 'unverified',
    priority_score INTEGER,
    priority_reasons TEXT DEFAULT '[]',
    status TEXT DEFAULT 'discovered',
    metadata TEXT DEFAULT '{}',
    UNIQUE(fingerprint)
);

CREATE INDEX IF NOT EXISTS idx_opportunities_category ON opportunities(category);
CREATE INDEX IF NOT EXISTS idx_opportunities_status ON opportunities(status);
CREATE INDEX IF NOT EXISTS idx_opportunities_score ON opportunities(priority_score DESC);
CREATE INDEX IF NOT EXISTS idx_opportources_deadline ON opportunities(application_deadline);
CREATE INDEX IF NOT EXISTS idx_opportunities_source ON opportunities(source_name);

CREATE TABLE IF NOT EXISTS opportunity_updates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id TEXT NOT NULL REFERENCES opportunities(id),
    field_name TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    detected_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_updates_opportunity ON opportunity_updates(opportunity_id);

CREATE TABLE IF NOT EXISTS collectors (
    name TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    frequency TEXT NOT NULL,
    description TEXT DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_success_at TEXT,
    last_attempt_at TEXT
);

CREATE TABLE IF NOT EXISTS collector_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collector_name TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    success INTEGER,
    items_found INTEGER DEFAULT 0,
    new_items INTEGER DEFAULT 0,
    updated_items INTEGER DEFAULT 0,
    error_message TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_collector ON collector_runs(collector_name);

CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id TEXT NOT NULL REFERENCES opportunities(id),
    status TEXT NOT NULL DEFAULT 'discovered',
    applied_date TEXT,
    deadline TEXT,
    organization TEXT,
    application_url TEXT,
    contact_details TEXT,
    notes TEXT DEFAULT '',
    interview_dates TEXT DEFAULT '[]',
    assessment_stage TEXT,
    outcome TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE(opportunity_id)
);

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    summary TEXT NOT NULL,
    fingerprint_digest TEXT
);

CREATE TABLE IF NOT EXISTS report_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_at TEXT NOT NULL,
    markdown_path TEXT,
    html_path TEXT,
    new_count INTEGER DEFAULT 0,
    high_priority_count INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS user_preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _dt(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")

    # -- schema ------------------------------------------------------------
    def initialize(self) -> None:
        with self.conn:
            self.conn.executescript(SCHEMA_SQL)
            row = self.conn.execute(
                "SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1"
            ).fetchone()
            current = row["version"] if row else 0
            if current < SCHEMA_VERSION:
                self.conn.execute(
                    "INSERT OR REPLACE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (SCHEMA_VERSION, _dt(utcnow())),
                )
        logger.info("Database ready at %s (schema v%s)", self.path, SCHEMA_VERSION)

    def close(self) -> None:
        self.conn.close()

    # -- opportunity persistence ------------------------------------------
    def item_to_row(self, item: OpportunityItem) -> dict[str, Any]:
        return {
            "id": item.id,
            "fingerprint": item.fingerprint,
            "source_id": item.source_id,
            "source_name": item.source_name,
            "source_url": item.source_url,
            "canonical_url": item.canonical_url,
            "title": item.title,
            "description": item.description,
            "category": item.category,
            "subcategory": item.subcategory,
            "organization": item.organization,
            "location": item.location,
            "country": item.country,
            "remote_type": item.remote_type.value,
            "eligible_countries": json.dumps(item.eligible_countries),
            "kenya_eligible": item.kenya_eligible,
            "africa_eligible": item.africa_eligible,
            "experience_level": item.experience_level,
            "required_skills": json.dumps(item.required_skills),
            "reward_amount": item.reward_amount,
            "reward_currency": item.reward_currency,
            "compensation_type": item.compensation_type.value,
            "funding_benefits": json.dumps(item.funding_benefits),
            "event_date": _dt(item.event_date),
            "application_deadline": _dt(item.application_deadline),
            "deadline_timezone": item.deadline_timezone,
            "posted_at": _dt(item.posted_at),
            "first_seen_at": _dt(item.first_seen_at),
            "last_seen_at": _dt(item.last_seen_at),
            "last_verified_at": _dt(item.last_verified_at),
            "verification_status": item.verification_status.value,
            "priority_score": item.priority_score,
            "priority_reasons": json.dumps(item.priority_reasons),
            "status": item.status,
            "metadata": json.dumps(item.metadata, default=str),
        }

    TRACKED_FIELDS = (
        "title", "description", "reward_amount", "reward_currency", "funding_benefits",
        "application_deadline", "status", "verification_status", "kenya_eligible",
        "compensation_type", "event_date",
    )

    def save_opportunity(self, item: OpportunityItem) -> tuple[str, Optional[dict[str, Any]]]:
        """Insert or merge an opportunity.

        Returns (outcome, update_record) where outcome is one of:
        'new', 'updated', 'unchanged'. update_record describes the primary
        change when outcome == 'updated'.
        """
        row = self.item_to_row(item)
        existing = self.conn.execute(
            "SELECT * FROM opportunities WHERE fingerprint = ?", (item.fingerprint,)
        ).fetchone()

        with self.conn:
            if existing is None:
                # Cross-source duplicate: same canonical URL but a different fingerprint.
                other = self.conn.execute(
                    "SELECT id, fingerprint, source_name FROM opportunities WHERE canonical_url = ?",
                    (item.canonical_url,),
                ).fetchone()
                if other and other["fingerprint"] != item.fingerprint:
                    logger.info(
                        "Cross-source duplicate for %s: new source %s merged into existing entry",
                        item.canonical_url, item.source_name,
                    )
                self.conn.execute(
                    f"INSERT INTO opportunities ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
                    list(row.values()),
                )
                return "new", None

            changes: dict[str, tuple[Any, Any]] = {}
            for field_name in self.TRACKED_FIELDS:
                new_value = row.get(field_name)
                old_value = existing[field_name]
                if self._values_differ(field_name, old_value, new_value):
                    changes[field_name] = (old_value, new_value)

            # Timestamps: first_seen/last_reported preserved from existing row.
            row["first_seen_at"] = existing["first_seen_at"]
            row["last_reported_at"] = existing["last_reported_at"]
            row["last_seen_at"] = _dt(utcnow())
            row["id"] = existing["id"]
            update_cols = {k: v for k, v in row.items() if k != "first_seen_at"}
            self.conn.execute(
                f"UPDATE opportunities SET {', '.join(f'{k} = ?' for k in update_cols)} "
                "WHERE fingerprint = ?",
                list(update_cols.values()) + [item.fingerprint],
            )
            primary_change = None
            for field_name, (old, new) in changes.items():
                self.conn.execute(
                    "INSERT INTO opportunity_updates (opportunity_id, field_name, old_value, new_value, detected_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (existing["id"], field_name, str(old), str(new), _dt(utcnow())),
                )
                if primary_change is None and field_name not in ("description",):
                    primary_change = {
                        "field": field_name,
                        "old": old,
                        "new": new,
                        "opportunity_id": existing["id"],
                        "title": item.title,
                    }
            return ("updated" if changes else "unchanged"), primary_change

    @staticmethod
    def _values_differ(field_name: str, old: Any, new: Any) -> bool:
        if field_name in ("funding_benefits", "application_deadline", "event_date"):
            return (old or None) != (new or None)
        return (old or None) != (new if new is not None else None)

    def row_to_item(self, row: sqlite3.Row) -> OpportunityItem:
        return OpportunityItem(
            id=row["id"],
            fingerprint=row["fingerprint"],
            source_id=row["source_id"],
            source_name=row["source_name"],
            source_url=row["source_url"],
            canonical_url=row["canonical_url"] or row["source_url"],
            title=row["title"],
            description=row["description"] or "",
            category=row["category"],
            subcategory=row["subcategory"],
            organization=row["organization"],
            location=row["location"],
            country=row["country"],
            remote_type=row["remote_type"],
            eligible_countries=json.loads(row["eligible_countries"] or "[]"),
            kenya_eligible=row["kenya_eligible"],
            africa_eligible=row["africa_eligible"],
            experience_level=row["experience_level"],
            required_skills=json.loads(row["required_skills"] or "[]"),
            reward_amount=row["reward_amount"],
            reward_currency=row["reward_currency"],
            compensation_type=row["compensation_type"],
            funding_benefits=json.loads(row["funding_benefits"] or "[]"),
            event_date=_parse_dt(row["event_date"]),
            application_deadline=_parse_dt(row["application_deadline"]),
            deadline_timezone=row["deadline_timezone"],
            posted_at=_parse_dt(row["posted_at"]),
            first_seen_at=_parse_dt(row["first_seen_at"]) or utcnow(),
            last_seen_at=_parse_dt(row["last_seen_at"]) or utcnow(),
            last_verified_at=_parse_dt(row["last_verified_at"]),
            verification_status=row["verification_status"],
            priority_score=row["priority_score"],
            priority_reasons=json.loads(row["priority_reasons"] or "[]"),
            status=row["status"],
            metadata=json.loads(row["metadata"] or "{}"),
        )

    def get_opportunities(
        self,
        status: Optional[str] = None,
        category: Optional[str] = None,
        min_score: Optional[int] = None,
        limit: int = 500,
    ) -> list[OpportunityItem]:
        query = "SELECT * FROM opportunities WHERE 1=1"
        params: list[Any] = []
        if status:
            query += " AND status = ?"
            params.append(status)
        if category:
            query += " AND category = ?"
            params.append(category)
        if min_score is not None:
            query += " AND priority_score >= ?"
            params.append(min_score)
        query += " ORDER BY priority_score DESC, last_seen_at DESC LIMIT ?"
        params.append(limit)
        return [self.row_to_item(r) for r in self.conn.execute(query, params).fetchall()]

    def get_by_fingerprint(self, fingerprint: str) -> Optional[OpportunityItem]:
        row = self.conn.execute(
            "SELECT * FROM opportunities WHERE fingerprint = ?", (fingerprint,)
        ).fetchone()
        return self.row_to_item(row) if row else None

    def get_updates_since(self, since: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM opportunity_updates WHERE detected_at >= ? ORDER BY detected_at",
            (since,),
        ).fetchall()

    def set_last_reported(self, fingerprints: list[str]) -> None:
        if not fingerprints:
            return
        now = _dt(utcnow())
        with self.conn:
            self.conn.executemany(
                "UPDATE opportunities SET last_reported_at = ? WHERE fingerprint = ?",
                [(now, fp) for fp in fingerprints],
            )

    def mark_expired(self, fingerprints: list[str]) -> int:
        if not fingerprints:
            return 0
        now = _dt(utcnow())
        with self.conn:
            cursor = self.conn.executemany(
                "UPDATE opportunities SET status = 'expired' WHERE fingerprint = ? AND status != 'expired'",
                [(fp,) for fp in fingerprints],
            )
        return len(fingerprints)

    # -- collector bookkeeping ----------------------------------------------
    def register_collector(self, name: str, category: str, frequency: str, description: str, enabled: bool) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO collectors (name, category, frequency, description, enabled) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET category = excluded.category, frequency = excluded.frequency, "
                "description = excluded.description, enabled = excluded.enabled",
                (name, category, frequency, description, int(enabled)),
            )

    def record_run_start(self, collector_name: str) -> int:
        with self.conn:
            cursor = self.conn.execute(
                "INSERT INTO collector_runs (collector_name, started_at) VALUES (?, ?)",
                (collector_name, _dt(utcnow())),
            )
            self.conn.execute(
                "UPDATE collectors SET last_attempt_at = ? WHERE name = ?",
                (_dt(utcnow()), collector_name),
            )
        return cursor.lastrowid

    def record_run_end(
        self, run_id: int, success: bool, items_found: int, new_items: int,
        updated_items: int, error_message: Optional[str] = None,
    ) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE collector_runs SET finished_at = ?, success = ?, items_found = ?, "
                "new_items = ?, updated_items = ?, error_message = ? WHERE id = ?",
                (_dt(utcnow()), int(success), items_found, new_items, updated_items, error_message, run_id),
            )
            if success:
                self.conn.execute(
                    "UPDATE collectors SET last_success_at = ? WHERE name = ?",
                    (_dt(utcnow()), self.conn.execute(
                        "SELECT collector_name FROM collector_runs WHERE id = ?", (run_id,)
                    ).fetchone()["collector_name"]),
                )

    def collector_state(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT c.*, r.started_at AS last_run_started, r.success AS last_success, "
            "r.items_found AS last_items, r.error_message AS last_error "
            "FROM collectors c LEFT JOIN collector_runs r "
            "ON r.id = (SELECT MAX(id) FROM collector_runs WHERE collector_name = c.name) "
            "ORDER BY c.name"
        ).fetchall()

    def get_last_run_time(self, collector_name: str, successful_only: bool = True) -> Optional[datetime]:
        row = self.conn.execute(
            "SELECT finished_at FROM collector_runs WHERE collector_name = ? AND finished_at IS NOT NULL "
            + ("AND success = 1 " if successful_only else "")
            + "ORDER BY id DESC LIMIT 1",
            (collector_name,),
        ).fetchone()
        return _parse_dt(row["finished_at"]) if row else None

    # -- applications --------------------------------------------------------
    def upsert_application(self, opportunity_id: str, fields: dict[str, Any]) -> None:
        now = _dt(utcnow())
        with self.conn:
            self.conn.execute(
                "INSERT INTO applications (opportunity_id, status, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(opportunity_id) DO NOTHING",
                (opportunity_id, "discovered", now),
            )
            allowed = {
                "status", "applied_date", "deadline", "organization", "application_url",
                "contact_details", "notes", "interview_dates", "assessment_stage", "outcome",
            }
            updates = {k: v for k, v in fields.items() if k in allowed}
            if not updates:
                return
            if "interview_dates" in updates and not isinstance(updates["interview_dates"], str):
                updates["interview_dates"] = json.dumps(updates["interview_dates"])
            assignments = ", ".join(f"{k} = ?" for k in updates)
            self.conn.execute(
                f"UPDATE applications SET {assignments}, updated_at = ? WHERE opportunity_id = ?",
                list(updates.values()) + [now, opportunity_id],
            )

    def get_applications(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT a.*, o.title, o.category, o.source_name FROM applications a "
            "JOIN opportunities o ON o.id = a.opportunity_id ORDER BY a.updated_at DESC"
        ).fetchall()

    # -- reports / notifications ---------------------------------------------
    def save_report(self, markdown_path: Optional[str], html_path: Optional[str],
                    new_count: int, high_priority_count: int) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO report_history (generated_at, markdown_path, html_path, new_count, high_priority_count) "
                "VALUES (?, ?, ?, ?, ?)",
                (_dt(utcnow()), markdown_path, html_path, new_count, high_priority_count),
            )

    def save_notification(self, channel: str, summary: str, fingerprint_digest: Optional[str] = None) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO notifications (channel, sent_at, summary, fingerprint_digest) VALUES (?, ?, ?, ?)",
                (channel, _dt(utcnow()), summary, fingerprint_digest),
            )

    def last_notification_digest(self, channel: str) -> Optional[str]:
        row = self.conn.execute(
            "SELECT fingerprint_digest FROM notifications WHERE channel = ? AND fingerprint_digest IS NOT NULL "
            "ORDER BY id DESC LIMIT 1", (channel,),
        ).fetchone()
        return row["fingerprint_digest"] if row else None

    # -- stats / backup --------------------------------------------------------
    def stats(self) -> dict[str, Any]:
        def scalar(query: str, *params: Any) -> Any:
            return self.conn.execute(query, params).fetchone()[0]

        return {
            "total": scalar("SELECT COUNT(*) FROM opportunities"),
            "by_status": {r["status"]: r["n"] for r in self.conn.execute(
                "SELECT status, COUNT(*) n FROM opportunities GROUP BY status")},
            "by_category": {r["category"]: r["n"] for r in self.conn.execute(
                "SELECT category, COUNT(*) n FROM opportunities GROUP BY category ORDER BY n DESC")},
            "kenya_eligible": scalar("SELECT COUNT(*) FROM opportunities WHERE kenya_eligible = 1"),
            "high_priority": scalar("SELECT COUNT(*) FROM opportunities WHERE priority_score >= 75"),
            "expired": scalar("SELECT COUNT(*) FROM opportunities WHERE status = 'expired'"),
            "applications": scalar("SELECT COUNT(*) FROM applications"),
            "runs": scalar("SELECT COUNT(*) FROM collector_runs"),
            "reports": scalar("SELECT COUNT(*) FROM report_history"),
        }

    def backup(self, backup_dir: Path) -> Path:
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        target = backup_dir / f"scoutbot_{stamp}.db"
        with self.conn:
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        shutil.copy2(self.path, target)
        logger.info("Database backed up to %s", target)
        return target

    def restore(self, backup_path: Path) -> None:
        self.conn.close()
        shutil.copy2(backup_path, self.path)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
