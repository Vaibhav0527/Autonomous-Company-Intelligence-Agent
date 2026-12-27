"""End-to-end intelligence pipeline orchestrating LangGraph, Playwright, and Tavily."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime

from backend.app.agents.research_graph import AdaptiveResearchWorkflow
from backend.app.core.config import Settings, get_settings
from backend.app.core.exceptions import LeadScopeError
from backend.app.crawler.playwright_crawler import DomainCrawlResult, PlaywrightCrawler
from backend.app.intelligence.extractor import extract_intelligence_from_batch
from backend.app.intelligence.llm_client import (
    LLMClient,
    create_llm_client,
    estimate_cost_usd_exact,
)
from backend.app.intelligence.tavily_search import SearchClient, create_search_client
from backend.app.processing.pipeline import preprocess_crawl_result
from backend.app.schemas.common import DomainStatus, JobStatus, StructuredError, TokenUsage
from backend.app.schemas.job import ResearchJob, ResearchResult


def _aggregate_job_tokens(results: Sequence[ResearchResult]) -> TokenUsage:
    usages = [
        r.token_usage
        for r in results
        if r.token_usage.total_tokens > 0
        or r.token_usage.llm_requests > 0
        or r.token_usage.search_requests > 0
    ]
    if not usages:
        return TokenUsage(estimated_search_cost_usd=0.0)
    exact_costs: list[float] = []
    has_unknown_llm_cost = False
    for u in usages:
        exact = (
            estimate_cost_usd_exact(u.model, u.prompt_tokens, u.completion_tokens)
            if u.model
            else None
        )
        if exact is None:
            exact = u.estimated_cost_usd
        if exact is None:
            if u.llm_requests > 0 or u.total_tokens > 0:
                has_unknown_llm_cost = True
        else:
            exact_costs.append(exact)

    total_search = sum(u.search_requests for u in usages)
    s_costs = [
        u.estimated_search_cost_usd for u in usages if u.estimated_search_cost_usd is not None
    ]
    has_unknown_search_cost = any(
        u.search_requests > 0 and u.estimated_search_cost_usd is None for u in usages
    )
    est_search_cost: float | None
    if total_search == 0:
        est_search_cost = 0.0
    elif has_unknown_search_cost or not s_costs:
        est_search_cost = None
    else:
        est_search_cost = round(sum(s_costs), 8)

    providers = [u.provider for u in usages if u.provider]
    models = [u.model for u in usages if u.model]
    pricing_sources = [u.pricing_source for u in usages if u.pricing_source]
    return TokenUsage(
        provider=providers[0] if providers else None,
        model=models[0] if models else None,
        prompt_tokens=sum(u.prompt_tokens for u in usages),
        completion_tokens=sum(u.completion_tokens for u in usages),
        total_tokens=sum(u.total_tokens for u in usages),
        llm_requests=sum(u.llm_requests for u in usages),
        search_requests=total_search,
        estimated_cost_usd=(
            None if has_unknown_llm_cost else (round(sum(exact_costs), 8) if exact_costs else None)
        ),
        estimated_search_cost_usd=est_search_cost,
        pricing_source=pricing_sources[0] if pricing_sources else None,
    )


def _compute_job_status(results: Sequence[ResearchResult]) -> JobStatus:
    if not results:
        return JobStatus.FAILED
    succeeded = sum(1 for r in results if r.status == DomainStatus.COMPLETED)
    if succeeded == len(results):
        return JobStatus.COMPLETED
    if succeeded == 0:
        return JobStatus.FAILED
    return JobStatus.PARTIAL_FAILURE


async def extract_domain_from_crawl(
    crawl_result: DomainCrawlResult,
    llm_client: LLMClient,
    *,
    settings: Settings | None = None,
    max_input_tokens: int | None = None,
) -> ResearchResult:
    """Preprocess and extract intelligence for a single DomainCrawlResult."""
    started_at = datetime.now(UTC)
    if not crawl_result.homepage_success or crawl_result.error is not None:
        return ResearchResult(
            domain=crawl_result.domain,
            status=DomainStatus.FAILED,
            pages_discovered=len(crawl_result.discovered_pages),
            pages_crawled=len(crawl_result.crawled_pages),
            pages_visited=sum(1 for p in crawl_result.crawled_pages if p.success),
            duration_ms=crawl_result.elapsed_ms,
            error=crawl_result.error
            or StructuredError(
                error_code="CRAWL_FAILED",
                message="Domain crawl did not succeed.",
                stage="crawl",
                domain=crawl_result.domain,
            ),
            started_at=started_at,
            completed_at=datetime.now(UTC),
        )

    try:
        batch = preprocess_crawl_result(
            crawl_result,
            settings=settings,
            max_input_tokens=max_input_tokens,
        )
        outcome = await extract_intelligence_from_batch(batch, llm_client)
        if outcome.intelligence.extraction_status == "unavailable":
            return ResearchResult(
                domain=crawl_result.domain,
                status=DomainStatus.FAILED,
                intelligence=outcome.intelligence,
                pages_discovered=len(crawl_result.discovered_pages),
                pages_crawled=len(crawl_result.crawled_pages),
                pages_visited=sum(1 for p in crawl_result.crawled_pages if p.success),
                duration_ms=crawl_result.elapsed_ms,
                token_usage=outcome.token_usage,
                error=StructuredError(
                    error_code="EXTRACTION_UNAVAILABLE",
                    message="No usable intelligence could be extracted from crawled pages.",
                    stage="extract",
                    domain=crawl_result.domain,
                    retryable=False,
                ),
                started_at=started_at,
                completed_at=datetime.now(UTC),
            )
        return ResearchResult(
            domain=crawl_result.domain,
            status=DomainStatus.COMPLETED,
            intelligence=outcome.intelligence,
            pages_discovered=len(crawl_result.discovered_pages),
            pages_crawled=len(crawl_result.crawled_pages),
            pages_visited=sum(1 for p in crawl_result.crawled_pages if p.success),
            duration_ms=crawl_result.elapsed_ms,
            token_usage=outcome.token_usage,
            started_at=started_at,
            completed_at=datetime.now(UTC),
        )
    except LeadScopeError as exc:
        return ResearchResult(
            domain=crawl_result.domain,
            status=DomainStatus.FAILED,
            pages_discovered=len(crawl_result.discovered_pages),
            pages_crawled=len(crawl_result.crawled_pages),
            error=StructuredError(
                error_code=exc.error_code,
                message=exc.message,
                stage="extract",
                domain=crawl_result.domain,
                retryable=exc.retryable,
            ),
            started_at=started_at,
            completed_at=datetime.now(UTC),
        )
    except Exception as exc:
        return ResearchResult(
            domain=crawl_result.domain,
            status=DomainStatus.FAILED,
            pages_discovered=len(crawl_result.discovered_pages),
            pages_crawled=len(crawl_result.crawled_pages),
            error=StructuredError(
                error_code="EXTRACTION_UNEXPECTED_ERROR",
                message=str(exc),
                stage="extract",
                domain=crawl_result.domain,
                retryable=False,
            ),
            started_at=started_at,
            completed_at=datetime.now(UTC),
        )


async def run_research_job(
    valid_domains: Sequence[str],
    invalid_results: Sequence[ResearchResult] = (),
    *,
    settings: Settings | None = None,
    llm_client: LLMClient | None = None,
    search_client: SearchClient | None = None,
    max_pages: int | None = None,
    max_depth: int | None = None,
    max_input_tokens: int | None = None,
    on_result_complete: Callable[[ResearchJob], Awaitable[None] | None] | None = None,
) -> ResearchJob:
    """Execute end-to-end adaptive LangGraph research with per-domain isolation."""
    cfg = settings or get_settings()
    client = llm_client or create_llm_client(cfg)
    tavily = search_client if search_client is not None else create_search_client(cfg)

    all_domains = [r.domain for r in invalid_results] + list(valid_domains)
    job = ResearchJob(
        domains=all_domains or ["invalid"],
        status=JobStatus.RUNNING,
        results=list(invalid_results),
    )

    if on_result_complete is not None and invalid_results:
        maybe = on_result_complete(job)
        if maybe is not None:
            await maybe

    if not valid_domains:
        job.status = _compute_job_status(job.results)
        job.updated_at = datetime.now(UTC)
        return job

    sem = asyncio.Semaphore(cfg.MAX_CONCURRENT_DOMAINS)
    async with PlaywrightCrawler(cfg) as crawler:
        workflow = AdaptiveResearchWorkflow(
            crawler=crawler,
            llm_client=client,
            search_client=tavily,
            settings=cfg,
            max_input_tokens=max_input_tokens,
            max_depth=max_depth,
        )

        async def _run_one(domain: str) -> ResearchResult:
            async with sem:
                return await workflow.run_domain(domain, max_pages=max_pages)

        tasks = [asyncio.create_task(_run_one(d)) for d in valid_domains]
        for coro in asyncio.as_completed(tasks):
            res = await coro
            job.results.append(res)
            job.total_token_usage = _aggregate_job_tokens(job.results)
            job.updated_at = datetime.now(UTC)
            if on_result_complete is not None:
                maybe_aw = on_result_complete(job)
                if maybe_aw is not None:
                    await maybe_aw

    job.status = _compute_job_status(job.results)
    job.total_token_usage = _aggregate_job_tokens(job.results)
    job.updated_at = datetime.now(UTC)
    return job
