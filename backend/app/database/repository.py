"""Transaction-safe SQLite repository for research jobs, results, events, and analytics."""

import json
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, desc, func, select

from backend.app.database.models import (
    AgentEventRecord,
    CompanyEmailRecord,
    CompanyResultRecord,
    LeadershipMemberRecord,
    ResearchJobRecord,
    SourceEvidenceRecord,
)
from backend.app.database.session import get_session_factory
from backend.app.intelligence.llm_client import estimate_cost_usd_exact
from backend.app.schemas.common import DomainStatus, JobStatus, StructuredError, TokenUsage
from backend.app.schemas.job import ResearchResult


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _compute_warnings(result: ResearchResult) -> list[str]:
    warnings: list[str] = list(result.warnings)
    if result.error is not None:
        warnings.append(f"{result.error.error_code}: {result.error.message}")
    intel = result.intelligence
    if intel is None:
        warnings.append("No structured intelligence extracted.")
        return list(dict.fromkeys(warnings))
    if intel.extraction_status == "incomplete":
        warnings.append("Partial extraction: some target fields could not be verified.")
    if not intel.leadership:
        warnings.append("No verified leadership members found.")
    elif any(m.linkedin_url is None for m in intel.leadership):
        warnings.append("One or more leadership members are missing LinkedIn profiles.")
    if intel.contact_info is None or not intel.contact_info.emails:
        warnings.append("No public contact emails verified.")
    return list(dict.fromkeys(warnings))


