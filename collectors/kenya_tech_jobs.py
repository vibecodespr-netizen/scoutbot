"""Kenyan fintech and technology engineering jobs.

Sources:
- MyJobMag Kenya public job feed (https://www.myjobmag.co.ke/jobs-by-field/Software-IT-Telecoms).
- BrighterMonday Kenya public listings.
- Fuzu public listings (search pages).
LinkedIn public listings are not scraped (login walls); documented as a limitation.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from core.base_collector import BaseCollector
from core.models import OpportunityItem

TITLE_KEYWORDS = [
    "software engineer", "qa", "quality assurance", "test automation", "sdet",
    "python developer", "backend", "cybersecurity", "network engineer",
    "data engineer", "data analyst", "graduate", "internship", "developer",
    "full stack", "frontend developer", "devops",
]


class KenyaTechJobsCollector(BaseCollector):
    name = "kenya_tech_jobs"
    category = "Kenya Job"
    frequency = "every_run"
    description = "Software, QA, and fintech engineering roles in Kenya"
    priority = 1

    async def collect(self) -> list[OpportunityItem]:
        items: list[OpportunityItem] = []
        async with self.make_client() as client:
            for fetch in (self._fetch_myjobmag, self._fetch_brightermonday, self._fetch_fuzu):
                try:
                    items.extend(await fetch(client))
                except Exception as exc:
                    self.log.warning("Sub-source failed: %s: %s", fetch.__name__, exc)
        return items

    @staticmethod
    def _relevant(title: str) -> bool:
        lowered = title.lower()
        return any(k in lowered for k in TITLE_KEYWORDS)

    # -- MyJobMag Kenya ---------------------------------------------------------
    async def _fetch_myjobmag(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(
            client, "GET", "https://www.myjobmag.co.ke/jobs-by-field/Software-IT-Telecoms"
        )
        soup = self.parse_soup(response.text)
        items: list[OpportunityItem] = []
        for card in soup.select("li.job-card, article.job, .job-list-item")[:40]:
            anchor = card.select_one("a[href]")
            title_el = card.select_one("h2, h3, .job-title") or anchor
            if not anchor or not title_el:
                continue
            title = title_el.get_text(strip=True)
            if not self._relevant(title):
                continue
            href = anchor.get("href", "")
            if href.startswith("/"):
                href = f"https://www.myjobmag.co.ke{href}"
            meta = card.get_text(" ", strip=True)[:300]
            deadline_match = re.search(r"(\d{1,2}\s+\w+\s+\d{4})", meta)
            items.append(OpportunityItem(
                source_id=f"myjobmag-{href}",
                source_name="myjobmag.co.ke",
                source_url=href,
                title=title[:300],
                description=meta,
                category=self.category,
                subcategory="Kenya job",
                location="Kenya",
                country="Kenya",
                kenya_eligible=True,
                africa_eligible=False,
                metadata={"sub_source": "myjobmag", "deadline_text": deadline_match.group(1) if deadline_match else None},
            ))
        self.log.info("MyJobMag: %d relevant jobs", len(items))
        return items

    # -- BrighterMonday Kenya -------------------------------------------------------
    async def _fetch_brightermonday(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(
            client, "GET", "https://www.brightermonday.co.ke/jobs/software-and-q.a"
        )
        soup = self.parse_soup(response.text)
        items: list[OpportunityItem] = []
        for card in soup.select("div[class*='job'], article, li[data-job]")[:40]:
            anchor = card.select_one("a[href]")
            title_el = card.select_one("h2, h3, p[class*='title']")
            if not anchor or not title_el:
                continue
            title = title_el.get_text(strip=True)
            if not self._relevant(title):
                continue
            href = anchor.get("href", "")
            if href.startswith("/"):
                href = f"https://www.brightermonday.co.ke{href}"
            items.append(OpportunityItem(
                source_id=f"bm-{href}",
                source_name="brightermonday.co.ke",
                source_url=href,
                title=title[:300],
                description=card.get_text(" ", strip=True)[:400],
                category=self.category,
                subcategory="Kenya job",
                location="Kenya",
                country="Kenya",
                kenya_eligible=True,
                africa_eligible=False,
                metadata={"sub_source": "brightermonday"},
            ))
        self.log.info("BrighterMonday: %d relevant jobs", len(items))
        return items

    # -- Fuzu ------------------------------------------------------------------------
    async def _fetch_fuzu(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(
            client, "GET", "https://www.fuzu.com/kenya/jobs?search=software+engineer"
        )
        soup = self.parse_soup(response.text)
        items: list[OpportunityItem] = []
        for card in soup.select("a[href*='/job'], div[class*='job-card'], article")[:40]:
            anchor = card if card.name == "a" else card.select_one("a[href]")
            if not anchor:
                continue
            title = anchor.get_text(strip=True)
            if not self._relevant(title) or len(title) < 8:
                continue
            href = anchor.get("href", "")
            if href.startswith("/"):
                href = f"https://www.fuzu.com{href}"
            items.append(OpportunityItem(
                source_id=f"fuzu-{href}",
                source_name="fuzu.com",
                source_url=href,
                title=title[:300],
                description=title,
                category=self.category,
                subcategory="Kenya job",
                location="Kenya",
                country="Kenya",
                kenya_eligible=True,
                africa_eligible=False,
                metadata={"sub_source": "fuzu"},
            ))
        self.log.info("Fuzu: %d relevant jobs", len(items))
        return items
