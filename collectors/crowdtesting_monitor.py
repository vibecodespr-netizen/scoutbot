"""Crowdtesting platform monitor: Testlio, Test IO, Applause.

These platforms gate active cycles behind login. ScoutBot reports only
publicly advertised tester recruitment and onboarding pages, and includes a
manual dashboard-check pointer in the digest instead of fabricating cycles.
"""

from __future__ import annotations

from typing import Any

from core.base_collector import BaseCollector
from core.models import OpportunityItem

DASHBOARD_LINKS = [
    {"platform": "Testlio", "url": "https://app.testlio.com/"},
    {"platform": "Test IO", "url": "https://tester.test-io.net/"},
    {"platform": "Applause", "url": "https://dashboard.applause.com/"},
]

PUBLIC_SOURCES = [
    {"platform": "Testlio", "url": "https://www.testlio.com/testers/", "note": "Tester recruitment and onboarding page"},
    {"platform": "Test IO", "url": "https://test.io/become-a-tester/", "note": "Become-a-tester application page"},
    {"platform": "Applause", "url": "https://www.applause.com/testing-jobs/", "note": "Publicly advertised testing jobs"},
]


class CrowdtestingMonitorCollector(BaseCollector):
    name = "crowdtesting_monitor"
    category = "Crowdtesting"
    frequency = "every_run"
    description = "Public tester recruitment on crowdtesting platforms plus manual dashboard pointers"
    priority = 6

    async def collect(self) -> list[OpportunityItem]:
        items: list[OpportunityItem] = []
        async with self.make_client() as client:
            for source in PUBLIC_SOURCES:
                try:
                    response = await self.request_with_retry(client, "GET", source["url"])
                except RuntimeError as exc:
                    self.log.warning("%s page unavailable: %s", source["platform"], exc)
                    continue
                soup = self.parse_soup(response.text)
                text_blocks = " ".join(
                    p.get_text(" ", strip=True) for p in soup.find_all(["p", "li", "h2", "h3"])[:60]
                )[:800]
                items.append(OpportunityItem(
                    source_id=f"crowd-{source['platform'].lower().replace(' ', '')}",
                    source_name=source["url"].split("/")[2],
                    source_url=source["url"],
                    title=f"{source['platform']} tester recruitment",
                    description=f"{source['note']}. {text_blocks}",
                    category=self.category,
                    subcategory="Tester recruitment",
                    organization=source["platform"],
                    remote_type="remote",
                    kenya_eligible=None,
                    metadata={
                        "requires_manual_check": True,
                        "dashboards": DASHBOARD_LINKS,
                        "sub_source": source["url"],
                    },
                ))
        return items
