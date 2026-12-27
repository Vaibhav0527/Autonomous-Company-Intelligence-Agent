"""Schemas for extracted company intelligence, leadership, and contact info."""

import re
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, HttpUrl, field_validator

from backend.app.schemas.common import FieldAvailability, SourceEvidence

_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])")


class LeadershipMember(BaseModel):
    """Executive or founder profile extracted from public sources."""

    name: str = Field(..., min_length=1)
    role: str | None = Field(default=None, description="Title or role if publicly stated.")
    linkedin_url: HttpUrl | None = Field(
        default=None,
        description="Public LinkedIn profile URL when discoverable; None otherwise.",
    )
    source_url: HttpUrl | None = Field(
        default=None,
        description="Page or search result URL where this person was identified.",
    )

    @field_validator("name")
    @classmethod
    def _validate_non_blank_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("LeadershipMember name cannot be empty or whitespace-only.")
        return cleaned


class ContactInformation(BaseModel):
    """Public contact channels with explicit availability semantics."""

    emails: list[EmailStr] | None = Field(
        default=None,
        description="Public contact emails; None = unavailable, [] = confirmed none found.",
    )
    emails_availability: FieldAvailability = FieldAvailability.UNAVAILABLE
    contact_page_url: HttpUrl | None = None


class CompanyIntelligence(BaseModel):
    """Structured intelligence extracted for a single company domain."""

    company_name: str | None = None
    domain: str = Field(..., min_length=1)
    company_overview: str | None = Field(
        default=None,
        description="Exactly two-sentence company overview when available; None if unavailable.",
    )
    target_audience_icp: str | None = Field(
        default=None,
        description="Target audience / Ideal Customer Profile; None if unavailable.",
    )
    contact_info: ContactInformation | None = None
    leadership: list[LeadershipMember] | None = Field(
        default=None,
        description="Leadership members; None = unavailable, [] = confirmed empty.",
    )
    leadership_availability: FieldAvailability = FieldAvailability.UNAVAILABLE
    confidence_score: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Extraction confidence between 0 and 1; None if not yet scored.",
    )
    extraction_status: Literal["complete", "incomplete", "unavailable"] = Field(
        default="unavailable",
        description="Distinguishes complete extraction from incomplete or unavailable.",
    )
    sources: list[SourceEvidence] = Field(default_factory=list)

    @field_validator("company_overview")
    @classmethod
    def _validate_two_sentences(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.strip().split())
        if not cleaned:
            return None
        sentences = [s.strip() for s in _SENTENCE_END_RE.split(cleaned) if s.strip()]
        if len(sentences) != 2:
            raise ValueError(
                f"company_overview must contain exactly two sentences (got {len(sentences)})."
            )
        return cleaned
