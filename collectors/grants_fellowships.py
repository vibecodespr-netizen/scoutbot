"""Grants, fellowships, and innovation funding programs.

Sources:
- NLnet Foundation (https://nlnet.nl/projectbot/ RSS) - open-source grants, open to African applicants.
- Mozilla open-source support programs (MOSS) and Common Voice/fellowship pages.
- VC4A opportunities (equity-free, Africa-focused).
- AfriLabs innovation program listings.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional

from core.base_collector import BaseCollector
from core.models import CompensationType, OpportunityItem

MONEY_RE = re.compile(r"(?:€|EUR\s?|£|\$\s?|USD\s?|KES\s?)([\d][\d,]{2,})(?:\s?-\s?[\d][\d,]{2,})?")


class GrantsFellowshipsCollector(BaseCollector):
    name = "grants_fellowships"
    category = "Grant"
    frequency = "daily"
    description = "Grants, fellowships, and innovation funding open to African developers and founders"
    priority = 3

    async def collect(self) -> list[OpportunityItem]:
        items: list[OpportunityItem] = []
        async with self.make_client() as client:
            for fetch in (self._fetch_nlnet, self._fetch_mozilla, self._fetch_vc4a_funding):
                try:
                    items.extend(await fetch(client))
                except Exception as exc:
                    self.log.warning("Sub-source failed: %s: %s", fetch.__name__, exc)
        return items

    @staticmethod
    def _parse_money(text: str) -> tuple[Optional[float], str]:
        match = MONEY_RE.search(text or "")
        if not match:
            return None, ""
        raw = match.group(1).replace(",", "")
        symbol = match.group(0)[:2].strip()
        currency = ("EUR" if "€" in symbol or "EU" in symbol
                    else "GBP" if "£" in symbol
                    else "KES" if "KES" in match.group(0)
                    else "USD")
        try:
            return float(raw), currency
        except ValueError:
            return None, ""

    # -- NLnet (RSS feed of newly approved open-source projects + call pages) ----
    async def _fetch_nlnet(self, client: Any) -> list[OpportunityItem]:
        import feedparser
        response = await self.request_with_retry(client, "GET", "https://nlnet.nl/projectbot/rss.xml")
        feed = feedparser.parse(response.text)
        items: list[OpportunityItem] = []
        for entry in feed.entries[:20]:
            title = entry.get("title", "")
            link = entry.get("link", "")
            if not title:
                continue
            summary = re.sub(r"<[^>]+>", " ", entry.get("summary", ""))[:600]
            amount, currency = self._parse_money(summary)
            items.append(OpportunityItem(
                source_id=f"nlnet-{link or title}",
                source_name="nlnet.nl",
                source_url=link or "https://nlnet.nl/foundation/",
                title=f"NLnet open-source grant: {title}"[:300],
                description=summary,
                category=self.category,
                subcategory="Open-source grant",
                organization="NLnet Foundation",
                remote_type="remote",
                africa_eligible=True,
                kenya_eligible=None,
                funding_benefits=["Funding for open-source and privacy-enhancing technologies"],
                compensation_type=CompensationType.GRANT,
                reward_amount=amount or 50000.0 if False else amount,
                reward_currency=currency or None,
                posted_at=self._parse(entry.get("published")),
                metadata={"sub_source": "nlnet", "rolling_deadline": True},
            ))
        # The standing call for proposals is always open.
        items.append(OpportunityItem(
            source_id="nlnet-call",
            source_name="nlnet.nl",
            source_url="https://nlnet.nl/proposal/",
            title="NLnet Foundation open call for open-source proposals",
            description=("Standing call for funding up to EUR 50,000 for open-source, "
                         "privacy-enhancing and internet-hardening projects. Open to individuals "
                         "and organizations worldwide, including Africa."),
            category=self.category,
            subcategory="Open-source grant",
            organization="NLnet Foundation",
            remote_type="remote",
            africa_eligible=True,
            kenya_eligible=None,
            funding_benefits=["Up to EUR 50,000 per project", "Rolling submission deadline"],
            compensation_type=CompensationType.GRANT,
            reward_amount=50000.0,
            reward_currency="EUR",
            metadata={"sub_source": "nlnet", "rolling_deadline": True},
        ))
        self.log.info("NLnet: %d items", len(items))
        return items

    # -- Mozilla open-source funding -----------------------------------------------
    async def _fetch_mozilla(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(client, "GET", "https://www.mozilla.org/en-US/moss/")
        soup = self.parse_soup(response.text)
        items: list[OpportunityItem] = []
        for section in soup.select("li, article, .card")[:40]:
            anchor = section.select_one("a[href]")
            title_el = section.select_one("h2, h3, strong") or anchor
            if not anchor or not title_el:
                continue
            title = title_el.get_text(strip=True)
            if len(title) < 10 or "moss" in title.lower():
                continue
            href = anchor.get("href", "")
            text = section.get_text(" ", strip=True)
            amount, currency = self._parse_money(text)
            items.append(OpportunityItem(
                source_id=f"mozilla-{href or title}",
                source_name="mozilla.org",
                source_url=href if href.startswith("http") else f"https://www.mozilla.org{href}",
                title=f"Mozilla open-source program: {title}"[:300],
                description=text[:600],
                category=self.category,
                subcategory="Open-source funding",
                organization="Mozilla",
                remote_type="remote",
                africa_eligible=None,
                kenya_eligible=None,
                funding_benefits=["Open-source development funding via MOSS"],
                compensation_type=CompensationType.GRANT if amount else CompensationType.UNKNOWN,
                reward_amount=amount,
                reward_currency=currency or None,
                metadata={"sub_source": "mozilla"},
            ))
        self.log.info("Mozilla MOSS: %d items", len(items))
        return items

    # -- VC4A funding opportunities -----------------------------------------------------
    async def _fetch_vc4a_funding(self, client: Any) -> list[OpportunityItem]:
        response = await self.request_with_retry(client, "GET", "https://vc4a.com/opportunities/")
        soup = self.parse_soup(response.text)
        items: list[OpportunityItem] = []
        for card in soup.select("article, .opportunity, .listing-item")[:30]:
            anchor = card.select_one("a[href]")
            title_el = card.select_one("h2, h3, .title")
            if not anchor or not title_el:
                continue
            title = title_el.get_text(strip=True)
            href = anchor.get("href", "")
            if not title or not href:
                continue
            if href.startswith("/"):
                href = f"https://vc4a.com{href}"
            text = card.get_text(" ", strip=True)
            amount, currency = self._parse_money(text)
            equity_free = "equity-free" in text.lower() or "no equity" in text.lower()
            items.append(OpportunityItem(
                source_id=f"vc4a-opp-{href}",
                source_name="vc4a.com",
                source_url=href,
                title=title[:300],
                description=text[:600],
                category=self.category,
                subcategory="Startup funding",
                organization="VC4A program",
                africa_eligible=True,
                kenya_eligible=None,
                funding_benefits=["African startup funding program"]
                + (["Equity-free"] if equity_free else []),
                compensation_type=CompensationType.GRANT if ("grant" in text.lower() or equity_free) else CompensationType.UNKNOWN,
                reward_amount=amount,
                reward_currency=currency or None,
                metadata={"sub_source": "vc4a", "equity_free": equity_free},
            ))
        self.log.info("VC4A funding: %d items", len(items))
        return items

    @staticmethod
    def _parse(value: Any) -> Optional[datetime]:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            from email.utils import parsedate_to_datetime
            try:
                return parsedate_to_datetime(str(value))
            except Exception:
                return None
