"""Asynchronous research job manager with SQLite persistence, SSE events, cancel, and retry."""

import asyncio
import contextlib
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from backend.app.agents.research_graph import AdaptiveResearchWorkflow
from backend.app.core.config import Settings, get_settings
from backend.app.core.exceptions import (
    ConfigurationError,
    DomainValidationError,
    LeadScopeError,
)
from backend.app.core.logging import get_logger
from backend.app.crawler.playwright_crawler import PlaywrightCrawler
from backend.app.database.models import ResearchJobRecord
from backend.app.database.repository import ResearchRepository
from backend.app.intelligence.llm_client import LLMClient, create_llm_client
from backend.app.intelligence.tavily_search import SearchClient, create_search_client
from backend.app.schemas.common import DomainStatus, JobStatus, StructuredError
from backend.app.schemas.job import ResearchResult
from backend.app.services.event_bus import EventBus
from backend.app.utils.domain import validate_domain

logger = get_logger(__name__)


def _compute_job_status_from_results(
    results: list[ResearchResult],
    *,
    cancelled: bool = False,
) -> JobStatus:
    if cancelled:
        return JobStatus.CANCELLED
    if not results:
        return JobStatus.FAILED
    succeeded = sum(1 for r in results if r.status == DomainStatus.COMPLETED)
    if succeeded == len(results):
        return JobStatus.COMPLETED
    if succeeded == 0:
        return JobStatus.FAILED
    return JobStatus.PARTIAL_FAILURE


