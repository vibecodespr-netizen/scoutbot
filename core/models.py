"""Pydantic data models for ScoutBot opportunities and run bookkeeping."""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, Field, field_validator, HttpUrl, model_validator

TRACKING_STATUSES = {
    "discovered",
    "shortlisted",
    "saved",
    "applied",
    "assessment",
    "interview",
    "rejected",
    "accepted",
    "expired",
}
VERIFICATION_STATUSES = {"verified", "partially_verified", "unverified", "expired", "withdrawn"}
VALID_FREQUENCIES = {"every_run", "daily", "weekly"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalize_url(url: str) -> str:
    """Canonicalize a URL for deduplication: lowercase host, drop fragments,
    strip common tracking parameters, normalize trailing slash."""
    if not url or not url.strip():
        return ""
    url = url.strip()
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = "https://" + url
    try:
        parts = urlsplit(url)
    except ValueError:
        return url

    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    port = parts.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        host = f"{host}:{port}"

    tracking_params = {
        "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
        "ref", "ref_src", "fbclid", "gclid", "mc_cid", "mc_eid", "igshid",
        "utm_id", "spm", "share_id",
    }
    query = "&".join(
        piece
        for piece in parts.query.split("&")
        if piece and piece.split("=", 1)[0].lower() not in tracking_params
    )
    path = parts.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return urlunsplit((scheme, host, path, query, ""))


def make_fingerprint(
    source_name: str,
    source_id: str,
    source_url: str,
    title: str,
    organization: Optional[str] = None,
) -> str:
    """Stable SHA-256 identity of an opportunity within a source."""
    normalized_url = normalize_url(source_url)
    org = (organization or "").strip().lower()
    raw = "|".join(
        part.strip().lower() for part in (source_name, source_id, normalized_url, title, org)
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class RemoteType(str, Enum):
    UNKNOWN = "unknown"
    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"


class CompensationType(str, Enum):
    UNKNOWN = "unknown"
    SALARY = "salary"
    HOURLY = "hourly"
    BOUNTY = "bounty"
    GRANT = "grant"
    PRIZE = "prize"
    TRAVEL_GRANT = "travel_grant"
    UNSALARIED = "unsalaried"


class VerificationStatus(str, Enum):
    VERIFIED = "verified"
    PARTIALLY_VERIFIED = "partially_verified"
    UNVERIFIED = "unverified"
    EXPIRED = "expired"
    WITHDRAWN = "withdrawn"


class OpportunityItem(BaseModel):
    """Normalized opportunity emitted by any collector."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    fingerprint: str = ""
    source_id: str
    source_name: str
    source_url: str
    canonical_url: str = ""
    title: str
    description: str = ""
    category: str
    subcategory: Optional[str] = None
    organization: Optional[str] = None
    location: Optional[str] = None
    country: Optional[str] = None
    remote_type: RemoteType = RemoteType.UNKNOWN
    eligible_countries: list[str] = Field(default_factory=list)
    kenya_eligible: Optional[bool] = None
    africa_eligible: Optional[bool] = None
    experience_level: Optional[str] = None
    required_skills: list[str] = Field(default_factory=list)
    reward_amount: Optional[float] = None
    reward_currency: Optional[str] = None
    compensation_type: CompensationType = CompensationType.UNKNOWN
    funding_benefits: list[str] = Field(default_factory=list)
    event_date: Optional[datetime] = None
    application_deadline: Optional[datetime] = None
    deadline_timezone: str = "Africa/Nairobi"
    posted_at: Optional[datetime] = None
    first_seen_at: datetime = Field(default_factory=utcnow)
    last_seen_at: datetime = Field(default_factory=utcnow)
    last_verified_at: Optional[datetime] = None
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    priority_score: Optional[int] = None
    priority_reasons: list[str] = Field(default_factory=list)
    status: str = "discovered"
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("title")
    @classmethod
    def title_not_empty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("title must not be empty")
        return value

    @field_validator("source_id", "source_name", "category")
    @classmethod
    def strip_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("required field must not be empty")
        return value

    @field_validator("source_url")
    @classmethod
    def url_valid(cls, value: str) -> str:
        value = value.strip()
        if not re.match(r"^https?://", value, re.IGNORECASE):
            raise ValueError(f"source_url must be an http(s) URL: {value!r}")
        return value

    @field_validator("status")
    @classmethod
    def status_valid(cls, value: str) -> str:
        if value not in TRACKING_STATUSES:
            raise ValueError(f"status must be one of {sorted(TRACKING_STATUSES)}")
        return value

    @field_validator("fingerprint", mode="before")
    @classmethod
    def compute_fingerprint(cls, value: str, info: Any) -> str:
        if value:
            return value
        data = info.data
        if data.get("source_name") and data.get("title"):
            return make_fingerprint(
                data["source_name"], data.get("source_id", ""), data.get("source_url", ""),
                data["title"], data.get("organization"),
            )
        return ""

    @field_validator("canonical_url", mode="before")
    @classmethod
    def compute_canonical_url(cls, value: str, info: Any) -> str:
        if value:
            return normalize_url(value)
        source_url = info.data.get("source_url", "")
        return normalize_url(source_url) if source_url else ""

    @field_validator(
        "eligible_countries", "required_skills", "funding_benefits", "priority_reasons"
    )
    @classmethod
    def clean_string_lists(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for entry in value:
            text = str(entry).strip()
            if text and text not in cleaned:
                cleaned.append(text)
        return cleaned

    @model_validator(mode="after")
    def finalize(self) -> "OpportunityItem":
        if not self.fingerprint:
            self.fingerprint = make_fingerprint(
                self.source_name, self.source_id, self.source_url, self.title, self.organization
            )
        if not self.canonical_url:
            self.canonical_url = normalize_url(self.source_url)
        return self

    def effective_deadline(self) -> Optional[datetime]:
        return self.application_deadline
