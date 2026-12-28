"""CLI entry point implementation for LeadScope — Autonomous Company Intelligence Agent."""

import argparse
import asyncio
import json
import os
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from backend.app.core.config import get_settings
from backend.app.core.exceptions import ConfigurationError, DomainValidationError
from backend.app.core.logging import configure_logging, get_logger
from backend.app.crawler.playwright_crawler import DomainCrawlResult, PlaywrightCrawler
from backend.app.database.repository import ResearchRepository
from backend.app.database.session import init_db
from backend.app.intelligence.llm_client import create_llm_client
from backend.app.intelligence.service import run_research_job
from backend.app.processing.pipeline import PreprocessingBatchResult, preprocess_crawl_result
from backend.app.schemas.common import DomainStatus, JobStatus, StructuredError
from backend.app.schemas.job import ResearchJob, ResearchResult
from backend.app.services.export_service import export_job_csv
from backend.app.utils.domain import validate_domain

logger = get_logger(__name__)

DEFAULT_CRAWL_OUTPUT = "outputs/crawl_results.json"
DEFAULT_PREPROCESS_OUTPUT = "outputs/preprocess_results.json"
DEFAULT_RESEARCH_OUTPUT = "outputs/output.json"


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="leadscope",
        description="LeadScope — Autonomous Company Intelligence Agent CLI",
    )
    parser.add_argument(
        "--domains",
        nargs="+",
        metavar="DOMAIN",
        help="One or more company domains to research (e.g. postman.com supabase.com vapi.ai).",
    )
    parser.add_argument(
        "--crawl-only",
        action="store_true",
        help="Run Phase 2 Playwright discovery and crawling without LLM extraction.",
    )
    parser.add_argument(
        "--preprocess",
        action="store_true",
        help="Run Phase 2 crawling + Phase 3 content preprocessing without LLM extraction.",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="Override MAX_PAGES_PER_DOMAIN for this run.",
    )
    parser.add_argument(
        "--max-depth",
        type=int,
        default=None,
        help="Override MAX_CRAWL_DEPTH for this run.",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=None,
        help="Override MAX_INPUT_TOKENS budget for --preprocess.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help=(
            f"Optional destination path for JSON export "
            f"(defaults to {DEFAULT_CRAWL_OUTPUT} in --crawl-only)."
        ),
    )
    parser.add_argument(
        "--csv",
        default=None,
        help="Optional destination path for formula-safe CSV export.",
    )
    parser.add_argument(
        "--import-json",
        default=None,
        help="Import a generated ResearchJob JSON file into SQLite for dashboard inspection.",
    )
    parser.add_argument(
        "--init-db",
        action="store_true",
        help="Initialize the SQLite database and exit.",
    )
    return parser


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write JSON atomically via a temporary file in the target directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload, indent=2)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _serialize_crawl_result(res: DomainCrawlResult) -> dict[str, Any]:
    """Convert DomainCrawlResult to a structured JSON-serializable summary."""
    all_discovered = res.all_discovered_pages or res.discovered_pages
    succeeded_count = sum(1 for p in res.crawled_pages if p.success)
    failed_count = len(res.crawled_pages) - succeeded_count

    return {
        "domain": res.domain,
        "homepage_success": res.homepage_success,
        "robots_found": res.robots_found,
        "skipped_by_robots": res.skipped_by_robots,
        "retry_count": res.retry_count,
        "elapsed_ms": res.elapsed_ms,
        "all_discovered_count": len(all_discovered),
        "selected_count": len(res.discovered_pages),
        "crawled_count": len(res.crawled_pages),
        "succeeded_count": succeeded_count,
        "failed_count": failed_count,
        "error": res.error.model_dump(mode="json") if res.error else None,
        "all_discovered_urls": [
            {
                "url": str(p.url),
                "category": p.category.value,
                "priority_score": p.priority_score,
                "discovered_from": p.discovered_from,
            }
            for p in all_discovered
        ],
        "selected_urls": [
            {
                "url": str(p.url),
                "category": p.category.value,
                "priority_score": p.priority_score,
                "discovered_from": p.discovered_from,
            }
            for p in res.discovered_pages
        ],
        "crawled_pages": [
            {
                "url": str(p.url),
                "final_url": str(p.final_url) if p.final_url else None,
                "category": p.category.value,
                "status_code": p.status_code,
                "success": p.success,
                "title": p.title,
                "visible_text_char_count": len(p.visible_text or ""),
                "retry_count": p.retry_count,
                "mailto_links": p.mailto_links,
                "linkedin_links": p.linkedin_links,
                "error_reason": p.error_reason,
                "elapsed_ms": p.elapsed_ms,
            }
            for p in res.crawled_pages
        ],
    }


