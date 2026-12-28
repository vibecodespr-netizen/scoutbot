"""Remote QA and backend jobs from Remotive, Arbeitnow, and We Work Remotely."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional

from core.base_collector import BaseCollector
from core.models import OpportunityItem, RemoteType

TITLE_KEYWORDS = [
    "qa automation", "sdet", "playwright", "test automation", "software qa",
    "qa engineer", "quality assurance", "python backend", "fastapi",
    "backend developer", "backend engineer", "software engineer intern",
    "graduate software engineer", "junior software engineer",
    "technical support engineer", "software development engineer in test",
]

# Title fragments that indicate a role OUT of scope (avoid noise).
EXCLUDE_TITLE = re.compile(r"senior|principal|staff|architect|director|manager|lead engineer", re.IGNORECASE)

KENYA_HINT = re.compile(r"\bkenya\b|\bnairobi\b|\beast africa\b", re.IGNORECASE)


class RemoteJobsCollector(BaseCollector):
    name = "remote_jobs"
    category = "Remote Job"
    frequency = "every_run"
    description = "Remote QA automation and Python backend roles accepting global applicants"
    priority = 1

    async def collect(self) -> list[OpportunityItem]:
        items: list[OpportunityItem] = []
        async with self.make_client() as client:
            for fetch in (self._fetch_remotive, self._fetch_arbeitnow, self._fetch_weworkremotely):
                try:
                    items.extend(await fetch(client))
                except Exception as exc:
                    self.log.warning("Sub-source failed: %s: %s", fetch.__name__, exc)
        return items

    @staticmethod
    def _matches(title: str) -> bool:
        lowered = title.lower()
        return any(k in lowered for k in TITLE_KEYWORDS) and not EXCLUDE_TITLE.search(title)

    # -- Remotive (public REST API) ---------------------------------------------
    async def _fetch_remotive(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(
            client, "GET", "https://remotive.com/api/remote-jobs", params={"limit": 100}
        )
        payload = response.json()
        items: list[OpportunityItem] = []
        for job in payload.get("jobs", []):
            title = job.get("title", "")
            if not self._matches(title):
                continue
            text = f"{title} {job.get('description', '')}"
            skills = [s for s in ("python", "playwright", "typescript", "fastapi", "pytest", "automation")
                      if s in text.lower()]
            items.append(OpportunityItem(
                source_id=f"remotive-{job.get('id', '')}",
                source_name="remotive.com",
                source_url=job.get("url", "https://remotive.com/"),
                title=title[:300],
                description=re.sub(r"<[^>]+>", " ", job.get("description", ""))[:800],
                category=self.category,
                subcategory="Remote job",
                organization=job.get("company_name"),
                location=job.get("candidate_required_location"),
                remote_type=RemoteType.REMOTE,
                required_skills=skills,
                compensation_type="salary",
                experience_level=self._level(title),
                posted_at=self._parse_ts(job.get("publication_date")),
                kenya_eligible=True if KENYA_HINT.search(job.get("candidate_required_location", "")) else None,
                metadata={"sub_source": "remotive"},
            ))
        self.log.info("Remotive: %d matching jobs", len(items))
        return items

    # -- Arbeitnow (public REST API) ----------------------------------------------
    async def _fetch_arbeitnow(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(client, "GET", "https://www.arbeitnow.com/api/job-board-api")
        payload = response.json()
        items: list[OpportunityItem] = []
        for job in payload.get("data", []):
            title = job.get("title", "")
            if not self._matches(title):
                continue
            remote = bool(job.get("remote"))
            skills = [s for s in ("python", "playwright", "typescript", "fastapi", "automation")
                      if s in f"{title} {job.get('description', '')}".lower()]
            items.append(OpportunityItem(
                source_id=f"arbeitnow-{job.get('slug', job.get('id', ''))}",
                source_name="arbeitnow.com",
                source_url=job.get("url", "https://www.arbeitnow.com/"),
                title=title[:300],
                description=re.sub(r"<[^>]+>", " ", job.get("description", ""))[:800],
                category=self.category,
                subcategory="Remote job" if remote else "Job",
                organization=job.get("company_name"),
                location=job.get("location"),
                remote_type=RemoteType.REMOTE if remote else RemoteType.ONSITE,
                required_skills=skills,
                experience_level=self._level(title),
                posted_at=self._parse_ts(job.get("created_at")),
                metadata={"sub_source": "arbeitnow"},
            ))
        self.log.info("Arbeitnow: %d matching jobs", len(items))
        return items

    # -- We Work Remotely (public RSS) ----------------------------------------------
    async def _fetch_weworkremotely(self, client: Any) -> list[OpportunityItem]:
        import feedparser
        response = await self.request_with_retry(
            client, "GET", "https://weworkremotely.com/categories/remote-programming-jobs.rss"
        )
        feed = feedparser.parse(response.text)
        items: list[OpportunityItem] = []
        for entry in feed.entries[:60]:
            title = entry.get("title", "")
            if not self._matches(title):
                continue
            company = entry.get("author", "").replace("Company:", "").strip() or None
            items.append(OpportunityItem(
                source_id=f"wwr-{entry.get('id', entry.get('link', title))}",
                source_name="weworkremotely.com",
                source_url=entry.get("link", "https://weworkremotely.com/"),
                title=title[:300],
                description=re.sub(r"<[^>]+>", " ", entry.get("summary", ""))[:800],
                category=self.category,
                subcategory="Remote job",
                organization=company,
                remote_type=RemoteType.REMOTE,
                experience_level=self._level(title),
                posted_at=self._parse_ts(entry.get("published")),
                metadata={"sub_source": "weworkremotely"},
            ))
        self.log.info("WeWorkRemotely: %d matching jobs", len(items))
        return items

    @staticmethod
    def _level(title: str) -> str:
        lowered = title.lower()
        if "intern" in lowered:
            return "internship"
        if "graduate" in lowered or "junior" in lowered:
            return "entry"
        if "senior" in lowered:
            return "senior"
        return "mid"

    @staticmethod
    def _parse_ts(value: Any) -> Optional[datetime]:
        if not value:
            return None
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, tz=timezone.utc)
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            from email.utils import parsedate_to_datetime
            try:
                return parsedate_to_datetime(str(value))
            except Exception:
                return None
