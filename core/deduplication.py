"""Deduplication: fingerprints, canonical URLs, fuzzy title/organization matching."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Optional

from core.models import OpportunityItem, make_fingerprint, normalize_url

STOPWORDS = {
    "the", "a", "an", "of", "for", "at", "in", "on", "and", "with", "to",
    "job", "role", "position", "opportunity", "vacancy", "opening", "hiring",
}


def normalize_title(title: str) -> str:
    lowered = re.sub(r"[^\w\s]", " ", title.lower())
    words = [w for w in lowered.split() if w and w not in STOPWORDS]
    return " ".join(words)


@dataclass
class DuplicateMatch:
    existing_fingerprint: str
    similarity: float
    kind: str  # "exact_fingerprint", "same_canonical_url", "similar_title"
    title: str


@dataclass
class DuplicateIndex:
    """In-memory index over stored opportunities for cross-source detection."""

    entries: list[dict] = field(default_factory=list)

    def add(self, item: OpportunityItem, stored_id: Optional[str] = None) -> None:
        self.entries.append({
            "fingerprint": item.fingerprint,
            "canonical_url": item.canonical_url,
            "title": normalize_title(item.title),
            "organization": (item.organization or "").strip().lower(),
            "source_name": item.source_name,
            "id": stored_id or item.id,
        })

    @classmethod
    def from_items(cls, items: list[OpportunityItem]) -> "DuplicateIndex":
        index = cls()
        for item in items:
            index.add(item)
        return index

    def find(self, item: OpportunityItem) -> Optional[DuplicateMatch]:
        for entry in self.entries:
            if entry["fingerprint"] == item.fingerprint:
                return DuplicateMatch(entry["fingerprint"], 1.0, "exact_fingerprint", entry["title"])
            if item.canonical_url and entry["canonical_url"] and entry["canonical_url"] == item.canonical_url:
                return DuplicateMatch(entry["fingerprint"], 0.99, "same_canonical_url", entry["title"])
            similarity = self.title_similarity(item, entry)
            if similarity >= 0.92:
                return DuplicateMatch(entry["fingerprint"], similarity, "similar_title", entry["title"])
        return None

    @staticmethod
    def title_similarity(item: OpportunityItem, entry: dict) -> float:
        title_score = SequenceMatcher(
            None, normalize_title(item.title), entry["title"]
        ).ratio()
        org_score = 0.0
        item_org = (item.organization or "").strip().lower()
        if item_org and entry["organization"]:
            org_score = 1.0 if item_org == entry["organization"] else 0.0
        same_url_host = (
            item.canonical_url
            and entry["canonical_url"]
            and url_host(item.canonical_url) == url_host(entry["canonical_url"])
        )
        if org_score == 1.0 and same_url_host:
            title_score = min(1.0, title_score + 0.05)
        return title_score

    def rebuild_fingerprint(self, item: OpportunityItem) -> str:
        return make_fingerprint(
            item.source_name, item.source_id, item.source_url, item.title, item.organization
        )


def url_host(url: str) -> str:
    from urllib.parse import urlsplit
    try:
        return (urlsplit(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def reconcile(index: DuplicateIndex, item: OpportunityItem) -> tuple[bool, Optional[DuplicateMatch]]:
    """Returns (is_duplicate, match). Callers decide merge vs. new insertion."""
    match = index.find(item)
    return (match is not None, match)