class ResearchRepository:
    """Thread/task-isolated repository using short-lived SQLAlchemy sessions."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._session_factory = get_session_factory(engine)

    def create_job(
        self,
        *,
        job_id: str,
        domains: list[str],
        max_pages_per_domain: int,
        enable_external_search: bool,
        invalid_results: list[ResearchResult] | None = None,
    ) -> ResearchJobRecord:
        now = datetime.now(UTC)
        with self._session_factory() as session:
            with session.begin():
                job = ResearchJobRecord(
                    id=job_id,
                    status=JobStatus.QUEUED.value,
                    domains_json=json.dumps(domains),
                    total_domains=len(domains),
                    completed_domains=0,
                    max_pages_per_domain=max_pages_per_domain,
                    enable_external_search=enable_external_search,
                    token_usage_json=TokenUsage(estimated_search_cost_usd=0.0).model_dump_json(),
                    created_at=now,
                    updated_at=now,
                )
                session.add(job)
                invalid_by_domain = {r.domain: r for r in (invalid_results or [])}
                for dom in domains:
                    if dom in invalid_by_domain:
                        res = invalid_by_domain[dom]
                        rec = CompanyResultRecord(
                            job_id=job_id,
                            domain=dom,
                            status=DomainStatus.FAILED.value,
                            result_json=res.model_dump_json(),
                            error_json=res.error.model_dump_json() if res.error else None,
                            warnings_json=json.dumps(_compute_warnings(res)),
                            created_at=now,
                            updated_at=now,
                            completed_at=now,
                        )
                        job.completed_domains += 1
                    else:
                        rec = CompanyResultRecord(
                            job_id=job_id,
                            domain=dom,
                            status=DomainStatus.PENDING.value,
                            created_at=now,
                            updated_at=now,
                        )
                    session.add(rec)
            session.refresh(job)
            return job

    def mark_job_running(self, job_id: str) -> None:
        now = datetime.now(UTC)
        with self._session_factory() as session, session.begin():
            job = session.get(ResearchJobRecord, job_id)
            if job is None:
                return
            job.status = JobStatus.RUNNING.value
            job.started_at = job.started_at or now
            job.updated_at = now

    def mark_domain_started(self, job_id: str, domain: str) -> None:
        now = datetime.now(UTC)
        with self._session_factory() as session, session.begin():
            stmt = select(CompanyResultRecord).where(
                CompanyResultRecord.job_id == job_id,
                CompanyResultRecord.domain == domain,
            )
            rec = session.scalar(stmt)
            if rec is None:
                return
            rec.status = DomainStatus.CRAWLING.value
            rec.started_at = rec.started_at or now
            rec.updated_at = now

    def upsert_domain_result(
        self,
        job_id: str,
        result: ResearchResult,
        *,
        confidence_breakdown: dict[str, float] | None = None,
        crawled_pages_meta: list[dict[str, Any]] | None = None,
    ) -> int:
        """Persist a completed or failed domain result and update job aggregates."""
        now = datetime.now(UTC)
        with self._session_factory() as session, session.begin():
            stmt = select(CompanyResultRecord).where(
                CompanyResultRecord.job_id == job_id,
                CompanyResultRecord.domain == result.domain,
            )
            rec = session.scalar(stmt)
            if rec is None:
                rec = CompanyResultRecord(
                    job_id=job_id,
                    domain=result.domain,
                    created_at=now,
                )
                session.add(rec)
                session.flush()

            intel = result.intelligence
            rec.status = result.status.value
            rec.company_name = intel.company_name if intel else None
            rec.company_overview = intel.company_overview if intel else None
            rec.target_audience_icp = intel.target_audience_icp if intel else None
            rec.confidence_score = intel.confidence_score if intel else 0.0
            rec.confidence_breakdown_json = (
                json.dumps(confidence_breakdown) if confidence_breakdown else None
            )
            rec.extraction_status = intel.extraction_status if intel else "unavailable"
            rec.pages_discovered = result.pages_discovered
            rec.pages_crawled = result.pages_crawled
            rec.pages_visited = result.pages_visited
            rec.duration_ms = result.duration_ms
            rec.crawled_pages_meta_json = (
                json.dumps(crawled_pages_meta) if crawled_pages_meta is not None else None
            )
            rec.execution_trace_json = json.dumps(result.execution_trace)
            cumulative_usage = result.token_usage
            if rec.attempt_number > 1 and rec.token_usage_json:
                prior_usage = TokenUsage.model_validate_json(rec.token_usage_json)
                cumulative_usage = _aggregate_token_usages([prior_usage, result.token_usage])
            rec.token_usage_json = cumulative_usage.model_dump_json()
            rec.warnings_json = json.dumps(_compute_warnings(result))
            persisted_result = (
                result.model_copy(update={"token_usage": cumulative_usage})
                if cumulative_usage is not result.token_usage
                else result
            )
            rec.result_json = persisted_result.model_dump_json()
            rec.error_json = result.error.model_dump_json() if result.error else None
            rec.started_at = result.started_at or rec.started_at or now
            rec.updated_at = now
            rec.completed_at = result.completed_at or now

            # Refresh normalized child rows cleanly.
            rec.emails.clear()
            rec.leadership.clear()
            rec.sources.clear()
            session.flush()

            if intel is not None:
                if intel.contact_info and intel.contact_info.emails:
                    for email in intel.contact_info.emails:
                        rec.emails.append(CompanyEmailRecord(email=email))
                if intel.leadership:
                    for member in intel.leadership:
                        rec.leadership.append(
                            LeadershipMemberRecord(
                                name=member.name,
                                role=member.role,
                                linkedin_url=(
                                    str(member.linkedin_url) if member.linkedin_url else None
                                ),
                                source_url=str(member.source_url) if member.source_url else None,
                            )
                        )
                for src in intel.sources:
                    rec.sources.append(
                        SourceEvidenceRecord(
                            url=str(src.url),
                            page_category=src.page_category.value,
                            field_name=src.field_name,
                            excerpt=src.excerpt,
                            source_type=src.source_type,
                        )
                    )

            # Update job completed_domains and aggregate token usage.
            job = session.get(ResearchJobRecord, job_id)
            if job is not None:
                all_results = session.scalars(
                    select(CompanyResultRecord).where(CompanyResultRecord.job_id == job_id)
                ).all()
                job.completed_domains = sum(
                    1
                    for r in all_results
                    if r.status in {DomainStatus.COMPLETED.value, DomainStatus.FAILED.value}
                )
                job.token_usage_json = _aggregate_record_tokens(all_results).model_dump_json()
                job.updated_at = now
            return rec.id

    def finalize_job(
        self,
        job_id: str,
        status: JobStatus,
        *,
        error: StructuredError | None = None,
    ) -> None:
        now = datetime.now(UTC)
        with self._session_factory() as session, session.begin():
            job = session.get(ResearchJobRecord, job_id)
            if job is None:
                return
            all_results = session.scalars(
                select(CompanyResultRecord).where(CompanyResultRecord.job_id == job_id)
            ).all()
            job.status = status.value
            job.completed_domains = sum(
                1
                for r in all_results
                if r.status in {DomainStatus.COMPLETED.value, DomainStatus.FAILED.value}
            )
            job.token_usage_json = _aggregate_record_tokens(all_results).model_dump_json()
            if error is not None:
                job.error_json = error.model_dump_json()
            job.updated_at = now
            job.completed_at = now

    def recover_interrupted_jobs(self) -> int:
        """Mark active jobs left in queued/running state from a prior process as interrupted."""
        now = datetime.now(UTC)
        recovered = 0
        err = StructuredError(
            error_code="JOB_INTERRUPTED",
            message="Application restarted while research job was active.",
            stage="job",
            retryable=True,
        )
        with self._session_factory() as session, session.begin():
            active_jobs = session.scalars(
                select(ResearchJobRecord).where(
                    ResearchJobRecord.status.in_(
                        [JobStatus.QUEUED.value, JobStatus.RUNNING.value, JobStatus.PENDING.value]
                    )
                )
            ).all()
            for job in active_jobs:
                job.status = JobStatus.INTERRUPTED.value
                job.error_json = err.model_dump_json()
                job.updated_at = now
                job.completed_at = now
                results = session.scalars(
                    select(CompanyResultRecord).where(CompanyResultRecord.job_id == job.id)
                ).all()
                for res in results:
                    if res.status not in {
                        DomainStatus.COMPLETED.value,
                        DomainStatus.FAILED.value,
                    }:
                        res.status = DomainStatus.FAILED.value
                        res.error_json = err.model_dump_json()
                        res.updated_at = now
                        res.completed_at = now
                recovered += 1
        return recovered

    def prepare_retry(
        self,
        job_id: str,
        retry_domains: list[str],
    ) -> tuple[ResearchJobRecord, int, int]:
        """Atomically reset failed domains for retry while preserving completed domains."""
        now = datetime.now(UTC)
        retry_set = set(retry_domains)
        with self._session_factory() as session:
            with session.begin():
                job = session.get(ResearchJobRecord, job_id)
                if job is None:
                    raise ValueError(f"Job {job_id} not found")
                if job.status in {JobStatus.QUEUED.value, JobStatus.RUNNING.value}:
                    raise ValueError(f"Job {job_id} is already active")

                job.current_attempt += 1
                job.retry_count += 1
                job.status = JobStatus.QUEUED.value
                job.error_json = None
                job.completed_at = None
                job.updated_at = now

                records = session.scalars(
                    select(CompanyResultRecord).where(CompanyResultRecord.job_id == job_id)
                ).all()
                preserved_completed = 0
                for rec in records:
                    if rec.status == DomainStatus.COMPLETED.value:
                        preserved_completed += 1
                    elif rec.domain in retry_set:
                        rec.status = DomainStatus.PENDING.value
                        rec.company_name = None
                        rec.company_overview = None
                        rec.target_audience_icp = None
                        rec.confidence_score = 0.0
                        rec.confidence_breakdown_json = None
                        rec.extraction_status = "unavailable"
                        rec.pages_discovered = 0
                        rec.pages_crawled = 0
                        rec.pages_visited = 0
                        rec.duration_ms = 0
                        rec.crawled_pages_meta_json = None
                        rec.execution_trace_json = None
                        rec.result_json = None
                        rec.error_json = None
                        rec.started_at = None
                        rec.completed_at = None
                        rec.warnings_json = None
                        rec.emails.clear()
                        rec.leadership.clear()
                        rec.sources.clear()
                        rec.attempt_number = job.current_attempt
                        rec.updated_at = now

                job.completed_domains = preserved_completed
            session.refresh(job)
            return job, preserved_completed, job.current_attempt

    def append_event(
        self,
        *,
        job_id: str,
        stage: str,
        message: str,
        attempt_number: int = 1,
        domain: str | None = None,
        pages_visited: int = 0,
        completed_domains: int = 0,
        total_domains: int = 0,
    ) -> AgentEventRecord:
        now = datetime.now(UTC)
        with self._session_factory() as session:
            with session.begin():
                ev = AgentEventRecord(
                    job_id=job_id,
                    attempt_number=attempt_number,
                    domain=domain,
                    stage=stage,
                    message=message,
                    pages_visited=pages_visited,
                    completed_domains=completed_domains,
                    total_domains=total_domains,
                    timestamp=now,
                )
                session.add(ev)
            session.refresh(ev)
            return ev

    def get_events_since(self, job_id: str, after_event_id: int = 0) -> list[AgentEventRecord]:
        with self._session_factory() as session:
            stmt = (
                select(AgentEventRecord)
                .where(
                    AgentEventRecord.job_id == job_id,
                    AgentEventRecord.id > after_event_id,
                )
                .order_by(AgentEventRecord.id.asc())
            )
            return list(session.scalars(stmt).all())

    def get_job(self, job_id: str) -> ResearchJobRecord | None:
        with self._session_factory() as session:
            return session.get(ResearchJobRecord, job_id)

    def get_job_results(self, job_id: str) -> list[CompanyResultRecord]:
        with self._session_factory() as session:
            stmt = (
                select(CompanyResultRecord)
                .where(CompanyResultRecord.job_id == job_id)
                .order_by(CompanyResultRecord.id.asc())
            )
            return list(session.scalars(stmt).all())

    def get_company_result(self, result_id: int) -> CompanyResultRecord | None:
        with self._session_factory() as session:
            rec = session.get(CompanyResultRecord, result_id)
            if rec is not None:
                # Eagerly load child relationships before session closes.
                _ = list(rec.emails)
                _ = list(rec.leadership)
                _ = list(rec.sources)
            return rec

    def find_duplicate_active_job(self, normalized_domains: list[str]) -> ResearchJobRecord | None:
        target = json.dumps(normalized_domains)
        with self._session_factory() as session:
            stmt = select(ResearchJobRecord).where(
                ResearchJobRecord.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]),
                ResearchJobRecord.domains_json == target,
            )
            return session.scalar(stmt)

    def count_active_jobs(self) -> int:
        with self._session_factory() as session:
            stmt = select(func.count(ResearchJobRecord.id)).where(
                ResearchJobRecord.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value])
            )
            return int(session.scalar(stmt) or 0)

    def list_jobs(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
        domain: str | None = None,
        status: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        sort_by: str = "created_at",
        sort_order: str = "desc",
    ) -> tuple[list[ResearchJobRecord], int]:
        with self._session_factory() as session:
            stmt = select(ResearchJobRecord)
            if status:
                stmt = stmt.where(ResearchJobRecord.status == status)
            if domain:
                stmt = stmt.where(ResearchJobRecord.domains_json.contains(domain.strip().lower()))
            if date_from:
                stmt = stmt.where(ResearchJobRecord.created_at >= _ensure_utc(date_from))
            if date_to:
                stmt = stmt.where(ResearchJobRecord.created_at <= _ensure_utc(date_to))

            count_stmt = select(func.count()).select_from(stmt.subquery())
            total = int(session.scalar(count_stmt) or 0)

            sort_col = (
                ResearchJobRecord.updated_at
                if sort_by == "updated_at"
                else (
                    ResearchJobRecord.status
                    if sort_by == "status"
                    else ResearchJobRecord.created_at
                )
            )
            stmt = stmt.order_by(desc(sort_col) if sort_order == "desc" else sort_col.asc())
            stmt = stmt.offset((page - 1) * page_size).limit(page_size)
            items = list(session.scalars(stmt).all())
            return items, total

    def compute_analytics(
        self,
        *,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            job_stmt = select(ResearchJobRecord)
            res_stmt = select(CompanyResultRecord)
            if date_from:
                df = _ensure_utc(date_from)
                job_stmt = job_stmt.where(ResearchJobRecord.created_at >= df)
                res_stmt = res_stmt.where(CompanyResultRecord.created_at >= df)
            if date_to:
                dt = _ensure_utc(date_to)
                job_stmt = job_stmt.where(ResearchJobRecord.created_at <= dt)
                res_stmt = res_stmt.where(CompanyResultRecord.created_at <= dt)

            jobs = list(session.scalars(job_stmt).all())
            results = list(session.scalars(res_stmt).all())

        total_jobs = len(jobs)
        total_companies = len(results)
        successful_domains = sum(1 for r in results if r.status == DomainStatus.COMPLETED.value)
        cancelled_domains = 0
        failed_domains = 0
        partial_enrichment_domains = 0
        for r in results:
            if r.status == DomainStatus.COMPLETED.value:
                if r.extraction_status == "incomplete" or (
                    r.warnings_json and "timed out" in r.warnings_json.lower()
                ):
                    partial_enrichment_domains += 1
            elif r.status == DomainStatus.FAILED.value:
                is_cancelled = False
                if r.error_json:
                    err_obj = json.loads(r.error_json)
                    if err_obj.get("error_code") == "JOB_CANCELLED":
                        is_cancelled = True
                if is_cancelled:
                    cancelled_domains += 1
                else:
                    failed_domains += 1

        interrupted_jobs = sum(1 for j in jobs if j.status == JobStatus.INTERRUPTED.value)
        retried_executions = sum(j.retry_count for j in jobs)
        finished = successful_domains + failed_domains
        success_rate = round(successful_domains / finished, 4) if finished > 0 else 0.0

        completed_results = [r for r in results if r.status == DomainStatus.COMPLETED.value]
        avg_confidence = (
            round(sum(r.confidence_score for r in completed_results) / len(completed_results), 4)
            if completed_results
            else 0.0
        )
        avg_duration_ms = (
            round(sum(r.duration_ms for r in results) / len(results), 2) if results else 0.0
        )
        total_pages_crawled = sum(r.pages_crawled for r in results)

        usages: list[TokenUsage] = []
        daily_counts: dict[str, dict[str, int]] = defaultdict(lambda: {"jobs": 0, "companies": 0})
        provider_models: dict[str, dict[str, Any]] = {}

        for job in jobs:
            day_key = _ensure_utc(job.created_at).strftime("%Y-%m-%d")  # type: ignore[union-attr]
            daily_counts[day_key]["jobs"] += 1

        for r in results:
            day_key = _ensure_utc(r.created_at).strftime("%Y-%m-%d")  # type: ignore[union-attr]
            daily_counts[day_key]["companies"] += 1
            if r.token_usage_json:
                tu = TokenUsage.model_validate_json(r.token_usage_json)
                usages.append(tu)
                if tu.provider or tu.model:
                    pm_key = f"{tu.provider or 'unknown'}:{tu.model or 'unknown'}"
                    entry = provider_models.setdefault(
                        pm_key,
                        {
                            "provider": tu.provider,
                            "model": tu.model,
                            "requests": 0,
                            "total_tokens": 0,
                        },
                    )
                    entry["requests"] += tu.llm_requests
                    entry["total_tokens"] += tu.total_tokens

        agg = _aggregate_token_usages(usages)
        daily_activity = [
            {"date": day, "jobs": vals["jobs"], "companies": vals["companies"]}
            for day, vals in sorted(daily_counts.items())
        ]

        return {
            "total_jobs": total_jobs,
            "total_companies": total_companies,
            "successful_domains": successful_domains,
            "failed_domains": failed_domains,
            "cancelled_domains": cancelled_domains,
            "interrupted_jobs": interrupted_jobs,
            "partial_enrichment_domains": partial_enrichment_domains,
            "retried_executions": retried_executions,
            "success_rate": success_rate,
            "average_confidence": avg_confidence,
            "average_duration_ms": avg_duration_ms,
            "total_pages_crawled": total_pages_crawled,
            "prompt_tokens": agg.prompt_tokens,
            "completion_tokens": agg.completion_tokens,
            "total_tokens": agg.total_tokens,
            "llm_requests": agg.llm_requests,
            "search_requests": agg.search_requests,
            "estimated_llm_cost_usd": agg.estimated_cost_usd,
            "estimated_search_cost_usd": agg.estimated_search_cost_usd,
            "currency": agg.currency,
            "daily_activity": daily_activity,
            "provider_model_usage": list(provider_models.values()),
        }


def _aggregate_record_tokens(records: list[CompanyResultRecord]) -> TokenUsage:
    usages = [
        TokenUsage.model_validate_json(r.token_usage_json)
        for r in records
        if r.token_usage_json
    ]
    return _aggregate_token_usages(usages)


def _aggregate_token_usages(usages: list[TokenUsage]) -> TokenUsage:
    active = [
        u
        for u in usages
        if u.total_tokens > 0 or u.llm_requests > 0 or u.search_requests > 0
    ]
    if not active:
        return TokenUsage(estimated_search_cost_usd=0.0)

    exact_costs: list[float] = []
    has_unknown_llm = False
    for u in active:
        exact = (
            estimate_cost_usd_exact(u.model, u.prompt_tokens, u.completion_tokens)
            if u.model
            else None
        )
        if exact is None:
            exact = u.estimated_cost_usd
        if exact is None:
            if u.llm_requests > 0 or u.total_tokens > 0:
                has_unknown_llm = True
        else:
            exact_costs.append(exact)

    total_search = sum(u.search_requests for u in active)
    s_costs = [
        u.estimated_search_cost_usd for u in active if u.estimated_search_cost_usd is not None
    ]
    has_unknown_search = any(
        u.search_requests > 0 and u.estimated_search_cost_usd is None for u in active
    )
    if total_search == 0:
        est_search: float | None = 0.0
    elif has_unknown_search or not s_costs:
        est_search = None
    else:
        est_search = round(sum(s_costs), 8)

    providers = [u.provider for u in active if u.provider]
    models = [u.model for u in active if u.model]
    pricing_sources = [u.pricing_source for u in active if u.pricing_source]
    return TokenUsage(
        provider=providers[0] if providers else None,
        model=models[0] if models else None,
        prompt_tokens=sum(u.prompt_tokens for u in active),
        completion_tokens=sum(u.completion_tokens for u in active),
        total_tokens=sum(u.total_tokens for u in active),
        llm_requests=sum(u.llm_requests for u in active),
        search_requests=total_search,
        estimated_cost_usd=(
            None if has_unknown_llm else (round(sum(exact_costs), 8) if exact_costs else None)
        ),
        estimated_search_cost_usd=est_search,
        pricing_source=pricing_sources[0] if pricing_sources else None,
    )