class ResearchJobManager:
    """Single-process async job manager coordinating LangGraph, Playwright, SQLite, and SSE."""

    def __init__(
        self,
        *,
        repository: ResearchRepository,
        event_bus: EventBus,
        settings: Settings | None = None,
        llm_client_factory: Callable[[Settings], LLMClient] | None = None,
        search_client_factory: Callable[[Settings], SearchClient | None] | None = None,
        crawler_factory: Callable[[Settings], PlaywrightCrawler] | None = None,
    ) -> None:
        self._repo = repository
        self._bus = event_bus
        self._settings = settings or get_settings()
        self._llm_factory = llm_client_factory or create_llm_client
        self._search_factory = search_client_factory or create_search_client
        self._crawler_factory = crawler_factory or PlaywrightCrawler
        self._job_sem = asyncio.Semaphore(self._settings.MAX_CONCURRENT_JOBS)
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._cancel_events: dict[str, asyncio.Event] = {}

    def submit_job(
        self,
        *,
        raw_domains: list[str],
        max_pages_per_domain: int,
        enable_external_search: bool,
    ) -> ResearchJobRecord:
        """Validate, normalize, deduplicate, persist, and queue a multi-domain job."""
        if len(raw_domains) > self._settings.MAX_DOMAINS_PER_JOB:
            raise DomainValidationError(
                f"Too many domains ({len(raw_domains)}). "
                f"Maximum per job is {self._settings.MAX_DOMAINS_PER_JOB}.",
                error_code="DOMAIN_BATCH_LIMIT_EXCEEDED",
            )

        valid_domains: list[str] = []
        invalid_results: list[ResearchResult] = []
        seen: set[str] = set()

        for raw in raw_domains:
            cleaned = raw.strip()
            if not cleaned:
                continue
            try:
                norm = validate_domain(cleaned)
                if norm in seen:
                    continue
                seen.add(norm)
                valid_domains.append(norm)
            except DomainValidationError as exc:
                key = cleaned.lower()
                if key in seen:
                    continue
                seen.add(key)
                invalid_results.append(
                    ResearchResult(
                        domain=key,
                        status=DomainStatus.FAILED,
                        error=StructuredError(
                            error_code=exc.error_code,
                            message=exc.message,
                            stage="validation",
                            domain=key,
                            retryable=False,
                        ),
                    )
                )

        if not valid_domains:
            raise DomainValidationError(
                "No valid public domains provided.",
                error_code="NO_VALID_DOMAINS",
            )

        all_domains = [r.domain for r in invalid_results] + valid_domains

        dup = self._repo.find_duplicate_active_job(all_domains)
        if dup is not None:
            raise LeadScopeError(
                f"An active job ({dup.id}) is already running for these domains.",
                error_code="DUPLICATE_ACTIVE_JOB",
                status_code=409,
                details={"existing_job_id": dup.id},
            )

        max_queued = self._settings.MAX_CONCURRENT_JOBS * 4
        if self._repo.count_active_jobs() >= max_queued:
            raise LeadScopeError(
                "Research job queue is full. Please wait for active jobs to finish.",
                error_code="JOB_QUEUE_FULL",
                status_code=429,
                retryable=True,
            )

        # Ensure configured LLM provider has credentials before queueing unless injected.
        if self._llm_factory is create_llm_client and not self._settings.is_llm_configured():
            raise ConfigurationError(
                f"Missing API credentials for configured LLM provider "
                f"'{self._settings.LLM_PROVIDER}'.",
                error_code="MISSING_API_CREDENTIALS",
            )

        job_id = str(uuid4())
        job = self._repo.create_job(
            job_id=job_id,
            domains=all_domains,
            max_pages_per_domain=max_pages_per_domain,
            enable_external_search=enable_external_search,
            invalid_results=invalid_results,
        )
        self._bus.publish(
            job_id=job_id,
            attempt_number=1,
            stage="job_queued",
            message=f"Queued research for {len(all_domains)} domain(s)",
            completed_domains=len(invalid_results),
            total_domains=len(all_domains),
        )
        for inv in invalid_results:
            self._bus.publish(
                job_id=job_id,
                attempt_number=1,
                domain=inv.domain,
                stage="domain_failed",
                message=inv.error.message if inv.error else "Invalid domain",
                completed_domains=len(invalid_results),
                total_domains=len(all_domains),
            )

        cancel_event = asyncio.Event()
        self._cancel_events[job_id] = cancel_event
        task = asyncio.create_task(
            self._execute_job(
                job_id=job_id,
                attempt_number=1,
                domains_to_run=valid_domains,
                total_domains=len(all_domains),
                initial_completed=len(invalid_results),
                max_pages=max_pages_per_domain,
                enable_external_search=enable_external_search,
                cancel_event=cancel_event,
            ),
            name=f"leadscope-job-{job_id}",
        )
        self._tasks[job_id] = task
        task.add_done_callback(lambda _t: self._cleanup_job_handles(job_id))
        return job

    def _cleanup_job_handles(self, job_id: str) -> None:
        self._tasks.pop(job_id, None)
        self._cancel_events.pop(job_id, None)

    async def cancel_job(self, job_id: str) -> ResearchJobRecord:
        """Cancel a queued or running job, preserving already-completed domain results."""
        job = self._repo.get_job(job_id)
        if job is None:
            raise LeadScopeError(
                f"Research job '{job_id}' not found.",
                error_code="JOB_NOT_FOUND",
                status_code=404,
            )
        if job.status in {
            JobStatus.COMPLETED.value,
            JobStatus.FAILED.value,
            JobStatus.PARTIAL_FAILURE.value,
            JobStatus.CANCELLED.value,
        }:
            return job

        cancel_ev = self._cancel_events.get(job_id)
        if cancel_ev is not None:
            cancel_ev.set()

        task = self._tasks.get(job_id)
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(task, timeout=5.0)
        else:
            self._finalize_cancelled_in_db(
                job_id,
                job.total_domains,
                attempt_number=job.current_attempt,
            )

        updated = self._repo.get_job(job_id)
        assert updated is not None
        return updated

    def _finalize_cancelled_in_db(
        self,
        job_id: str,
        total_domains: int,
        *,
        attempt_number: int = 1,
    ) -> None:
        records = self._repo.get_job_results(job_id)
        cancel_err = StructuredError(
            error_code="JOB_CANCELLED",
            message="Research job was cancelled by user.",
            stage="job",
            retryable=True,
        )
        completed_count = 0
        for rec in records:
            if rec.status not in {DomainStatus.COMPLETED.value, DomainStatus.FAILED.value}:
                self._repo.upsert_domain_result(
                    job_id,
                    ResearchResult(
                        domain=rec.domain,
                        status=DomainStatus.FAILED,
                        error=StructuredError(
                            error_code="JOB_CANCELLED",
                            message="Domain cancelled before completion.",
                            stage="job",
                            domain=rec.domain,
                            retryable=True,
                        ),
                    ),
                )
            elif rec.status == DomainStatus.COMPLETED.value:
                completed_count += 1
        self._repo.finalize_job(job_id, JobStatus.CANCELLED, error=cancel_err)
        self._bus.publish(
            job_id=job_id,
            attempt_number=attempt_number,
            stage="job_cancelled",
            message="Research job cancelled.",
            completed_domains=completed_count,
            total_domains=total_domains,
        )

    def retry_failed_domains(self, job_id: str) -> ResearchJobRecord:
        """Retry only failed domains of a finished/interrupted job while preserving successes."""
        job = self._repo.get_job(job_id)
        if job is None:
            raise LeadScopeError(
                f"Research job '{job_id}' not found.",
                error_code="JOB_NOT_FOUND",
                status_code=404,
            )
        if job.status in {JobStatus.QUEUED.value, JobStatus.RUNNING.value}:
            raise LeadScopeError(
                "Cannot retry a job that is currently queued or running.",
                error_code="JOB_ALREADY_ACTIVE",
                status_code=409,
            )

        records = self._repo.get_job_results(job_id)
        retry_domains: list[str] = []
        completed_count = 0
        for rec in records:
            if rec.status == DomainStatus.COMPLETED.value:
                completed_count += 1
            else:
                try:
                    norm = validate_domain(rec.domain)
                    retry_domains.append(norm)
                except DomainValidationError:
                    pass

        if not retry_domains:
            raise LeadScopeError(
                "No retryable failed domains found in this job.",
                error_code="NO_RETRYABLE_DOMAINS",
                status_code=409,
            )

        if self._llm_factory is create_llm_client and not self._settings.is_llm_configured():
            raise ConfigurationError(
                f"Missing API credentials for configured LLM provider "
                f"'{self._settings.LLM_PROVIDER}'.",
                error_code="MISSING_API_CREDENTIALS",
            )

        cancel_event = asyncio.Event()
        self._cancel_events[job_id] = cancel_event
        updated_job, preserved_completed, attempt_number = self._repo.prepare_retry(
            job_id, retry_domains
        )
        self._bus.publish(
            job_id=job_id,
            attempt_number=attempt_number,
            stage="job_queued",
            message=f"Queued retry (attempt {attempt_number}) for {len(retry_domains)} domain(s)",
            completed_domains=preserved_completed,
            total_domains=updated_job.total_domains,
        )
        task = asyncio.create_task(
            self._execute_job(
                job_id=job_id,
                attempt_number=attempt_number,
                domains_to_run=retry_domains,
                total_domains=updated_job.total_domains,
                initial_completed=preserved_completed,
                max_pages=updated_job.max_pages_per_domain,
                enable_external_search=updated_job.enable_external_search,
                cancel_event=cancel_event,
            ),
            name=f"leadscope-retry-{job_id}",
        )
        self._tasks[job_id] = task
        task.add_done_callback(lambda _t: self._cleanup_job_handles(job_id))
        return updated_job

    async def _execute_job(
        self,
        *,
        job_id: str,
        attempt_number: int = 1,
        domains_to_run: list[str],
        total_domains: int,
        initial_completed: int,
        max_pages: int,
        enable_external_search: bool,
        cancel_event: asyncio.Event,
    ) -> None:
        completed_counter = initial_completed
        domain_sem = asyncio.Semaphore(self._settings.MAX_CONCURRENT_DOMAINS)

        try:
            async with self._job_sem:
                if cancel_event.is_set():
                    self._finalize_cancelled_in_db(
                        job_id, total_domains, attempt_number=attempt_number
                    )
                    return

                self._repo.mark_job_running(job_id)
                self._bus.publish(
                    job_id=job_id,
                    attempt_number=attempt_number,
                    stage="job_started",
                    message=f"Started research for {len(domains_to_run)} domain(s)",
                    completed_domains=completed_counter,
                    total_domains=total_domains,
                )

                llm_client = self._llm_factory(self._settings)
                search_client = (
                    self._search_factory(self._settings) if enable_external_search else None
                )

                async with self._crawler_factory(self._settings) as crawler:
                    workflow = AdaptiveResearchWorkflow(
                        crawler=crawler,
                        llm_client=llm_client,
                        search_client=search_client,
                        settings=self._settings,
                    )

                    async def _run_single(domain: str) -> ResearchResult:
                        nonlocal completed_counter
                        async with domain_sem:
                            if cancel_event.is_set():
                                raise asyncio.CancelledError()
                            self._repo.mark_domain_started(job_id, domain)
                            self._bus.publish(
                                job_id=job_id,
                                attempt_number=attempt_number,
                                domain=domain,
                                stage="domain_started",
                                message=f"Starting research for {domain}",
                                completed_domains=completed_counter,
                                total_domains=total_domains,
                            )

                            def _on_wf_event(ev: dict[str, Any]) -> None:
                                self._bus.publish(
                                    job_id=job_id,
                                    attempt_number=attempt_number,
                                    domain=ev.get("domain", domain),
                                    stage=str(ev["stage"]),
                                    message=str(ev["message"]),
                                    pages_visited=int(ev.get("pages_visited", 0)),
                                    completed_domains=completed_counter,
                                    total_domains=total_domains,
                                )

                            res = await workflow.run_domain(
                                domain,
                                max_pages=max_pages,
                                on_event=_on_wf_event,
                            )
                            self._repo.upsert_domain_result(job_id, res)
                            completed_counter += 1
                            if res.status == DomainStatus.COMPLETED:
                                self._bus.publish(
                                    job_id=job_id,
                                    attempt_number=attempt_number,
                                    domain=domain,
                                    stage="domain_completed",
                                    message=f"Completed {domain}",
                                    pages_visited=res.pages_visited,
                                    completed_domains=completed_counter,
                                    total_domains=total_domains,
                                )
                            else:
                                self._bus.publish(
                                    job_id=job_id,
                                    attempt_number=attempt_number,
                                    domain=domain,
                                    stage="domain_failed",
                                    message=(
                                        res.error.message if res.error else f"Failed {domain}"
                                    ),
                                    pages_visited=res.pages_visited,
                                    completed_domains=completed_counter,
                                    total_domains=total_domains,
                                )
                            return res

                    domain_tasks = [asyncio.create_task(_run_single(d)) for d in domains_to_run]
                    try:
                        await asyncio.gather(*domain_tasks)
                    except asyncio.CancelledError:
                        for dt in domain_tasks:
                            if not dt.done():
                                dt.cancel()
                        await asyncio.gather(*domain_tasks, return_exceptions=True)
                        raise

                # Recompute final job status from all persisted domain records.
                all_records = self._repo.get_job_results(job_id)
                hydrated = [
                    ResearchResult.model_validate_json(r.result_json)
                    if r.result_json
                    else ResearchResult(domain=r.domain, status=DomainStatus(r.status))
                    for r in all_records
                ]
                final_status = _compute_job_status_from_results(hydrated)
                self._repo.finalize_job(job_id, final_status)
                end_stage = (
                    "job_failed" if final_status == JobStatus.FAILED else "job_completed"
                )
                self._bus.publish(
                    job_id=job_id,
                    attempt_number=attempt_number,
                    stage=end_stage,
                    message=f"Job finished with status {final_status.value}",
                    completed_domains=completed_counter,
                    total_domains=total_domains,
                )

        except asyncio.CancelledError:
            self._finalize_cancelled_in_db(
                job_id, total_domains, attempt_number=attempt_number
            )
        except Exception as exc:
            logger.exception("Unhandled error executing job", extra={"job_id": job_id})
            err = StructuredError(
                error_code="JOB_EXECUTION_ERROR",
                message=str(exc),
                stage="job",
                retryable=False,
            )
            self._repo.finalize_job(job_id, JobStatus.FAILED, error=err)
            self._bus.publish(
                job_id=job_id,
                attempt_number=attempt_number,
                stage="job_failed",
                message=str(exc),
                completed_domains=completed_counter,
                total_domains=total_domains,
            )

    async def shutdown(self) -> None:
        """Cancel and await active background jobs during application shutdown."""
        active = list(self._tasks.values())
        for job_id, ev in self._cancel_events.items():
            ev.set()
            logger.info("Stopping active job on shutdown", extra={"job_id": job_id})
        for task in active:
            if not task.done():
                task.cancel()
        if active:
            await asyncio.gather(*active, return_exceptions=True)