def _validate_domains_independently(
    raw_domains: Sequence[str],
) -> tuple[list[str], list[DomainCrawlResult]]:
    """Validate each domain independently; return (valid_domains, invalid_results)."""
    seen: set[str] = set()
    valid: list[str] = []
    invalid_results: list[DomainCrawlResult] = []

    for raw in raw_domains:
        try:
            normalized = validate_domain(raw)
        except DomainValidationError as exc:
            logger.error(
                "Domain validation failed",
                extra={"raw_domain": raw, "error": exc.message},
            )
            invalid_results.append(
                DomainCrawlResult(
                    domain=raw,
                    homepage_success=False,
                    error=StructuredError(
                        error_code=exc.error_code,
                        message=exc.message,
                        stage="validation",
                        domain=raw,
                        retryable=False,
                    ),
                )
            )
            continue

        if normalized not in seen:
            seen.add(normalized)
            valid.append(normalized)

    return valid, invalid_results


async def _run_crawl_only(
    valid_domains: list[str],
    invalid_results: list[DomainCrawlResult],
    *,
    output_path: Path,
    max_pages: int | None,
    max_depth: int | None,
) -> list[DomainCrawlResult]:
    settings = get_settings()
    completed: list[DomainCrawlResult] = list(invalid_results)
    total_count = len(valid_domains) + len(invalid_results)

    def _build_payload() -> dict[str, Any]:
        return {
            "mode": "crawl_only",
            "total_domains": total_count,
            "completed_domains": len(completed),
            "domains": [_serialize_crawl_result(r) for r in completed],
        }

    # Persist any invalid domain errors immediately before starting browser work.
    _atomic_write_json(output_path, _build_payload())
    for idx, inv in enumerate(invalid_results, start=1):
        err_msg = inv.error.message if inv.error else "invalid"
        print(
            f"[{idx}/{total_count}] {inv.domain}: validation failed ({err_msg})",
            file=sys.stderr,
        )

    if not valid_domains:
        return completed

    def _on_complete(res: DomainCrawlResult) -> None:
        completed.append(res)
        _atomic_write_json(output_path, _build_payload())
        succeeded = sum(1 for p in res.crawled_pages if p.success)
        status_label = "ok" if res.homepage_success else "failed"
        print(
            f"[{len(completed)}/{total_count}] {res.domain}: {status_label} "
            f"({succeeded}/{len(res.crawled_pages)} pages, {res.elapsed_ms} ms)",
            file=sys.stderr,
        )

    async with PlaywrightCrawler(settings) as crawler:
        await crawler.crawl_domains(
            valid_domains,
            max_pages_per_domain=max_pages,
            max_depth=max_depth,
            on_domain_complete=_on_complete,
        )

    return completed


