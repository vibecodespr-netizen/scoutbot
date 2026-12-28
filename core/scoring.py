"""Configurable, explainable 0-100 opportunity scoring engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from core.models import OpportunityItem

# Default criterion weights (sum to 100). Override via user_preferences or
# constructor kwargs without touching engine code.
DEFAULT_WEIGHTS: dict[str, int] = {
    "skills": 25,
    "eligibility": 20,
    "compensation": 20,
    "accessibility": 15,
    "deadline": 10,
    "credibility": 10,
}

# Skill keywords treated as a strong personal match.
TECH_SKILL_KEYWORDS = [
    "playwright", "typescript", "python", "fastapi", "pytest", "selenium",
    "cypress", "qa", "sdet", "test automation", "automation", "backend",
    "api", "docker", "ci/cd", "javascript", "react", "node",
]

# Trust tiers for source domains (0..1 multiplier on credibility weight).
SOURCE_TRUST: dict[str, float] = {
    "github.com": 1.0,
    "api.github.com": 1.0,
    "algora.io": 0.9,
    "opire.dev": 0.8,
    "bountyhub.dev": 0.8,
    "hackerone.com": 0.9,
    "bugcrowd.com": 0.9,
    "devpost.com": 0.9,
    "remotive.com": 0.8,
    "arbeitnow.com": 0.8,
    "weworkremotely.com": 0.8,
    "lu.ma": 0.7,
    "eventbrite.com": 0.7,
    "mlh.io": 0.8,
    "vc4a.com": 0.8,
    "afrilabs.com": 0.8,
    "nlnet.nl": 0.9,
    "mozilla.org": 0.9,
    "myjobmag.co.ke": 0.7,
    "fuzu.com": 0.7,
    "brightermonday.co.ke": 0.7,
}


@dataclass
class ScoreBreakdown:
    total: int
    criteria: dict[str, float]
    reasons: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    priority_label: str = "Low priority"


def priority_label(score: int) -> str:
    if score >= 90:
        return "Exceptional match"
    if score >= 75:
        return "High priority"
    if score >= 60:
        return "Worth considering"
    if score >= 40:
        return "Low priority"
    return "Weak match"


class ScoringEngine:
    """Explainable scoring. Weights and preferences are injectable."""

    def __init__(
        self,
        weights: Optional[dict[str, int]] = None,
        preferred_skills: Optional[list[str]] = None,
        now: Optional[datetime] = None,
    ) -> None:
        self.weights = {**DEFAULT_WEIGHTS, **(weights or {})}
        self.preferred_skills = [s.lower() for s in (preferred_skills or TECH_SKILL_KEYWORDS)]
        self.now = now or datetime.now(timezone.utc)

    def score(self, item: OpportunityItem) -> ScoreBreakdown:
        criteria: dict[str, float] = {}
        reasons: list[str] = []
        missing: list[str] = []
        warnings: list[str] = []

        criteria["skills"] = self._score_skills(item, reasons, missing)
        criteria["eligibility"] = self._score_eligibility(item, reasons, missing, warnings)
        criteria["compensation"] = self._score_compensation(item, reasons, missing)
        criteria["accessibility"] = self._score_accessibility(item, reasons, warnings)
        criteria["deadline"] = self._score_deadline(item, reasons, missing)
        criteria["credibility"] = self._score_credibility(item, reasons)

        total = round(sum(criteria.values()))
        total = max(0, min(100, total))
        return ScoreBreakdown(
            total=total,
            criteria=criteria,
            reasons=reasons,
            missing=missing,
            warnings=warnings,
            priority_label=priority_label(total),
        )

    # -- criteria -------------------------------------------------------------
    def _score_skills(self, item: OpportunityItem, reasons: list[str], missing: list[str]) -> float:
        weight = self.weights["skills"]
        if not item.required_skills:
            missing.append("Required skills not specified by the source")
            haystack = " ".join([item.title, item.description]).lower()
            matches = [s for s in self.preferred_skills if s in haystack]
            if matches:
                reasons.append(f"Mentions your skills: {', '.join(matches[:4])}")
                return weight * 0.5
            return weight * 0.3
        lowered = {s.lower() for s in item.required_skills}
        matches = lowered.intersection(set(self.preferred_skills))
        if not matches:
            reasons.append("Skills do not overlap your preferred stack")
            return weight * 0.2
        ratio = min(1.0, len(matches) / 3)
        reasons.append(f"Strong match for {', '.join(sorted(matches))} skills")
        return weight * (0.6 + 0.4 * ratio)

    def _score_eligibility(
        self, item: OpportunityItem, reasons: list[str], missing: list[str], warnings: list[str]
    ) -> float:
        weight = self.weights["eligibility"]
        if item.kenya_eligible is True:
            reasons.append("Accepts applicants residing in Kenya")
            return weight
        if item.kenya_eligible is False:
            warnings.append("Kenya eligibility unclear or excluded by listing")
            return weight * 0.15
        if item.africa_eligible is True:
            reasons.append("Open to applicants across Africa")
            return weight * 0.85
        missing.append("Kenya eligibility not stated; verify before applying")
        return weight * 0.4

    def _score_compensation(self, item: OpportunityItem, reasons: list[str], missing: list[str]) -> float:
        weight = self.weights["compensation"]
        if item.reward_amount and item.reward_amount > 0:
            if item.compensation_type.value == "bounty":
                reasons.append(f"Provides a confirmed cash bounty ({item.reward_currency or 'USD'})")
            elif item.compensation_type.value == "grant":
                reasons.append("Provides grant funding")
            else:
                reasons.append("Disclosed compensation")
            base = weight * 0.85
            if item.reward_amount >= 1000:
                return base + weight * 0.15
            return base + weight * 0.05
        if item.compensation_type.value == "travel_grant" or "travel" in " ".join(item.funding_benefits).lower():
            reasons.append("Offers international travel sponsorship or funded attendance")
            return weight * 0.9
        if item.funding_benefits:
            reasons.append("Advertised perks: " + ", ".join(item.funding_benefits[:3]))
            return weight * 0.7
        if item.compensation_type.value == "salary":
            missing.append("Salary amount not disclosed")
            return weight * 0.5
        missing.append("No compensation information available")
        return weight * 0.2

    def _score_accessibility(self, item: OpportunityItem, reasons: list[str], warnings: list[str]) -> float:
        weight = self.weights["accessibility"]
        if not item.source_url:
            warnings.append("No application link available")
            return weight * 0.1
        score = weight * 0.7
        reasons.append("Direct application link available")
        if item.verification_status.value == "verified":
            score = weight
        elif item.verification_status.value == "expired":
            warnings.append("Listing appears expired")
            score = weight * 0.1
        return score

    def _score_deadline(self, item: OpportunityItem, reasons: list[str], missing: list[str]) -> float:
        weight = self.weights["deadline"]
        deadline = item.application_deadline
        if deadline is None:
            if item.event_date is not None:
                missing.append("Application deadline not stated")
                return weight * 0.4
            missing.append("No deadline information")
            return weight * 0.5
        days = (deadline - self.now).total_seconds() / 86400
        if days < 0:
            reasons.append("Deadline has passed")
            return 0.0
        if days <= 7:
            reasons.append("Deadline approaching within a week")
            return weight
        if days <= 21:
            reasons.append("Deadline within three weeks")
            return weight * 0.7
        return weight * 0.4

    def _score_credibility(self, item: OpportunityItem, reasons: list[str]) -> float:
        weight = self.weights["credibility"]
        trust = 0.5
        source = item.source_name.lower()
        for domain, multiplier in SOURCE_TRUST.items():
            if domain in source or domain in item.source_url.lower():
                trust = multiplier
                break
        if item.verification_status.value == "verified":
            return weight
        if item.verification_status.value == "partially_verified":
            return weight * max(trust, 0.6)
        return weight * trust


def score_opportunity(
    item: OpportunityItem, engine: Optional[ScoringEngine] = None
) -> ScoreBreakdown:
    engine = engine or ScoringEngine()
    breakdown = engine.score(item)
    item.priority_score = breakdown.total
    item.priority_reasons = breakdown.reasons[:6]
    return breakdown
