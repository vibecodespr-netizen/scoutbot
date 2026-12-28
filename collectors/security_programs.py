"""Security bug bounty program discovery: HackerOne and Bugcrowd public directories.

ScoutBot only discovers and reports publicly listed programs. It never runs
scans, probes targets, or automates security testing.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from core.base_collector import BaseCollector
from core.models import OpportunityItem

PRIORITY_AREAS = [
    "web application", "api", "authentication", "authorization", "access control",
    "web vulnerabilities", "mobile application", "xss", "idor", "ssrf",
]


class SecurityProgramsCollector(BaseCollector):
    name = "security_programs"
    category = "Cybersecurity"
    frequency = "daily"
    description = "New and updated public bug bounty programs on HackerOne and Bugcrowd"
    priority = 4

    async def collect(self) -> list[OpportunityItem]:
        items: list[OpportunityItem] = []
        async with self.make_client() as client:
            for fetch in (self._fetch_hackerone, self._fetch_bugcrowd):
                try:
                    items.extend(await fetch(client))
                except Exception as exc:
                    self.log.warning("Sub-source failed: %s: %s", fetch.__name__, exc)
        return items

    # -- HackerOne public directory (HackerOne exposes a public JSON endpoint) --
    async def _fetch_hackerone(self, client: Any) -> list[OpportunityItem]:
        items: list[OpportunityItem] = []
        try:
            # Public API used by the program directory pages.
            response = await self.request_with_retry(
                client, "GET", "https://hackerone.com/directory/programs",
                headers={"Accept": "application/json"},
            )
            payload = self._h1_payload(response.text)
        except RuntimeError:
            payload = []
        for entry in payload[:60]:
            item = self._h1_item(entry)
            if item:
                items.append(item)

        if not items:
            # Fallback to the HTML directory.
            response = await self.request_with_retry(client, "GET", "https://hackerone.com/directory/programs")
            soup = self.parse_soup(response.text)
            for card in soup.select("a[href^='/'], .program")[:60]:
                href = card.get("href", "") if hasattr(card, "get") else ""
                name = card.get_text(strip=True)
                if not href.startswith("/") or len(name) < 4 or "hackerone" in name.lower():
                    continue
                items.append(OpportunityItem(
                    source_id=f"h1-{href}",
                    source_name="hackerone.com",
                    source_url=f"https://hackerone.com{href}",
                    title=f"{name} bug bounty program",
                    description="Public program listed on the HackerOne directory.",
                    category=self.category,
                    subcategory="Bug bounty program",
                    organization=name,
                    metadata={"platform": "hackerone", "scope": "public directory listing"},
                ))
        self.log.info("HackerOne: %d public programs", len(items))
        return items

    def _h1_payload(self, text: str) -> list[dict[str, Any]]:
        # HackerOne embeds directory data as JSON in a data attribute or script.
        match = re.search(r'data-results="([^"]+)"', text)
        if match:
            try:
                import html as html_module
                data = json.loads(html_module.unescape(match.group(1)))
                results = data.get("results") if isinstance(data, dict) else data
                if isinstance(results, list):
                    return results
            except (json.JSONDecodeError, AttributeError):
                pass
        match = re.search(r'JSON\.parse\("((?:[^"\\]|\\.)*)"\)', text)
        if match:
            try:
                data = json.loads(f'"{match.group(1)}"')
                parsed = json.loads(data)
                results = parsed.get("results") if isinstance(parsed, dict) else parsed
                if isinstance(results, list):
                    return results
            except (json.JSONDecodeError, AttributeError):
                pass
        return []

    def _h1_item(self, entry: dict[str, Any]) -> Optional[OpportunityItem]:
        attributes = entry.get("attributes", entry)
        name = attributes.get("name") or attributes.get("handle") or ""
        if not name:
            return None
        bounties = attributes.get("bounty_range") or attributes.get("bounty_range_max") or ""
        reward_min = attributes.get("bounty_range_min")
        reward_max = attributes.get("bounty_range_max")
        amount = self.safe_float(str(reward_max or reward_min or ""))
        text = json.dumps(entry).lower() if not isinstance(entry, dict) else str(attributes).lower()
        areas = [a.title() for a in PRIORITY_AREAS if a in text]
        return OpportunityItem(
            source_id=f"h1-{attributes.get('id', name)}",
            source_name="hackerone.com",
            source_url=f"https://hackerone.com/{name}",
            title=f"{name} bug bounty program",
            description=str(attributes.get("submission_state") or "Public program on HackerOne"),
            category=self.category,
            subcategory="Bug bounty program",
            organization=name,
            reward_amount=amount,
            reward_currency="USD" if amount else None,
            funding_benefits=[f"Bounty range: {bounties}"] if bounties else [],
            metadata={
                "platform": "hackerone",
                "public": True,
                "focus_areas": areas,
                "bounty_range": str(bounties) if bounties else None,
            },
        )

    # -- Bugcrowd public engagements ----------------------------------------------
    async def _fetch_bugcrowd(self, client: Any) -> list[OpportunityItem]:
        items: list[OpportunityItem] = []
        try:
            response = await self.request_with_retry(
                client, "GET", "https://bugcrowd.com/engagements", headers={"Accept": "text/html"}
            )
            soup = self.parse_soup(response.text)
        except RuntimeError as exc:
            self.log.warning("Bugcrowd directory unavailable: %s", exc)
            return items
        for card in soup.select("a[href^='/engagements/'], .bc-program")[:60]:
            href = card.get("href", "") if hasattr(card, "get") else ""
            name = card.get_text(strip=True)
            if not href or len(name) < 4 or "engagements" in name.lower() and "/" not in href:
                continue
            if not href.startswith("http"):
                href = f"https://bugcrowd.com{href}"
            items.append(OpportunityItem(
                source_id=f"bugcrowd-{href}",
                source_name="bugcrowd.com",
                source_url=href,
                title=f"{name} bug bounty engagement",
                description="Public engagement listed on the Bugcrowd directory.",
                category=self.category,
                subcategory="Bug bounty program",
                organization=name,
                metadata={"platform": "bugcrowd", "public": True},
            ))
        self.log.info("Bugcrowd: %d engagements", len(items))
        return items