def main(argv: Sequence[str] | None = None) -> int:
    """Run the LeadScope CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)

    if args.init_db:
        engine = init_db(settings.DATABASE_URL)
        engine.dispose()
        print("SQLite database initialized successfully.")
        return 0

    if args.import_json:
        src_path = Path(args.import_json)
        if not src_path.exists():
            print(f"File not found: {src_path}", file=sys.stderr)
            return 1
        try:
            imported_job = ResearchJob.model_validate_json(src_path.read_bytes())
        except (OSError, ValueError):
            print("Cannot read a valid ResearchJob archive.", file=sys.stderr)
            return 1
        domains = [record.domain for record in imported_job.results]
        if (
            not domains
            or sorted(domains) != sorted(imported_job.domains)
            or len(domains) != len(set(domains))
        ):
            print("Expected exactly one result per archived domain.", file=sys.stderr)
            return 1
        if imported_job.status in {JobStatus.RUNNING, JobStatus.QUEUED, JobStatus.PENDING}:
            print("Only finalized jobs can be imported.", file=sys.stderr)
            return 1
        engine = init_db(settings.DATABASE_URL)
        try:
            repo = ResearchRepository(engine)
            existing = repo.get_job(imported_job.job_id)
            if existing is not None:
                print("Job ID already exists. No records changed.", file=sys.stderr)
                return 1
            repo.create_job(
                job_id=imported_job.job_id,
                domains=imported_job.domains,
                max_pages_per_domain=settings.MAX_PAGES_PER_DOMAIN,
                enable_external_search=settings.has_tavily_key,
            )
            for res in imported_job.results:
                annotated = res.model_copy(
                    update={
                        "warnings": [
                            *res.warnings,
                            "Imported from saved JSON archive (not a live session run).",
                        ]
                    }
                )
                repo.upsert_domain_result(imported_job.job_id, annotated)
            repo.finalize_job(imported_job.job_id, imported_job.status, error=imported_job.error)
            print(
                f"Imported job {imported_job.job_id} "
                f"({len(imported_job.results)} domains) into the dashboard database."
            )
            return 0
        finally:
            engine.dispose()

    if not args.domains:
        parser.print_help()
        return 0

    if args.max_tokens is not None and args.max_tokens <= 0:
        print("Error: --max-tokens must be greater than 0.", file=sys.stderr)
        return 2

    valid_domains, invalid_results = _validate_domains_independently(args.domains)

    if not valid_domains and not args.crawl_only:
        first_err = (
            invalid_results[0].error.message
            if invalid_results and invalid_results[0].error
            else "Invalid domain."
        )
        print(f"Error: {first_err}", file=sys.stderr)
        return 2

    engine = init_db(settings.DATABASE_URL)
    engine.dispose()

    if args.crawl_only or args.preprocess:
        mode = "preprocess" if args.preprocess else "crawl_only"
        default_out = DEFAULT_PREPROCESS_OUTPUT if args.preprocess else DEFAULT_CRAWL_OUTPUT
        output_path = Path(args.output or default_out)
        results = asyncio.run(
            _run_crawl_only(
                valid_domains,
                invalid_results,
                output_path=output_path,
                max_pages=args.max_pages,
                max_depth=args.max_depth,
            )
        )
        if args.preprocess:
            domain_payloads: list[dict[str, Any]] = []
            for r in results:
                prep: PreprocessingBatchResult = preprocess_crawl_result(
                    r,
                    settings=settings,
                    max_input_tokens=args.max_tokens,
                )
                domain_payloads.append(
                    {
                        "domain": r.domain,
                        "homepage_success": r.homepage_success,
                        "elapsed_ms": r.elapsed_ms,
                        "error": r.error.model_dump(mode="json") if r.error else None,
                        "raw_html_chars": prep.raw_html_chars,
                        "cleaned_chars": prep.cleaned_chars,
                        "reduction_pct": prep.reduction_pct,
                        "total_estimated_tokens": prep.total_estimated_tokens,
                        "formatted_context_tokens": prep.formatted_context_tokens,
                        "token_budget": prep.token_budget,
                        "token_count_method": prep.token_count_method,
                        "token_count_approximate": prep.token_count_approximate,
                        "budget_truncated": prep.budget_truncated,
                        "extracted_emails": prep.extracted_emails,
                        "extracted_linkedin_profile_urls": prep.extracted_linkedin_profile_urls,
                        "extracted_linkedin_company_urls": prep.extracted_linkedin_company_urls,
                        "extracted_linkedin_urls": prep.extracted_linkedin_urls,
                        "evidence_count": len(prep.evidence),
                        "documents": [
                            {
                                "url": str(d.url),
                                "category": d.category.value,
                                "relevance_score": d.relevance_score,
                                "raw_html_chars": d.raw_html_chars,
                                "char_count": d.char_count,
                                "reduction_pct": d.reduction_pct,
                                "estimated_tokens": d.estimated_tokens,
                                "truncated": d.truncated,
                                "untrusted_source": d.untrusted_source,
                                "preview": d.cleaned_text[:300],
                            }
                            for d in prep.documents
                        ],
                    }
                )
            payload: dict[str, Any] = {
                "mode": mode,
                "total_domains": len(results),
                "completed_domains": len(results),
                "output_path": str(output_path),
                "domains": domain_payloads,
            }
        else:
            payload = {
                "mode": mode,
                "total_domains": len(results),
                "completed_domains": len(results),
                "output_path": str(output_path),
                "domains": [_serialize_crawl_result(r) for r in results],
            }
        _atomic_write_json(output_path, payload)
        print(json.dumps(payload, indent=2))
        if not valid_domains:
            return 2
        return 0 if any(r.homepage_success for r in results) else 1

    # Phase 4 end-to-end research pipeline (Crawl -> Preprocess -> LLM Extraction).
    try:
        llm_client = create_llm_client(settings)
    except ConfigurationError as exc:
        logger.warning(exc.message, extra={"error_code": exc.error_code})
        print(
            json.dumps(
                {
                    "status": "error",
                    "error_code": exc.error_code,
                    "message": exc.message,
                    "validated_domains": valid_domains,
                    "invalid_domains": [
                        r.error.model_dump(mode="json") for r in invalid_results if r.error
                    ],
                },
                indent=2,
            )
        )
        return 1

    output_path = Path(args.output or DEFAULT_RESEARCH_OUTPUT)
    invalid_research_results = [
        ResearchResult(
            domain=r.domain,
            status=DomainStatus.FAILED,
            error=r.error,
        )
        for r in invalid_results
    ]
    total_domains = len(valid_domains) + len(invalid_research_results)

    def _on_research_progress(job: ResearchJob) -> None:
        _atomic_write_json(output_path, job.model_dump(mode="json"))
        latest = job.results[-1] if job.results else None
        if latest is not None:
            print(
                f"[{len(job.results)}/{total_domains}] {latest.domain}: {latest.status.value} "
                f"(tokens={latest.token_usage.total_tokens})",
                file=sys.stderr,
            )

    job = asyncio.run(
        run_research_job(
            valid_domains,
            invalid_research_results,
            settings=settings,
            llm_client=llm_client,
            max_pages=args.max_pages,
            max_depth=args.max_depth,
            max_input_tokens=args.max_tokens,
            on_result_complete=_on_research_progress,
        )
    )
    final_payload = job.model_dump(mode="json")
    _atomic_write_json(output_path, final_payload)
    if args.csv:
        csv_path = Path(args.csv)
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        # Build CSV via the shared export_service using an in-memory SQLite-free adapter.
        from backend.app.database.models import CompanyResultRecord, ResearchJobRecord

        job_rec = ResearchJobRecord(
            id=job.job_id,
            status=job.status.value,
            domains_json=json.dumps(job.domains),
            total_domains=len(job.domains),
            completed_domains=len(job.results),
            token_usage_json=job.total_token_usage.model_dump_json(),
            error_json=job.error.model_dump_json() if job.error else None,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )
        res_recs = [
            CompanyResultRecord(
                job_id=job.job_id,
                domain=r.domain,
                status=r.status.value,
                result_json=r.model_dump_json(),
                error_json=r.error.model_dump_json() if r.error else None,
            )
            for r in job.results
        ]
        csv_bytes = export_job_csv(job_rec, res_recs)
        csv_path.write_bytes(csv_bytes)
    print(json.dumps(final_payload, indent=2))
    return 0 if job.status in (JobStatus.COMPLETED, JobStatus.PARTIAL_FAILURE) else 1
