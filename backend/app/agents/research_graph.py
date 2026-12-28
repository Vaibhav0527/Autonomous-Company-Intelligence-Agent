"""Adaptive LangGraph research workflow for autonomous company intelligence."""

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from playwright.async_api import BrowserContext

from backend.app.core.config import Settings, get_settings
from backend.app.core.exceptions import DomainValidationError, LeadScopeError
from backend.app.core.logging import get_logger
from backend.app.crawler.discovery import (
    discover_links_from_html,
    merge_discovered_pages,
    parse_sitemap_urls,
)
from backend.app.crawler.network_safety import is_safe_url, safe_http_get
from backend.app.crawler.playwright_crawler import HostScheduler, PlaywrightCrawler
from backend.app.crawler.resilience import is_retryable_status
from backend.app.crawler.robots import RobotsPolicy, fetch_robots_policy
from backend.app.intelligence.confidence import compute_confidence_score
from backend.app.intelligence.extractor import extract_intelligence_from_batch
from backend.app.intelligence.llm_client import (
    LLMClient,
    LLMRequestBudget,
    estimate_cost_usd_exact,
)
from backend.app.intelligence.tavily_search import (
    SearchClient,
    discover_leadership_via_tavily,
    enrich_missing_linkedin_profiles,
)
from backend.app.processing.pipeline import PreprocessingBatchResult, preprocess_crawled_pages
from backend.app.schemas.common import (
    DomainStatus,
    PageCategory,
    StructuredError,
    TokenUsage,
)
from backend.app.schemas.domain import CrawledPage, DiscoveredPage
from backend.app.schemas.intelligence import CompanyIntelligence
from backend.app.schemas.job import ResearchResult
from backend.app.utils.domain import validate_domain

logger = get_logger(__name__)

_LEADERSHIP_CATEGORIES = frozenset({PageCategory.TEAM, PageCategory.ABOUT, PageCategory.CAREERS})
_CONTACT_CATEGORIES = frozenset({PageCategory.CONTACT, PageCategory.ABOUT})


class ResearchGraphState(TypedDict):
    """Mutable workflow state passed across LangGraph nodes for a single domain."""

    domain: str
    max_pages: int
    max_steps: int
    timeout_budget_s: float
    started_mono: float
    started_at: datetime
    step_count: int
    crawl_round: int
    homepage_success: bool
    all_discovered_pages: list[DiscoveredPage]
    selected_pages: list[DiscoveredPage]
    visited_urls: list[str]
    crawled_pages: list[CrawledPage]
    last_crawled_count: int
    last_preprocessed_signature: str
    preprocessed: PreprocessingBatchResult | None
    intelligence: CompanyIntelligence | None
    token_usage: TokenUsage
    hallucinations_stripped: int
    missing_needs: list[str]
    next_action: Literal["crawl_more", "tavily_enrich", "finalize"]
    stop_reason: str | None
    warnings: list[str]
    error: StructuredError | None
    execution_trace: list[dict[str, Any]]
    final_result: ResearchResult | None


def _trace(
    state: ResearchGraphState,
    *,
    node: str,
    action: str,
    outcome: str,
    t0: float,
) -> list[dict[str, Any]]:
    entry = {
        "step": state["step_count"] + 1,
        "node": node,
        "action": action,
        "outcome": outcome,
        "duration_ms": int((time.perf_counter() - t0) * 1000),
    }
    return [*state["execution_trace"], entry]


def _merge_usage(a: TokenUsage, b: TokenUsage) -> TokenUsage:
    exact_costs: list[float] = []
    has_unknown_llm_cost = False
    for u in (a, b):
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

    total_search = a.search_requests + b.search_requests
    s_costs = [
        x for x in (a.estimated_search_cost_usd, b.estimated_search_cost_usd) if x is not None
    ]
    has_unknown_search_cost = any(
        u.search_requests > 0 and u.estimated_search_cost_usd is None for u in (a, b)
    )
    est_search_cost: float | None
    if total_search == 0:
        est_search_cost = 0.0
    elif has_unknown_search_cost or not s_costs:
        est_search_cost = None
    else:
        est_search_cost = round(sum(s_costs), 8)

    return TokenUsage(
        provider=b.provider or a.provider,
        model=b.model or a.model,
        prompt_tokens=a.prompt_tokens + b.prompt_tokens,
        completion_tokens=a.completion_tokens + b.completion_tokens,
        total_tokens=a.total_tokens + b.total_tokens,
        llm_requests=a.llm_requests + b.llm_requests,
        search_requests=total_search,
        estimated_cost_usd=(
            None if has_unknown_llm_cost else (round(sum(exact_costs), 8) if exact_costs else None)
        ),
        estimated_search_cost_usd=est_search_cost,
        pricing_source=b.pricing_source or a.pricing_source,
    )


def _timeout_exhausted(state: ResearchGraphState) -> bool:
    return (time.monotonic() - state["started_mono"]) >= state["timeout_budget_s"]


def _budget_exhausted(state: ResearchGraphState) -> bool:
    # Always reserve at least 1 step for finalize.
    if state["step_count"] + 1 >= state["max_steps"]:
        return True
    return _timeout_exhausted(state)


