"""Funded technology events, hackathons, and startup competitions.

Sources (API-first):
- Devpost public hackathon feed (https://devpost.com/hackathons) - HTML/JSON.
- MLH hackathon league (https://mlh.io) - HTML.
- Luma Nairobi calendar (https://lu.ma/nairobi) - embedded JSON.
- VC4A events (https://vc4a.com/) - HTML.
- AfriLabs (https://www.afrilabs.com/) - HTML.

Only events whose source explicitly advertises prizes, travel support, fee
waivers, or similar perks are marked as funded; ordinary attendance is kept
but not claimed as funded.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Optional

from core.base_collector import BaseCollector
from core.models import OpportunityItem, CompensationType

FUNDING_KEYWORDS = [
    "travel grant", "travel sponsorship", "flights", "flight sponsorship", "accommodation",
    "stipend", "scholarship", "fee waiver", "fully funded", "funded attendance", "visa support",
    "cash prize", "prize pool", "equity-free", "airtime", "per diem",
]


class FundedTechEventsCollector(BaseCollector):
    name = "funded_tech_events"
    category = "Events"
    frequency = "every_run"
    description = "Funded tech events, hackathons, and startup competitions relevant to Kenya/Africa"
    priority = 3

    async def collect(self) -> list[OpportunityItem]:
        items: list[OpportunityItem] = []
        async with self.make_client() as client:
            for fetch in (self._fetch_devpost, self._fetch_luma_nairobi, self._fetch_mlh, self._fetch_vc4a):
                try:
                    items.extend(await fetch(client))
                except Exception as exc:
                    self.log.warning("Sub-source failed: %s: %s", fetch.__name__, exc)
        return items

    # -- Devpost -------------------------------------------------------------
    async def _fetch_devpost(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(client, "GET", "https://devpost.com/hackathons")
        soup = self.parse_soup(response.text)
        items: list[OpportunityItem] = []
        for link in soup.select("a[href*='/hackathons/']")[:40]:
            href = link.get("href", "")
            title = link.get_text(strip=True)
            if not href or not title or len(title) < 6 or "/hackathons$" in href:
                continue
            full_url = href if href.startswith("http") else f"https://devpost.com{href}"
            context = link.find_parent(["div", "article"]) or link
            text = context.get_text(" ", strip=True).lower()
            perks = [k for k in FUNDING_KEYWORDS if k in text]
            prizes = bool(re.search(r"\$\s?[\d,]{3,}", text))
            if prizes:
                perks.append("cash prize")
            items.append(OpportunityItem(
                source_id=full_url,
                source_name="devpost.com",
                source_url=full_url,
                title=title[:300],
                description=f"Hackathon listed on Devpost. {context.get_text(' ', strip=True)[:400]}",
                category=self.category,
                subcategory="Hackathon",
                organization="Devpost listing",
                required_skills=["python", "typescript", "javascript"],
                funding_benefits=sorted(set(perks)),
                compensation_type=CompensationType.PRIZE if prizes else CompensationType.UNKNOWN,
                metadata={"sub_source": "devpost"},
            ))
        self.log.info("Devpost: %d events", len(items))
        return items

    # -- Luma Nairobi ----------------------------------------------------------
    async def _fetch_luma_nairobi(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(client, "GET", "https://lu.ma/nairobi")
        # Luma embeds calendar JSON in a script tag.
        match = re.search(r'<script id="data-schema[^"]*"[^>]*>(.*?)</script>', response.text, re.DOTALL)
        events: list[dict[str, Any]] = []
        if match:
            try:
                payload = json.loads(match.group(1))
                events = payload.get("body", {}).get("events", []) if isinstance(payload, dict) else []
            except json.JSONDecodeError:
                events = []
        items: list[OpportunityItem] = []
        if events:
            for ev in events[:30]:
                info = ev.get("event", ev)
                name = info.get("name") or ""
                if not name:
                    continue
                start = info.get("start_at")
                event_dt = datetime.fromisoformat(start.replace("Z", "+00:00")) if start else None
                items.append(OpportunityItem(
                    source_id=f"luma-{info.get('id') or info.get('url', name)[:60]}",
                    source_name="lu.ma",
                    source_url=info.get("url") or "https://lu.ma/nairobi",
                    title=name[:300],
                    description=(info.get("description") or "")[:500],
                    category=self.category,
                    subcategory="Tech event",
                    organization=info.get("host", {}).get("name") if isinstance(info.get("host"), dict) else None,
                    location="Nairobi, Kenya",
                    country="Kenya",
                    kenya_eligible=True,
                    event_date=event_dt,
                    metadata={"sub_source": "luma", "nairobi_event": True},
                ))
        else:
            # Fallback: parse the public listing HTML for event titles.
            soup = self.parse_soup(response.text)
            for anchor in soup.select("a[href^='/']")[:40]:
                title = anchor.get_text(strip=True)
                if len(title) < 12 or not re.search(r"[A-Za-z]", title):
                    continue
                href = anchor.get("href", "")
                items.append(OpportunityItem(
                    source_id=f"luma-html-{href}",
                    source_name="lu.ma",
                    source_url=f"https://lu.ma{href}",
                    title=title[:300],
                    category=self.category,
                    subcategory="Tech event",
                    location="Nairobi, Kenya",
                    country="Kenya",
                    kenya_eligible=True,
                    metadata={"sub_source": "luma", "nairobi_event": True},
                ))
        self.log.info("Luma Nairobi: %d events", len(items))
        return items

    # -- MLH ---------------------------------------------------------------------
    async def _fetch_mlh(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(client, "GET", "https://mlh.io/seasons/2026/events")
        soup = self.parse_soup(response.text)
        items: list[OpportunityItem] = []
        for card in soup.select(".event-wrapper, .event")[:30]:
            anchor = card.select_one("a[href]")
            title_el = card.select_one(".event-name, h3, h2")
            if not anchor or not title_el:
                continue
            title = title_el.get_text(strip=True)
            href = anchor.get("href", "")
            text = card.get_text(" ", strip=True).lower()
            perks = [k for k in FUNDING_KEYWORDS if k in text]
            items.append(OpportunityItem(
                source_id=f"mlh-{href}",
                source_name="mlh.io",
                source_url=href if href.startswith("http") else f"https://mlh.io{href}",
                title=title[:300],
                description=f"MLH league hackathon. {card.get_text(' ', strip=True)[:300]}",
                category=self.category,
                subcategory="Hackathon",
                organization="Major League Hacking",
                funding_benefits=sorted(set(perks)),
                compensation_type=CompensationType.PRIZE if "prize" in text else CompensationType.UNKNOWN,
                metadata={"sub_source": "mlh"},
            ))
        self.log.info("MLH: %d events", len(items))
        return items

    # -- VC4A ----------------------------------------------------------------------
    async def _fetch_vc4a(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(client, "GET", "https://vc4a.com/events/")
        soup = self.parse_soup(response.text)
        items: list[OpportunityItem] = []
        for card in soup.select("article, .event-card, .listing-item")[:25]:
            anchor = card.select_one("a[href]")
            title_el = card.select_one("h2, h3, .title")
            if not anchor or not title_el:
                continue
            title = title_el.get_text(strip=True)
            href = anchor.get("href", "")
            if not title or not href:
                continue
            text = card.get_text(" ", strip=True).lower()
            perks = [k for k in FUNDING_KEYWORDS if k in text]
            items.append(OpportunityItem(
                source_id=f"vc4a-{href}",
                source_name="vc4a.com",
                source_url=href if href.startswith("http") else f"https://vc4a.com{href}",
                title=title[:300],
                description=card.get_text(" ", strip=True)[:400],
                category=self.category,
                subcategory="Startup event",
                organization="VC4A",
                africa_eligible=True,
                kenya_eligible=None,
                funding_benefits=sorted(set(perks)),
                metadata={"sub_source": "vc4a"},
            ))
        self.log.info("VC4A: %d events", len(items))
        return items
