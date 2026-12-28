"""Transparent evidence-based confidence scoring for extracted company intelligence."""

from dataclasses import dataclass

from backend.app.processing.pipeline import PreprocessingBatchResult
from backend.app.schemas.common import FieldAvailability, PageCategory
from backend.app.schemas.intelligence import CompanyIntelligence

_HIGH_SIGNAL_CATEGORIES = frozenset(
    {
        PageCategory.HOME,
        PageCategory.ABOUT,
        PageCategory.TEAM,
        PageCategory.CONTACT,
        PageCategory.PRODUCT,
    }
)


@dataclass(frozen=True)
class ConfidenceBreakdown:
    """Decomposed confidence score components for transparency."""

    completeness: float
    source_reliability: float
    verification_quality: float
    hallucination_penalty: float
    total: float


def compute_confidence_score(
    intelligence: CompanyIntelligence,
    batch: PreprocessingBatchResult,
    *,
    hallucinations_stripped: int = 0,
) -> ConfidenceBreakdown:
    """Compute a calibrated, transparent confidence score in [0.0, 1.0].

    Distinguishes verified presence from verified absence (CONFIRMED_EMPTY) and avoids
    inflating scores via repeated citations.
    """
    if intelligence.extraction_status == "unavailable":
        return ConfidenceBreakdown(
            completeness=0.0,
            source_reliability=0.0,
            verification_quality=0.0,
            hallucination_penalty=0.0,
            total=0.0,
        )

    completeness = 0.0
    if intelligence.company_overview:
        completeness += 0.18
    if intelligence.target_audience_icp:
        completeness += 0.12

    if intelligence.contact_info is not None:
        if intelligence.contact_info.emails_availability == FieldAvailability.AVAILABLE:
            completeness += 0.075
        elif intelligence.contact_info.emails_availability == FieldAvailability.CONFIRMED_EMPTY:
            completeness += 0.025

    if intelligence.leadership_availability == FieldAvailability.AVAILABLE:
        completeness += 0.075
    elif intelligence.leadership_availability == FieldAvailability.CONFIRMED_EMPTY:
        completeness += 0.025

    high_signal_pages = sum(
        1
        for doc in batch.documents
        if doc.category in _HIGH_SIGNAL_CATEGORIES and doc.char_count > 0
    )
    source_reliability = min(0.25, high_signal_pages * 0.0625)
    if batch.cleaned_chars >= 500:
        source_reliability = min(0.30, source_reliability + 0.05)

    verification_quality = 0.0
    has_grounded_emails = bool(
        intelligence.contact_info is not None
        and intelligence.contact_info.emails
        and len(intelligence.contact_info.emails) > 0
    )
    if has_grounded_emails:
        verification_quality += 0.07

    leaders = intelligence.leadership or []
    n_leaders = len(leaders)
    role_coverage = (
        sum(1 for m in leaders if m.role) / n_leaders if n_leaders > 0 else 0.0
    )
    linkedin_coverage = (
        sum(1 for m in leaders if m.linkedin_url) / n_leaders
        if n_leaders > 0
        else 0.0
    )
    has_grounded_linkedin = linkedin_coverage > 0.0
    if n_leaders > 0:
        verification_quality += 0.04 * role_coverage + 0.07 * linkedin_coverage

    # Deduplicate source citations by unique URL (ignoring llm_citation padding).
    unique_evidence_urls = {
        str(s.url).rstrip("/")
        for s in intelligence.sources
        if s.field_name != "llm_citation"
    }
    if unique_evidence_urls and (
        intelligence.company_overview or has_grounded_emails or intelligence.leadership
    ):
        verification_quality += min(0.07, len(unique_evidence_urls) * 0.0175)

    penalty = min(0.35, hallucinations_stripped * 0.08)
    raw_total = completeness + source_reliability + verification_quality - penalty

    # Cap confidence based on leadership, role, and LinkedIn profile coverage.
    if not intelligence.leadership and not has_grounded_linkedin:
        cap = 0.65 if not has_grounded_emails else 0.72
        raw_total = min(raw_total, cap)
    elif intelligence.leadership and not has_grounded_linkedin:
        raw_total = min(raw_total, 0.85)
    elif intelligence.leadership and (role_coverage < 1.0 or linkedin_coverage < 1.0):
        # Partial role/profile coverage cannot reach 1.0.
        coverage_avg = (role_coverage + linkedin_coverage) / 2.0
        raw_total = min(raw_total, 0.85 + 0.10 * coverage_avg)
    if not intelligence.company_overview and not intelligence.target_audience_icp:
        raw_total = min(raw_total, 0.35)
    if hallucinations_stripped >= 2 and not has_grounded_linkedin and not has_grounded_emails:
        raw_total = min(raw_total, 0.30)

    total = round(min(1.0, max(0.0, raw_total)), 3)
    return ConfidenceBreakdown(
        completeness=round(completeness, 3),
        source_reliability=round(source_reliability, 3),
        verification_quality=round(verification_quality, 3),
        hallucination_penalty=round(penalty, 3),
        total=total,
    )