def _remaining_timeout(state: ResearchGraphState) -> float:
    return max(0.05, state["timeout_budget_s"] - (time.monotonic() - state["started_mono"]))


def _has_uncrawled_for_needs(state: ResearchGraphState) -> bool:
    if len(state["crawled_pages"]) >= state["max_pages"]:
        return False
    visited = {u.rstrip("/") for u in state["visited_urls"]}
    needs = set(state["missing_needs"])
    for page in state["all_discovered_pages"]:
        if str(page.url).rstrip("/") in visited:
            continue
        if "leadership" in needs and page.category in _LEADERSHIP_CATEGORIES:
            return True
        if "emails" in needs and page.category in _CONTACT_CATEGORIES:
            return True
    return False


class AdaptiveResearchWorkflow:
    """Bounded, adaptive LangGraph workflow for per-domain company intelligence."""

    def __init__(
        self,
        *,
        crawler: PlaywrightCrawler,
        llm_client: LLMClient,
        search_client: SearchClient | None = None,
        settings: Settings | None = None,
        max_input_tokens: int | None = None,
        max_steps: int | None = None,
        max_depth: int | None = None,
        max_llm_requests: int | None = None,
        max_search_requests: int | None = None,
        timeout_budget_s: float | None = None,
        llm_timeout_s: float | None = None,
        search_timeout_s: float | None = None,
    ) -> None:
        self._crawler = crawler
        self._llm_client = llm_client
        self._search_client = search_client
        self._settings = settings or get_settings()
        self._max_input_tokens = max_input_tokens or self._settings.MAX_INPUT_TOKENS
        self._max_steps = (
            max_steps if max_steps is not None else self._settings.MAX_AGENT_STEPS
        )
        self._max_depth = (
            max_depth if max_depth is not None else self._settings.MAX_CRAWL_DEPTH
        )
        self._max_llm_requests = (
            max_llm_requests
            if max_llm_requests is not None
            else self._settings.MAX_LLM_REQUESTS_PER_DOMAIN
        )
        self._max_search_requests = (
            max_search_requests
            if max_search_requests is not None
            else self._settings.MAX_SEARCH_REQUESTS_PER_DOMAIN
        )
        self._timeout_budget_s = (
            timeout_budget_s
            if timeout_budget_s is not None
            else float(self._settings.DOMAIN_RESEARCH_TIMEOUT)
        )
        self._llm_timeout_s = (
            llm_timeout_s
            if llm_timeout_s is not None
            else float(self._settings.LLM_REQUEST_TIMEOUT)
        )
        self._search_timeout_s = (
            search_timeout_s
            if search_timeout_s is not None
            else float(self._settings.SEARCH_REQUEST_TIMEOUT)
        )
        self._robots_by_domain: dict[str, RobotsPolicy] = {}
        self._schedulers_by_domain: dict[str, HostScheduler] = {}
        self._contexts_by_domain: dict[str, BrowserContext] = {}
        self._budgets_by_domain: dict[str, LLMRequestBudget] = {}
        self._event_callbacks: dict[str, Callable[[dict[str, Any]], Awaitable[None] | None]] = {}
        self._graph = self._build_graph()

    async def _emit(
        self,
        domain: str,
        stage: str,
        message: str,
        *,
        pages_visited: int = 0,
    ) -> None:
        cb = self._event_callbacks.get(domain)
        if cb is None:
            return
        payload = {
            "domain": domain,
            "stage": stage,
            "message": message,
            "pages_visited": pages_visited,
        }
        maybe = cb(payload)
        if maybe is not None:
            await maybe

    async def _get_context(self, domain: str) -> BrowserContext:
        ctx = self._contexts_by_domain.get(domain)
        if ctx is None:
            ctx = await self._crawler._new_context()
            self._contexts_by_domain[domain] = ctx
        return ctx

    async def _close_context(self, domain: str) -> None:
        ctx = self._contexts_by_domain.pop(domain, None)
        if ctx is not None:
            with contextlib.suppress(Exception):
                await ctx.close()

    async def _fetch_sitemap(self, domain: str, max_pages: int) -> list[DiscoveredPage]:
        sitemap_url = f"https://{domain}/sitemap.xml"
        safe, _ = is_safe_url(sitemap_url, allow_localhost=self._crawler._allow_localhost)
        if not safe:
            return []
        try:
            resp = await safe_http_get(
                sitemap_url,
                timeout=5.0,
                max_redirects=5,
                allow_localhost=self._crawler._allow_localhost,
            )
            if resp.status_code == 200 and "<loc>" in resp.text:
                return parse_sitemap_urls(resp.text, domain, max_urls=max_pages * 3)
        except Exception:
            return []
        return []

    async def _node_discover_homepage(self, state: ResearchGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        raw_domain = state["domain"]
        try:
            domain = validate_domain(raw_domain)
        except DomainValidationError as exc:
            err = StructuredError(
                error_code=exc.error_code,
                message=exc.message,
                stage="validation",
                domain=raw_domain,
                retryable=False,
            )
            return {
                "step_count": state["step_count"] + 1,
                "homepage_success": False,
                "error": err,
                "execution_trace": _trace(
                    state,
                    node="discover_homepage",
                    action="validate_domain",
                    outcome=f"failed: {exc.error_code}",
                    t0=t0,
                ),
            }

        try:
            robots = (
                await asyncio.wait_for(
                    fetch_robots_policy(domain, allow_localhost=self._crawler._allow_localhost),
                    timeout=_remaining_timeout(state),
                )
                if self._settings.RESPECT_ROBOTS_TXT
                else RobotsPolicy(domain=domain, found=False)
            )
            self._robots_by_domain[domain] = robots
            scheduler = HostScheduler(robots.crawl_delay)
            self._schedulers_by_domain[domain] = scheduler

            homepage_url = f"https://{domain}/"
            if not robots.can_fetch(homepage_url):
                err = StructuredError(
                    error_code="ROBOTS_DISALLOWED",
                    message="Homepage disallowed by robots.txt",
                    stage="crawl",
                    domain=domain,
                    retryable=False,
                )
                return {
                    "domain": domain,
                    "step_count": state["step_count"] + 1,
                    "homepage_success": False,
                    "stop_reason": "robots_disallowed",
                    "error": err,
                    "execution_trace": _trace(
                        state,
                        node="discover_homepage",
                        action=f"check robots.txt for {homepage_url}",
                        outcome="blocked by robots.txt",
                        t0=t0,
                    ),
                }

            context = await self._get_context(domain)
            homepage = await asyncio.wait_for(
                self._crawler.fetch_page(
                    context,
                    homepage_url,
                    domain,
                    PageCategory.HOME,
                    scheduler=scheduler,
                ),
                timeout=_remaining_timeout(state),
            )
            if not homepage.success or not homepage.html_content:
                err = StructuredError(
                    error_code="HOMEPAGE_CRAWL_FAILED",
                    message=homepage.error_reason or "Failed to fetch homepage.",
                    stage="crawl",
                    domain=domain,
                    retryable=is_retryable_status(homepage.status_code),
                )
                return {
                    "domain": domain,
                    "step_count": state["step_count"] + 1,
                    "homepage_success": False,
                    "crawled_pages": [homepage],
                    "visited_urls": [homepage_url],
                    "stop_reason": "homepage_crawl_failed",
                    "error": err,
                    "execution_trace": _trace(
                        state,
                        node="discover_homepage",
                        action=f"crawl {homepage_url}",
                        outcome=f"failed: {err.message}",
                        t0=t0,
                    ),
                }

            base_url = str(homepage.final_url or homepage_url)
            html_links = discover_links_from_html(
                homepage.html_content,
                base_url,
                domain,
                max_pages=None,
                discovered_from="homepage",
            )
            sitemap_links = await asyncio.wait_for(
                self._fetch_sitemap(domain, state["max_pages"]),
                timeout=_remaining_timeout(state),
            )
        except TimeoutError:
            err = StructuredError(
                error_code="TIMEOUT_BUDGET_EXCEEDED",
                message="Overall domain timeout budget exceeded during homepage discovery.",
                stage="crawl",
                domain=domain,
                retryable=True,
            )
            return {
                "domain": domain,
                "step_count": state["step_count"] + 1,
                "homepage_success": False,
                "stop_reason": "timeout_budget",
                "error": err,
                "execution_trace": _trace(
                    state,
                    node="discover_homepage",
                    action=f"crawl https://{domain}/",
                    outcome="timeout budget exceeded",
                    t0=t0,
                ),
            }
        home_seed = [
            DiscoveredPage(
                url=base_url,
                domain=domain,
                category=PageCategory.HOME,
                priority_score=1.0,
                discovered_from="seed",
            )
        ]
        all_discovered = merge_discovered_pages(
            home_seed,
            html_links,
            sitemap_links,
            max_pages=len(home_seed) + len(html_links) + len(sitemap_links),
        )
        visited = [homepage_url.rstrip("/"), base_url.rstrip("/")]
        await self._emit(domain, "homepage_loaded", f"Loaded {base_url}", pages_visited=1)
        await self._emit(
            domain,
            "links_discovered",
            f"Discovered {len(all_discovered)} candidate URLs",
            pages_visited=1,
        )
        return {
            "domain": domain,
            "step_count": state["step_count"] + 1,
            "homepage_success": True,
            "all_discovered_pages": all_discovered,
            "crawled_pages": [homepage],
            "visited_urls": visited,
            "execution_trace": _trace(
                state,
                node="discover_homepage",
                action=f"crawl {homepage_url} and discover links",
                outcome=f"200 OK; discovered {len(all_discovered)} candidate URLs",
                t0=t0,
            ),
        }

    async def _node_select_pages(self, state: ResearchGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        visited = {u.rstrip("/") for u in state["visited_urls"]}
        remaining_budget = max(0, state["max_pages"] - len(state["crawled_pages"]))
        candidates = [
            p for p in state["all_discovered_pages"] if str(p.url).rstrip("/") not in visited
        ]

        if state["crawl_round"] == 0:
            # Reserve up to 2 slots for adaptive follow-up when budget allows.
            initial_cap = (
                max(1, min(remaining_budget, state["max_pages"] - 3))
                if state["max_pages"] >= 5
                else remaining_budget
            )
            selected = candidates[:initial_cap]
            action = "select initial high-priority pages"
        else:
            needs = set(state["missing_needs"])

            def _adaptive_key(p: DiscoveredPage) -> tuple[int, float]:
                is_needed = ("leadership" in needs and p.category in _LEADERSHIP_CATEGORIES) or (
                    "emails" in needs and p.category in _CONTACT_CATEGORIES
                )
                return (2 if is_needed else 0, p.priority_score)

            ranked = sorted(candidates, key=_adaptive_key, reverse=True)
            selected = ranked[:remaining_budget]
            action = f"adaptive selection for missing {sorted(needs)}"

        await self._emit(
            state["domain"],
            "page_selected",
            f"Selected {len(selected)} pages for crawling",
            pages_visited=sum(1 for p in state["crawled_pages"] if p.success),
        )
        return {
            "step_count": state["step_count"] + 1,
            "selected_pages": selected,
            "execution_trace": _trace(
                state,
                node="select_pages",
                action=action,
                outcome=f"selected {len(selected)} pages",
                t0=t0,
            ),
        }

    async def _node_crawl_pages(self, state: ResearchGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        domain = state["domain"]
        robots = self._robots_by_domain.get(domain, RobotsPolicy(domain=domain))
        scheduler = self._schedulers_by_domain.get(domain, HostScheduler())
        context = await self._get_context(domain)

        permitted = [p for p in state["selected_pages"] if robots.can_fetch(str(p.url))]
        if not permitted or _budget_exhausted(state):
            return {
                "step_count": state["step_count"] + 1,
                "crawl_round": state["crawl_round"] + 1,
                "last_crawled_count": 0,
                "execution_trace": _trace(
                    state,
                    node="crawl_pages",
                    action="crawl selected pages",
                    outcome="skipped (0 permitted or budget exhausted)",
                    t0=t0,
                ),
            }

        page_sem = asyncio.Semaphore(3)

        async def _crawl_one(target: DiscoveredPage) -> CrawledPage:
            async with page_sem:
                return await self._crawler.fetch_page(
                    context,
                    str(target.url),
                    domain,
                    target.category,
                    scheduler=scheduler,
                )

        try:
            new_pages = await asyncio.wait_for(
                asyncio.gather(*(_crawl_one(t) for t in permitted)),
                timeout=_remaining_timeout(state),
            )
            new_pages = list(new_pages)
        except TimeoutError:
            warnings = [
                *state["warnings"],
                "Adaptive crawl timed out; using already-crawled pages.",
            ]
            return {
                "step_count": state["step_count"] + 1,
                "crawl_round": state["crawl_round"] + 1,
                "last_crawled_count": 0,
                "warnings": warnings,
                "execution_trace": _trace(
                    state,
                    node="crawl_pages",
                    action=f"crawl {len(permitted)} pages",
                    outcome="timeout budget exceeded; preserving partial results",
                    t0=t0,
                ),
            }
        new_visited = [*state["visited_urls"], *(str(t.url).rstrip("/") for t in permitted)]

        # Discover depth-2 links from newly crawled pages for potential adaptive follow-up.
        secondary: list[DiscoveredPage] = []
        for page in new_pages:
            if page.success and page.html_content:
                sub_links = discover_links_from_html(
                    page.html_content,
                    str(page.final_url or page.url),
                    domain,
                    max_pages=None,
                    discovered_from=f"round_{state['crawl_round'] + 1}",
                )
                secondary.extend(sub_links)

        all_discovered = merge_discovered_pages(
            state["all_discovered_pages"],
            secondary,
            max_pages=len(state["all_discovered_pages"]) + len(secondary),
        )
        succeeded = sum(1 for p in new_pages if p.success)
        total_visited = sum(1 for p in state["crawled_pages"] if p.success) + succeeded
        await self._emit(
            domain,
            "page_crawled",
            f"Crawled {succeeded}/{len(new_pages)} pages (round {state['crawl_round'] + 1})",
            pages_visited=total_visited,
        )
        return {
            "step_count": state["step_count"] + 1,
            "crawl_round": state["crawl_round"] + 1,
            "all_discovered_pages": all_discovered,
            "visited_urls": new_visited,
            "crawled_pages": [*state["crawled_pages"], *new_pages],
            "last_crawled_count": len(new_pages),
            "execution_trace": _trace(
                state,
                node="crawl_pages",
                action=f"crawl {len(permitted)} pages (round {state['crawl_round'] + 1})",
                outcome=f"{succeeded}/{len(new_pages)} succeeded",
                t0=t0,
            ),
        }

    async def _node_preprocess(self, state: ResearchGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        batch = await asyncio.to_thread(
            preprocess_crawled_pages,
            state["domain"],
            state["crawled_pages"],
            settings=self._settings,
            max_input_tokens=self._max_input_tokens,
        )
        await self._emit(
            state["domain"],
            "content_cleaned",
            f"Cleaned {len(batch.documents)} pages ({batch.formatted_context_tokens} tokens)",
            pages_visited=sum(1 for p in state["crawled_pages"] if p.success),
        )
        return {
            "step_count": state["step_count"] + 1,
            "preprocessed": batch,
            "execution_trace": _trace(
                state,
                node="preprocess_content",
                action=f"clean and budget {len(state['crawled_pages'])} crawled pages",
                outcome=f"{len(batch.documents)} docs, {batch.formatted_context_tokens} fmt tokens",
                t0=t0,
            ),
        }

    async def _node_extract(self, state: ResearchGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        batch = state["preprocessed"]
        if batch is None or batch.cleaned_chars == 0:
            return {
                "step_count": state["step_count"] + 1,
                "execution_trace": _trace(
                    state,
                    node="extract_intelligence",
                    action="skip LLM extraction",
                    outcome="no cleaned content available",
                    t0=t0,
                ),
            }

        # Avoid redundant LLM calls or exceeding per-domain LLM request budget.
        sig = f"{len(batch.documents)}:{batch.cleaned_chars}"
        domain_budget = self._budgets_by_domain.get(state["domain"])
        remaining_llm = (
            domain_budget.remaining
            if domain_budget is not None
            else (self._max_llm_requests - state["token_usage"].llm_requests)
        )
        if (
            remaining_llm <= 0
            or sig == state["last_preprocessed_signature"]
            or (state["crawl_round"] > 1 and state["last_crawled_count"] == 0)
            or _budget_exhausted(state)
        ):
            reason = (
                "llm_budget_exhausted"
                if remaining_llm <= 0
                else (
                    "no_new_cleaned_content"
                    if sig == state["last_preprocessed_signature"]
                    else "budget_exhausted_or_no_new_pages"
                )
            )
            return {
                "step_count": state["step_count"] + 1,
                "stop_reason": reason,
                "execution_trace": _trace(
                    state,
                    node="extract_intelligence",
                    action="skip LLM extraction",
                    outcome=f"skipped ({reason})",
                    t0=t0,
                ),
            }

        await self._emit(
            state["domain"],
            "llm_extraction_started",
            "Extracting structured company intelligence",
            pages_visited=sum(1 for p in state["crawled_pages"] if p.success),
        )
        try:
            outcome = await asyncio.wait_for(
                extract_intelligence_from_batch(
                    batch,
                    self._llm_client,
                    max_requests=remaining_llm,
                    budget=domain_budget,
                ),
                timeout=min(self._llm_timeout_s, _remaining_timeout(state)),
            )
            await self._emit(
                state["domain"],
                "llm_extraction_completed",
                f"Extraction {outcome.intelligence.extraction_status}",
                pages_visited=sum(1 for p in state["crawled_pages"] if p.success),
            )
            merged_usage = _merge_usage(state["token_usage"], outcome.token_usage)
            if domain_budget is not None:
                merged_usage = merged_usage.model_copy(
                    update={
                        "llm_requests": max(
                            merged_usage.llm_requests,
                            domain_budget.used_requests,
                        )
                    }
                )
            return {
                "step_count": state["step_count"] + 1,
                "last_preprocessed_signature": sig,
                "intelligence": outcome.intelligence,
                "token_usage": merged_usage,
                "hallucinations_stripped": (
                    state["hallucinations_stripped"] + outcome.hallucinations_stripped
                ),
                "execution_trace": _trace(
                    state,
                    node="extract_intelligence",
                    action="extract structured intelligence via LLM",
                    outcome=(
                        f"status={outcome.intelligence.extraction_status}, "
                        f"tokens={outcome.token_usage.total_tokens}"
                    ),
                    t0=t0,
                ),
            }
        except TimeoutError:
            synced_usage = state["token_usage"]
            if (
                domain_budget is not None
                and domain_budget.used_requests > synced_usage.llm_requests
            ):
                synced_usage = synced_usage.model_copy(
                    update={"llm_requests": domain_budget.used_requests}
                )
            if state["intelligence"] is None:
                err = StructuredError(
                    error_code="LLM_TIMEOUT",
                    message="LLM intelligence extraction timed out.",
                    stage="extract",
                    domain=state["domain"],
                    retryable=True,
                )
                return {
                    "step_count": state["step_count"] + 1,
                    "token_usage": synced_usage,
                    "stop_reason": "llm_timeout",
                    "error": err,
                    "execution_trace": _trace(
                        state,
                        node="extract_intelligence",
                        action="extract structured intelligence via LLM",
                        outcome="timeout budget exceeded; extraction failed",
                        t0=t0,
                    ),
                }
            warnings = [
                *state["warnings"],
                "Secondary LLM extraction timed out; preserved earlier extraction results.",
            ]
            return {
                "step_count": state["step_count"] + 1,
                "token_usage": synced_usage,
                "stop_reason": "secondary_llm_timeout",
                "warnings": warnings,
                "execution_trace": _trace(
                    state,
                    node="extract_intelligence",
                    action="extract structured intelligence via LLM",
                    outcome="timeout budget exceeded; preserving partial state",
                    t0=t0,
                ),
            }
        except LeadScopeError as exc:
            synced_usage = state["token_usage"]
            if (
                domain_budget is not None
                and domain_budget.used_requests > synced_usage.llm_requests
            ):
                synced_usage = synced_usage.model_copy(
                    update={
                        "llm_requests": domain_budget.used_requests,
                        "prompt_tokens": max(
                            synced_usage.prompt_tokens, domain_budget.prompt_tokens
                        ),
                        "completion_tokens": max(
                            synced_usage.completion_tokens, domain_budget.completion_tokens
                        ),
                        "total_tokens": max(synced_usage.total_tokens, domain_budget.total_tokens),
                    }
                )
            err = StructuredError(
                error_code=exc.error_code,
                message=exc.message,
                stage="extract",
                domain=state["domain"],
                retryable=exc.retryable,
            )
            return {
                "step_count": state["step_count"] + 1,
                "token_usage": synced_usage,
                "error": err,
                "execution_trace": _trace(
                    state,
                    node="extract_intelligence",
                    action="extract structured intelligence via LLM",
                    outcome=f"failed: {exc.error_code}",
                    t0=t0,
                ),
            }

    async def _node_evaluate(self, state: ResearchGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        intel = state["intelligence"]
        needs: list[str] = []
        if intel is not None:
            if not intel.leadership:
                needs.append("leadership")
            if intel.contact_info is None or not intel.contact_info.emails:
                needs.append("emails")
            if intel.leadership and any(m.linkedin_url is None for m in intel.leadership):
                needs.append("linkedin_urls")

        updated_state: ResearchGraphState = {**state, "missing_needs": needs}
        # Note: state["step_count"] is BEFORE this node increments it by 1.
        # crawl_more takes: +1 (this evaluate) + 5 (loop) + 1 (finalize) = +7 steps.
        # tavily_enrich takes: +1 (this evaluate) + 1 (enrich_linkedin) + 1 (finalize) = +3 steps.
        can_crawl_more = (
            ("leadership" in needs or "emails" in needs)
            and state["crawl_round"] < self._max_depth
            and state["step_count"] + 7 <= state["max_steps"]
            and state["token_usage"].llm_requests < self._max_llm_requests
            and _has_uncrawled_for_needs(updated_state)
            and not _timeout_exhausted(state)
        )
        can_tavily = (
            ("linkedin_urls" in needs or "leadership" in needs)
            and self._search_client is not None
            and state["step_count"] + 3 <= state["max_steps"]
            and state["token_usage"].search_requests < self._max_search_requests
            and not _timeout_exhausted(state)
        )

        stop_reason: str | None = state.get("stop_reason")
        if (
            not state["homepage_success"]
            or state["error"] is not None
            or intel is None
            or state["step_count"] + 2 > state["max_steps"]
            or _timeout_exhausted(state)
        ):
            decision: Literal["crawl_more", "tavily_enrich", "finalize"] = "finalize"
            if _timeout_exhausted(state):
                stop_reason = "timeout_budget"
            elif state["step_count"] + 2 > state["max_steps"]:
                stop_reason = "max_steps_budget"
        elif can_crawl_more:
            decision = "crawl_more"
            await self._emit(
                state["domain"],
                "additional_research_started",
                f"Crawling additional pages for missing {needs}",
                pages_visited=sum(1 for p in state["crawled_pages"] if p.success),
            )
        elif can_tavily:
            decision = "tavily_enrich"
            await self._emit(
                state["domain"],
                "external_search_started",
                "Searching Tavily for verified leadership LinkedIn profiles",
                pages_visited=sum(1 for p in state["crawled_pages"] if p.success),
            )
        else:
            decision = "finalize"
            if not needs:
                stop_reason = "all_fields_satisfied"
            elif state["crawl_round"] >= self._max_depth:
                stop_reason = "max_crawl_depth"
            elif state["step_count"] + 7 > state["max_steps"]:
                stop_reason = "max_steps_budget"
            elif state["token_usage"].llm_requests >= self._max_llm_requests:
                stop_reason = "max_llm_requests"
            elif not _has_uncrawled_for_needs(updated_state):
                stop_reason = "no_uncrawled_targets"

        outcome_text = f"missing={needs or 'none'}, next={decision}"
        if decision == "finalize" and stop_reason:
            outcome_text = f"{outcome_text}, reason={stop_reason}"

        return {
            "step_count": state["step_count"] + 1,
            "missing_needs": needs,
            "next_action": decision,
            "stop_reason": stop_reason,
            "execution_trace": _trace(
                state,
                node="evaluate_completeness",
                action="evaluate missing fields and remaining budgets",
                outcome=outcome_text,
                t0=t0,
            ),
        }

    async def _node_enrich_linkedin(self, state: ResearchGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        intel = state["intelligence"]
        if intel is None or self._search_client is None:
            return {
                "step_count": state["step_count"] + 1,
                "execution_trace": _trace(
                    state,
                    node="enrich_linkedin",
                    action="skip Tavily LinkedIn enrichment",
                    outcome="no search client or intelligence",
                    t0=t0,
                ),
            }

        remaining_searches = max(
            0,
            self._max_search_requests - state["token_usage"].search_requests,
        )
        updated_intel = intel
        total_search_requests = 0
        total_profiles_enriched = 0
        search_costs: list[float] = []
        has_unknown_search_cost = False
        timed_out = False

        try:
            if not updated_intel.leadership and remaining_searches > 0:
                disc_res = await asyncio.wait_for(
                    discover_leadership_via_tavily(
                        updated_intel,
                        self._search_client,
                        max_searches=min(2, remaining_searches),
                    ),
                    timeout=min(self._search_timeout_s, _remaining_timeout(state)),
                )
                updated_intel = disc_res.intelligence
                total_search_requests += disc_res.search_requests
                total_profiles_enriched += disc_res.profiles_enriched
                remaining_searches = max(0, remaining_searches - disc_res.search_requests)
                if disc_res.search_requests > 0:
                    if disc_res.estimated_search_cost_usd is None:
                        has_unknown_search_cost = True
                    else:
                        search_costs.append(disc_res.estimated_search_cost_usd)

            if (
                updated_intel.leadership
                and any(m.linkedin_url is None for m in updated_intel.leadership)
                and remaining_searches > 0
            ):
                enrich_res = await asyncio.wait_for(
                    enrich_missing_linkedin_profiles(
                        updated_intel,
                        self._search_client,
                        max_searches=remaining_searches,
                    ),
                    timeout=min(self._search_timeout_s, _remaining_timeout(state)),
                )
                updated_intel = enrich_res.intelligence
                total_search_requests += enrich_res.search_requests
                total_profiles_enriched += enrich_res.profiles_enriched
                if enrich_res.search_requests > 0:
                    if enrich_res.estimated_search_cost_usd is None:
                        has_unknown_search_cost = True
                    else:
                        search_costs.append(enrich_res.estimated_search_cost_usd)
        except TimeoutError:
            timed_out = True

        if state["preprocessed"] is not None and total_profiles_enriched > 0:
            breakdown = compute_confidence_score(
                updated_intel,
                state["preprocessed"],
                hallucinations_stripped=state["hallucinations_stripped"],
            )
            updated_intel = updated_intel.model_copy(update={"confidence_score": breakdown.total})

        est_search_cost: float | None
        if total_search_requests == 0:
            est_search_cost = 0.0
        elif has_unknown_search_cost or not search_costs:
            est_search_cost = None
        else:
            est_search_cost = round(sum(search_costs), 8)

        search_usage = TokenUsage(
            search_requests=total_search_requests,
            estimated_search_cost_usd=est_search_cost,
        )
        outcome_msg = (
            "timeout budget exceeded; preserving partial results"
            if timed_out
            else f"enriched {total_profiles_enriched} LinkedIn profiles"
        )
        await self._emit(
            state["domain"],
            "external_search_completed",
            outcome_msg,
            pages_visited=sum(1 for p in state["crawled_pages"] if p.success),
        )
        if total_profiles_enriched > 0:
            await self._emit(
                state["domain"],
                "evidence_verified",
                f"Verified {total_profiles_enriched} LinkedIn profile(s)",
                pages_visited=sum(1 for p in state["crawled_pages"] if p.success),
            )
        warnings = list(state["warnings"])
        if timed_out:
            warnings.append(
                "External Tavily search timed out; preserved extracted intelligence."
            )
        return {
            "step_count": state["step_count"] + 1,
            "intelligence": updated_intel,
            "token_usage": _merge_usage(state["token_usage"], search_usage),
            "stop_reason": "timeout_budget" if timed_out else state.get("stop_reason"),
            "warnings": warnings,
            "execution_trace": _trace(
                state,
                node="enrich_linkedin",
                action=f"Tavily search ({total_search_requests} queries)",
                outcome=outcome_msg,
                t0=t0,
            ),
        }

    async def _node_finalize(self, state: ResearchGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        intel = state["intelligence"]
        err = state["error"]
        if err is None and intel is not None and intel.extraction_status == "unavailable":
            err = StructuredError(
                error_code="EXTRACTION_UNAVAILABLE",
                message="No usable intelligence could be extracted from crawled pages.",
                stage="extract",
                domain=state["domain"],
                retryable=False,
            )

        status = (
            DomainStatus.COMPLETED if err is None and intel is not None else DomainStatus.FAILED
        )
        if status == DomainStatus.FAILED and err is None:
            err = StructuredError(
                error_code="EXTRACTION_FAILED",
                message="Domain research failed before structured intelligence could be extracted.",
                stage="extract",
                domain=state["domain"],
                retryable=True,
            )
        trace = _trace(
            state,
            node="finalize",
            action="finalize domain result",
            outcome=f"status={status.value}",
            t0=t0,
        )
        duration_ms = int((time.monotonic() - state["started_mono"]) * 1000)
        result = ResearchResult(
            domain=state["domain"],
            status=status,
            intelligence=intel,
            pages_discovered=len(state["all_discovered_pages"]),
            pages_crawled=len(state["crawled_pages"]),
            pages_visited=sum(1 for p in state["crawled_pages"] if p.success),
            duration_ms=duration_ms,
            token_usage=state["token_usage"],
            execution_trace=trace,
            warnings=list(state["warnings"]),
            error=err,
            started_at=state["started_at"],
            completed_at=datetime.now(UTC),
        )
        return {
            "step_count": state["step_count"] + 1,
            "execution_trace": trace,
            "final_result": result,
        }

    def _route_after_homepage(self, state: ResearchGraphState) -> str:
        if not state["homepage_success"] or _budget_exhausted(state):
            return "finalize"
        return "select_pages"

    def _route_after_evaluate(self, state: ResearchGraphState) -> str:
        return state["next_action"]

    @staticmethod
    def _budget_router(next_node: str):
        def _route(state: ResearchGraphState) -> str:
            return "finalize" if _budget_exhausted(state) else next_node

        return _route

    def _build_graph(self):
        graph = StateGraph(ResearchGraphState)
        graph.add_node("discover_homepage", self._node_discover_homepage)
        graph.add_node("select_pages", self._node_select_pages)
        graph.add_node("crawl_pages", self._node_crawl_pages)
        graph.add_node("preprocess_content", self._node_preprocess)
        graph.add_node("extract_intelligence", self._node_extract)
        graph.add_node("evaluate_completeness", self._node_evaluate)
        graph.add_node("enrich_linkedin", self._node_enrich_linkedin)
        graph.add_node("finalize", self._node_finalize)

        graph.add_edge(START, "discover_homepage")
        graph.add_conditional_edges(
            "discover_homepage",
            self._route_after_homepage,
            {"select_pages": "select_pages", "finalize": "finalize"},
        )
        graph.add_conditional_edges(
            "select_pages",
            self._budget_router("crawl_pages"),
            {"crawl_pages": "crawl_pages", "finalize": "finalize"},
        )
        graph.add_conditional_edges(
            "crawl_pages",
            self._budget_router("preprocess_content"),
            {"preprocess_content": "preprocess_content", "finalize": "finalize"},
        )
        graph.add_conditional_edges(
            "preprocess_content",
            self._budget_router("extract_intelligence"),
            {"extract_intelligence": "extract_intelligence", "finalize": "finalize"},
        )
        graph.add_conditional_edges(
            "extract_intelligence",
            self._budget_router("evaluate_completeness"),
            {"evaluate_completeness": "evaluate_completeness", "finalize": "finalize"},
        )
        graph.add_conditional_edges(
            "evaluate_completeness",
            self._route_after_evaluate,
            {
                "crawl_more": "select_pages",
                "tavily_enrich": "enrich_linkedin",
                "finalize": "finalize",
            },
        )
        graph.add_edge("enrich_linkedin", "finalize")
        graph.add_edge("finalize", END)
        return graph.compile()

    async def run_domain(
        self,
        raw_domain: str,
        *,
        max_pages: int | None = None,
        on_event: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
    ) -> ResearchResult:
        """Execute the adaptive LangGraph workflow for a single domain."""
        page_limit = max_pages or self._settings.MAX_PAGES_PER_DOMAIN
        norm_key = raw_domain.strip().lower()
        self._budgets_by_domain[norm_key] = LLMRequestBudget(max_requests=self._max_llm_requests)
        if on_event is not None:
            self._event_callbacks[norm_key] = on_event
        initial_state: ResearchGraphState = {
            "domain": raw_domain,
            "max_pages": page_limit,
            "max_steps": self._max_steps,
            "timeout_budget_s": self._timeout_budget_s,
            "started_mono": time.monotonic(),
            "started_at": datetime.now(UTC),
            "step_count": 0,
            "crawl_round": 0,
            "homepage_success": False,
            "all_discovered_pages": [],
            "selected_pages": [],
            "visited_urls": [],
            "crawled_pages": [],
            "last_crawled_count": 0,
            "last_preprocessed_signature": "",
            "preprocessed": None,
            "intelligence": None,
            "token_usage": TokenUsage(estimated_search_cost_usd=0.0),
            "hallucinations_stripped": 0,
            "missing_needs": [],
            "next_action": "finalize",
            "stop_reason": None,
            "warnings": [],
            "error": None,
            "execution_trace": [],
            "final_result": None,
        }
        try:
            final_state = await self._graph.ainvoke(initial_state)
            if final_state.get("final_result") is not None:
                return final_state["final_result"]
            raise RuntimeError("Workflow finished without producing final_result.")
        except Exception as exc:
            logger.exception("Adaptive workflow failed", extra={"domain": raw_domain})
            return ResearchResult(
                domain=raw_domain,
                status=DomainStatus.FAILED,
                duration_ms=int((time.monotonic() - initial_state["started_mono"]) * 1000),
                error=StructuredError(
                    error_code="WORKFLOW_ERROR",
                    message=str(exc),
                    stage="agent",
                    domain=raw_domain,
                    retryable=False,
                ),
                started_at=initial_state["started_at"],
                completed_at=datetime.now(UTC),
            )
        finally:
            self._budgets_by_domain.pop(norm_key, None)
            self._event_callbacks.pop(norm_key, None)
            await self._close_context(raw_domain)
