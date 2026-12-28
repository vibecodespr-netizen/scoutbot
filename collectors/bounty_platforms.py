"""Open-source bounty platforms: Algora, Opire, BountyHub."""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from core.base_collector import BaseCollector
from core.models import CompensationType, OpportunityItem

MONEY_RE = re.compile(r"\$\s?([\d,]+)(?:\.\d+)?")


class BountyPlatformsCollector(BaseCollector):
    name = "bounty_platforms"
    category = "Open-Source Bounty"
    frequency = "every_run"
    description = "Funded open-source issues from Algora, Opire, and BountyHub"
    priority = 2

    async def collect(self) -> list[OpportunityItem]:
        items: list[OpportunityItem] = []
        async with self.make_client() as client:
            for fetch in (self._fetch_algora, self._fetch_opire, self._fetch_bountyhub):
                try:
                    items.extend(await fetch(client))
                except Exception as exc:
                    self.log.warning("Sub-source failed: %s: %s", fetch.__name__, exc)
        return items

    # -- Algora (public console JSON embedded in page) --------------------------
    async def _fetch_algora(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(client, "GET", "https://algora.io/bounties")
        items: list[OpportunityItem] = []
        # Algora exposes a JSON API used by its console.
        try:
            api_resp = await self.request_with_retry(
                client, "GET", "https://algora.io/api/bounties",
                headers={"Accept": "application/json"},
            )
            data = api_resp.json()
            entries = data if isinstance(data, list) else data.get("bounties") or data.get("data") or []
        except Exception:
            entries = self._algora_from_html(response.text)
        for entry in entries[:50]:
            item = self._algora_item(entry)
            if item:
                items.append(item)
        self.log.info("Algora: %d bounties", len(items))
        return items

    def _algora_from_html(self, html: str) -> list[dict[str, Any]]:
        soup = self.parse_soup(html)
        entries: list[dict[str, Any]] = []
        for card in soup.select("a[href^='/'][class*='card'], a[href*='/bounty/'], div[class*='bounty']")[:50]:
            anchor = card if card.name == "a" else card.select_one("a[href]")
            if not anchor:
                continue
            text = card.get_text(" ", strip=True)
            money = MONEY_RE.search(text)
            entries.append({
                "title": text[:200],
                "url": anchor.get("href", ""),
                "amount": money.group(1).replace(",", "") if money else None,
                "description": text[:400],
            })
        return entries

    def _algora_item(self, entry: dict[str, Any]) -> Optional[OpportunityItem]:
        title = (entry.get("title") or "").strip()
        url = entry.get("url") or ""
        if not title or not url:
            return None
        if url.startswith("/"):
            url = f"https://algora.io{url}"
        amount = self.safe_float(entry.get("amount"))
        return OpportunityItem(
            source_id=f"algora-{url}",
            source_name="algora.io",
            source_url=url,
            title=title[:300],
            description=(entry.get("description") or "")[:600],
            category=self.category,
            subcategory="Open-source bounty",
            organization="Algora project",
            remote_type="remote",
            reward_amount=amount,
            reward_currency="USD" if amount else None,
            compensation_type=CompensationType.BOUNTY if amount else CompensationType.UNKNOWN,
            status="discovered",
            metadata={"platform": "algora", "bounty_confirmed": amount is not None},
        )

    # -- Opire --------------------------------------------------------------------
    async def _fetch_opire(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(client, "GET", "https://opire.dev/")
        soup = self.parse_soup(response.text)
        items: list[OpportunityItem] = []
        for card in soup.select("a[href*='github.com'], div[class*='issue'], article")[:40]:
            anchor = card if card.name == "a" else card.select_one("a[href*='github.com']")
            if not anchor:
                continue
            text = card.get_text(" ", strip=True)
            if len(text) < 15:
                continue
            money = MONEY_RE.search(text)
            amount = self.safe_float(money.group(1).replace(",", "")) if money else None
            url = anchor.get("href", "")
            items.append(OpportunityItem(
                source_id=f"opire-{url}",
                source_name="opire.dev",
                source_url=url or "https://opire.dev/",
                title=text[:200],
                description=text[:500],
                category=self.category,
                subcategory="Open-source bounty",
                organization="Opire listing",
                remote_type="remote",
                reward_amount=amount,
                reward_currency="USD" if amount else None,
                compensation_type=CompensationType.BOUNTY if amount else CompensationType.UNKNOWN,
                metadata={"platform": "opire", "bounty_confirmed": amount is not None},
            ))
        self.log.info("Opire: %d bounties", len(items))
        return items

    # -- BountyHub -------------------------------------------------------------------
    async def _fetch_bountyhub(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(client, "GET", "https://bountyhub.dev/issues")
        soup = self.parse_soup(response.text)
        items: list[OpportunityItem] = []
        for card in soup.select("tr, a[href*='/issues/'], article, .issue")[:50]:
            anchor = card if card.name == "a" else card.select_one("a[href]")
            if not anchor:
                continue
            text = card.get_text(" ", strip=True)
            if len(text) < 15:
                continue
            money = MONEY_RE.search(text)
            amount = self.safe_float(money.group(1).replace(",", "")) if money else None
            url = anchor.get("href", "")
            if url.startswith("/"):
                url = f"https://bountyhub.dev{url}"
            items.append(OpportunityItem(
                source_id=f"bountyhub-{url}",
                source_name="bountyhub.dev",
                source_url=url,
                title=text[:200],
                description=text[:500],
                category=self.category,
                subcategory="Open-source bounty",
                organization="BountyHub listing",
                remote_type="remote",
                reward_amount=amount,
                reward_currency="USD" if amount else None,
                compensation_type=CompensationType.BOUNTY if amount else CompensationType.UNKNOWN,
                metadata={"platform": "bountyhub", "bounty_confirmed": amount is not None},
            ))
        self.log.info("BountyHub: %d bounties", len(items))
        return items
