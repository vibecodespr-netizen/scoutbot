"""GitHub bounty-labeled issues via the official Search Issues API."""

from __future__ import annotations

import re
from typing import Any, Optional

from core.base_collector import BaseCollector
from core.models import CompensationType, OpportunityItem

SEARCH_API = "https://api.github.com/search/issues"

# Bounty detection: label text plus explicit money markers in title/body.
MONEY_RE = re.compile(r"\$\s?([\d,]+)(?:\.\d+)?|(?:^|\s)€\s?([\d,]+)")


class GitHubBountiesCollector(BaseCollector):
    name = "github_bounties"
    category = "GitHub Bounty"
    frequency = "every_run"
    description = "Open GitHub issues carrying a bounty label, matched to your tech stack"
    priority = 2

    QUERIES = [
        'is:issue is:open label:bounty language:typescript comments:<10',
        'is:issue is:open label:bounty language:python comments:<10',
        'is:issue is:open label:bounty language:javascript comments:<10',
        'is:issue is:open label:bounty playwright',
        'is:issue is:open label:bug bounty language:python comments:<10',
        'is:issue is:open "bounty" label:help wanted playwright',
        'is:issue is:open label:bounty fastapi',
        'is:issue is:open label:bounty testing automation',
    ]

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/vnd.github+json"}
        token = getattr(self.settings, "github_token", "") if self.settings else ""
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    async def collect(self) -> list[OpportunityItem]:
        items: list[OpportunityItem] = []
        seen_ids: set[str] = set()
        token = getattr(self.settings, "github_token", "") if self.settings else ""
        # Unauthenticated search is limited to ~10 req/min; pace accordingly.
        pace = 1.5 if token else 7.0
        async with self.make_client(base_url="https://api.github.com", headers=self._headers()) as client:
            for query in self.QUERIES:
                try:
                    response = await self.request_with_retry(
                        client, "GET", "/search/issues",
                        params={"q": query, "per_page": 15, "sort": "updated", "order": "desc"},
                        rate_limit_per_second=1.0 / pace,
                    )
                except RuntimeError as exc:
                    self.log.warning("Search failed for query %r: %s", query, exc)
                    continue
                payload = response.json()
                for entry in payload.get("items", []):
                    # Exclude pull requests explicitly.
                    if "pull_request" in entry:
                        continue
                    issue_id = str(entry.get("id", ""))
                    if issue_id in seen_ids:
                        continue
                    seen_ids.add(issue_id)
                    item = self._to_item(entry)
                    if item:
                        items.append(item)
        self.log.info("GitHub search: %d bounty issues", len(items))
        return items

    def _to_item(self, entry: dict[str, Any]) -> Optional[OpportunityItem]:
        repo_url = entry.get("repository_url", "")
        html_url = entry.get("html_url", "")
        title = entry.get("title", "")
        if not html_url or not title:
            return None
        labels = [lbl.get("name", "") for lbl in entry.get("labels", []) if isinstance(lbl, dict)]
        body = entry.get("body") or ""
        text = f"{title}\n{body}"
        # Only count as confirmed money when an explicit amount is present.
        money = MONEY_RE.search(text)
        amount = None
        currency = "USD"
        if money:
            raw = money.group(1) or money.group(2)
            if raw:
                amount = float(raw.replace(",", ""))
                currency = "EUR" if money.group(2) else "USD"
        language = ""
        repo_match = re.search(r"/repos/[^/]+/[^/]+", repo_url)
        repo_html = ""
        if repo_match:
            repo_html = "https://github.com" + repo_match.group(0).replace("/repos", "", 1)

        skills = [
            lang for lang in ("python", "typescript", "javascript", "playwright", "fastapi", "testing")
            if lang in text.lower() or lang in (repo_url + labels and " ".join(labels).lower() or "")
        ]

        return OpportunityItem(
            source_id=str(entry.get("id", html_url)),
            source_name="api.github.com",
            source_url=html_url,
            title=title[:300],
            description=(body or "")[:800],
            category=self.category,
            subcategory="GitHub issue",
            organization=repo_url.split("/repos/")[-1] if "/repos/" in repo_url else None,
            location=None,
            remote_type="remote",
            required_skills=sorted(set(skills)),
            reward_amount=amount,
            reward_currency=currency if amount else None,
            compensation_type=CompensationType.BOUNTY if amount else CompensationType.UNKNOWN,
            posted_at=entry.get("created_at"),
            last_verified_at=None,
            metadata={
                "labels": labels,
                "comment_count": entry.get("comments", 0),
                "repository_url": repo_html or repo_url,
                "bounty_confirmed": amount is not None,
                "language": language,
            },
        )
