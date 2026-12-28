"""Verification engine: rechecks listings, deadlines, links, and evidence quality."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import httpx

from core.models import OpportunityItem, VerificationStatus

logger = logging.getLogger(__name__)


@dataclass
class VerificationResult:
    status: VerificationStatus
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    link_alive: Optional[bool] = None
    checked_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


# Domains considered high-trust for evidence-based verification.
TRUSTED_SOURCES = (
    "api.github.com", "github.com", "algora.io", "hackerone.com", "bugcrowd.com",
    "devpost.com", "remotive.com", "arbeitnow.com", "nlnet.nl", "mozilla.org",
)


class VerificationEngine:
    def __init__(self, request_timeout: int = 15, max_link_checks: int = 30) -> None:
        self.request_timeout = request_timeout
        self.max_link_checks = max_link_checks

    def verify(self, item: OpportunityItem, now: Optional[datetime] = None) -> VerificationResult:
        now = now or datetime.now(timezone.utc)
        reasons: list[str] = []
        warnings: list[str] = []

        if item.verification_status == VerificationStatus.WITHDRAWN:
            return VerificationResult(VerificationStatus.WITHDRAWN, ["Previously marked withdrawn"])

        if item.application_deadline and item.application_deadline < now:
            return VerificationResult(
                VerificationStatus.EXPIRED,
                [f"Deadline passed on {item.application_deadline.date().isoformat()}"],
            )

        # Evidence strength from the listing itself.
        confirmed_reward = bool(item.reward_amount and item.reward_amount > 0)
        confirmed_funding = bool(item.funding_benefits)
        evidence_points = 0
        if confirmed_reward:
            evidence_points += 1
            reasons.append("Reward amount explicitly stated by source")
        if confirmed_funding:
            evidence_points += 1
            reasons.append("Funding benefits explicitly advertised")
        if item.kenya_eligible is not None:
            evidence_points += 1
            reasons.append("Eligibility stated by source" if item.kenya_eligible else "Kenya eligibility restricted by source")
        if item.source_name.lower() in TRUSTED_SOURCES or any(
            d in item.source_url.lower() for d in TRUSTED_SOURCES
        ):
            evidence_points += 1
            reasons.append("Source is a known structured API or official program page")

        if evidence_points >= 3:
            status = VerificationStatus.VERIFIED
        elif evidence_points >= 1:
            status = VerificationStatus.PARTIALLY_VERIFIED
        else:
            status = VerificationStatus.UNVERIFIED
            warnings.append("Listing lacks explicit reward, funding, or eligibility evidence")

        if confirmed_reward is False and item.compensation_type.value in ("bounty", "grant", "prize"):
            warnings.append("Compensation claimed but no confirmed amount; treat as unconfirmed")

        if not item.application_deadline and not item.event_date:
            warnings.append("No deadline or event date; listing may be evergreen")

        return VerificationResult(status, reasons, warnings)

    async def check_link(self, url: str) -> Optional[bool]:
        """HEAD (fallback GET) the application URL. Returns None when unchecked."""
        if not url or not url.startswith(("http://", "https://")):
            return None
        if self.max_link_checks <= 0:
            return None
        try:
            async with httpx.AsyncClient(
                follow_redirects=True, timeout=self.request_timeout,
                headers={"User-Agent": "ScoutBot/1.0 (link verification)"},
            ) as client:
                try:
                    response = await client.head(url)
                    if response.status_code in (403, 405, 501):
                        response = await client.get(url)
                except httpx.HTTPStatusError:
                    return False
                if response.status_code < 400:
                    return True
                logger.info("Link check for %s returned HTTP %s", url, response.status_code)
                return False
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            logger.info("Link check failed for %s: %s", url, exc.__class__.__name__)
            return False

    def check_deadline_state(self, item: OpportunityItem, now: Optional[datetime] = None) -> str:
        now = now or datetime.now(timezone.utc)
        deadline = item.application_deadline
        if deadline is None:
            return "no_deadline"
        if deadline < now:
            return "passed"
        days = (deadline - now).total_seconds() / 86400
        if days <= 7:
            return "urgent"
        return "open"
