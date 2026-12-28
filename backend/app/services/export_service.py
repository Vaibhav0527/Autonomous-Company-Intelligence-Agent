"""JSON and formula-safe CSV export builders for persisted research jobs."""

import csv
import io
import json
from datetime import UTC, datetime
from typing import Any

from backend.app.database.models import CompanyResultRecord, ResearchJobRecord
from backend.app.schemas.common import StructuredError, TokenUsage
from backend.app.schemas.job import ResearchResult

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize spreadsheet formula injection while preserving readable text."""
    text = "" if value is None else str(value)
    if text and text[0] in _CSV_FORMULA_PREFIXES:
        return f"'{text}"
    return text


def _hydrate_result(rec: CompanyResultRecord) -> ResearchResult:
    if rec.result_json:
        return ResearchResult.model_validate_json(rec.result_json)
    return ResearchResult(
        domain=rec.domain,
        status=rec.status,  # type: ignore[arg-type]
        pages_discovered=rec.pages_discovered,
        pages_crawled=rec.pages_crawled,
        pages_visited=rec.pages_visited,
        duration_ms=rec.duration_ms,
        token_usage=(
            TokenUsage.model_validate_json(rec.token_usage_json)
            if rec.token_usage_json
            else TokenUsage()
        ),
        error=(
            StructuredError.model_validate_json(rec.error_json)
            if rec.error_json
            else None
        ),
        started_at=rec.started_at,
        completed_at=rec.completed_at,
    )


def build_export_filename(job_id: str, ext: str) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    safe_id = "".join(ch for ch in job_id if ch.isalnum() or ch in ("-", "_"))[:36]
    return f"leadscope_{safe_id}_{stamp}.{ext}"


def export_job_json(job: ResearchJobRecord, records: list[CompanyResultRecord]) -> bytes:
    """Serialize full structured research job + source evidence as UTF-8 JSON bytes."""
    payload = {
        "job_id": job.id,
        "status": job.status,
        "domains": json.loads(job.domains_json),
        "total_domains": job.total_domains,
        "completed_domains": job.completed_domains,
        "total_token_usage": (
            json.loads(job.token_usage_json) if job.token_usage_json else {}
        ),
        "error": json.loads(job.error_json) if job.error_json else None,
        "created_at": job.created_at.isoformat(),
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "updated_at": job.updated_at.isoformat(),
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        "results": [_hydrate_result(r).model_dump(mode="json") for r in records],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")


def export_job_csv(job: ResearchJobRecord, records: list[CompanyResultRecord]) -> bytes:
    """Serialize flattened company intelligence rows as formula-safe UTF-8 CSV."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "job_id",
            "domain",
            "status",
            "company_name",
            "company_overview",
            "target_audience_icp",
            "public_emails",
            "leadership_members",
            "linkedin_profiles",
            "source_urls",
            "confidence_score",
            "extraction_status",
            "pages_discovered",
            "pages_crawled",
            "pages_visited",
            "duration_ms",
            "total_tokens",
            "estimated_cost_usd",
            "error_code",
            "error_message",
        ]
    )
    for rec in records:
        res = _hydrate_result(rec)
        intel = res.intelligence
        emails = "; ".join(intel.contact_info.emails) if (intel and intel.contact_info) else ""
        leaders = (
            " | ".join(
                f"{m.name}" + (f" ({m.role})" if m.role else "")
                for m in intel.leadership
            )
            if (intel and intel.leadership)
            else ""
        )
        linkedins = (
            "; ".join(str(m.linkedin_url) for m in intel.leadership if m.linkedin_url)
            if (intel and intel.leadership)
            else ""
        )
        source_urls = (
            "; ".join(dict.fromkeys(str(s.url) for s in intel.sources))
            if (intel and intel.sources)
            else ""
        )
        row = [
            job.id,
            res.domain,
            res.status.value,
            intel.company_name if intel else "",
            intel.company_overview if intel else "",
            intel.target_audience_icp if intel else "",
            emails,
            leaders,
            linkedins,
            source_urls,
            intel.confidence_score if intel else 0.0,
            intel.extraction_status if intel else "unavailable",
            res.pages_discovered,
            res.pages_crawled,
            res.pages_visited,
            res.duration_ms,
            res.token_usage.total_tokens,
            res.token_usage.estimated_cost_usd
            if res.token_usage.estimated_cost_usd is not None
            else "",
            res.error.error_code if res.error else "",
            res.error.message if res.error else "",
        ]
        writer.writerow([sanitize_csv_cell(col) for col in row])
    return output.getvalue().encode("utf-8")
