"""Content preprocessing pipeline: deduplication, relevance ranking, and token budgeting."""

from collections.abc import Sequence
from dataclasses import dataclass, field

from backend.app.core.config import Settings, get_settings
from backend.app.crawler.playwright_crawler import DomainCrawlResult
from backend.app.processing.cleaner import CleanedPageArtifacts, clean_html_document
from backend.app.processing.tokenizer import chunk_text_semantically, estimate_tokens
from backend.app.schemas.common import PageCategory, SourceEvidence
from backend.app.schemas.domain import CleanedDocument, CrawledPage

_CATEGORY_RELEVANCE: dict[PageCategory, float] = {
    PageCategory.ABOUT: 0.95,
    PageCategory.TEAM: 0.95,
    PageCategory.CONTACT: 0.92,
    PageCategory.HOME: 0.90,
    PageCategory.PRICING: 0.80,
    PageCategory.PRODUCT: 0.78,
    PageCategory.CUSTOMERS: 0.72,
    PageCategory.CAREERS: 0.55,
    PageCategory.BLOG: 0.45,
    PageCategory.OTHER: 0.35,
}


@dataclass
class PreprocessingBatchResult:
    """Aggregate preprocessing output and metrics for a single company domain."""

    domain: str
    documents: list[CleanedDocument] = field(default_factory=list)
    raw_html_chars: int = 0
    cleaned_chars: int = 0
    reduction_pct: float = 0.0
    total_estimated_tokens: int = 0
    formatted_context_tokens: int = 0
    token_count_method: str = "approximate_char4"
    token_count_approximate: bool = True
    token_budget: int = 12000
    budget_truncated: bool = False
    extracted_emails: list[str] = field(default_factory=list)
    extracted_linkedin_profile_urls: list[str] = field(default_factory=list)
    extracted_linkedin_company_urls: list[str] = field(default_factory=list)
    extracted_linkedin_urls: list[str] = field(default_factory=list)
    evidence: list[SourceEvidence] = field(default_factory=list)


def score_document_relevance(
    artifacts: CleanedPageArtifacts,
    category: PageCategory,
) -> float:
    """Rank cleaned page relevance to required intelligence extraction fields."""
    score = _CATEGORY_RELEVANCE.get(category, 0.35)
    if artifacts.emails:
        score += 0.04
    if artifacts.leadership_snippets or artifacts.linkedin_profile_urls:
        score += 0.05
    if len(artifacts.cleaned_text) < 80:
        score -= 0.15
    return round(min(1.0, max(0.1, score)), 3)


def _build_page_evidence(
    url: str,
    category: PageCategory,
    artifacts: CleanedPageArtifacts,
) -> list[SourceEvidence]:
    """Create SourceEvidence records without conflating company LinkedIn or bare links."""
    items: list[SourceEvidence] = []
    if artifacts.emails:
        items.append(
            SourceEvidence(
                url=url,
                page_category=category,
                field_name="contact_info.emails",
                excerpt=f"Extracted emails: {', '.join(artifacts.emails[:5])}"[:500],
            )
        )
    # Only emit leadership evidence from verified person+role snippets (never /company/ URLs).
    for snippet in artifacts.leadership_snippets[:10]:
        items.append(
            SourceEvidence(
                url=url,
                page_category=category,
                field_name="leadership",
                excerpt=snippet[:500],
            )
        )
    if artifacts.linkedin_company_urls:
        items.append(
            SourceEvidence(
                url=url,
                page_category=category,
                field_name="company_profile",
                excerpt=f"Company LinkedIn: {', '.join(artifacts.linkedin_company_urls[:3])}"[:500],
            )
        )
    if (
        category in (PageCategory.HOME, PageCategory.ABOUT, PageCategory.PRODUCT)
        and artifacts.cleaned_text
    ):
        items.append(
            SourceEvidence(
                url=url,
                page_category=category,
                field_name="company_overview",
                excerpt=artifacts.cleaned_text[:300],
            )
        )
    return items


def _wrap_untrusted_block(url: str, category: PageCategory, body: str) -> str:
    return (
        f'<untrusted_website_content url="{url}" category="{category.value}">\n'
        f"{body}\n"
        f"</untrusted_website_content>"
    )


def preprocess_crawled_pages(
    domain: str,
    pages: Sequence[CrawledPage],
    *,
    settings: Settings | None = None,
    max_input_tokens: int | None = None,
    model: str | None = None,
) -> PreprocessingBatchResult:
    """Clean, deduplicate, relevance-rank, and strictly token-budget crawled pages."""
    if max_input_tokens is not None and max_input_tokens <= 0:
        raise ValueError(f"max_input_tokens must be greater than 0 (got {max_input_tokens}).")

    cfg = settings or get_settings()
    budget = max_input_tokens if max_input_tokens is not None else cfg.MAX_INPUT_TOKENS
    if budget <= 0:
        raise ValueError(f"Token budget must be greater than 0 (got {budget}).")
    target_model = model or cfg.LLM_MODEL

    successful = [p for p in pages if p.success and p.html_content]
    if not successful:
        return PreprocessingBatchResult(domain=domain, token_budget=budget)

    cleaned_items: list[tuple[CrawledPage, CleanedPageArtifacts, float]] = []
    total_raw_chars = 0
    for page in successful:
        raw_html = page.html_content or ""
        total_raw_chars += len(raw_html)
        effective_url = str(page.final_url or page.url)
        artifacts = clean_html_document(
            raw_html,
            effective_url,
            title=page.title,
            seed_mailto_links=page.mailto_links,
            seed_linkedin_links=page.linkedin_links,
        )
        rel_score = score_document_relevance(artifacts, page.category)
        cleaned_items.append((page, artifacts, rel_score))

    cleaned_items.sort(key=lambda item: item[2], reverse=True)

    seen_paragraphs: set[str] = set()
    documents: list[CleanedDocument] = []
    formatted_blocks: list[str] = []
    all_emails_seen: set[str] = set()
    all_emails: list[str] = []
    all_profiles_seen: set[str] = set()
    all_profiles: list[str] = []
    all_companies_seen: set[str] = set()
    all_companies: list[str] = []
    all_evidence: list[SourceEvidence] = []

    any_truncated = False
    last_method = "approximate_char4"
    last_approx = True

    for page, artifacts, rel_score in cleaned_items:
        for email in artifacts.emails:
            if email not in all_emails_seen:
                all_emails_seen.add(email)
                all_emails.append(email)
        for p_url in artifacts.linkedin_profile_urls:
            if p_url.lower() not in all_profiles_seen:
                all_profiles_seen.add(p_url.lower())
                all_profiles.append(p_url)
        for c_url in artifacts.linkedin_company_urls:
            if c_url.lower() not in all_companies_seen:
                all_companies_seen.add(c_url.lower())
                all_companies.append(c_url)

        page_evidence = _build_page_evidence(artifacts.url, page.category, artifacts)
        all_evidence.extend(page_evidence)

        dedup_sections: list[str] = []
        for sec in artifacts.sections:
            norm = " ".join(sec.lower().split())
            is_short_or_signal = (
                len(norm) < 35
                or sec.startswith(("## ", "Leadership:", "Public Contact Emails:"))
            )
            if is_short_or_signal or norm not in seen_paragraphs:
                if len(norm) >= 35:
                    seen_paragraphs.add(norm)
                dedup_sections.append(sec)

        dedup_text = "\n\n".join(dedup_sections)

        # Account for the complete formatted context including wrappers & document separators.
        current_formatted = "\n\n".join(formatted_blocks)
        empty_wrapper = _wrap_untrusted_block(artifacts.url, page.category, "")
        base_with_wrapper = (
            f"{current_formatted}\n\n{empty_wrapper}" if current_formatted else empty_wrapper
        )
        overhead_tokens = estimate_tokens(base_with_wrapper, target_model).tokens
        available_for_body = budget - overhead_tokens

        if available_for_body <= 0 or not dedup_text:
            chunks: list[str] = []
            doc_truncated = bool(dedup_text)
        else:
            chunks, doc_truncated = chunk_text_semantically(
                dedup_text,
                available_for_body,
                model=target_model,
            )

        # Final strict check on the full formatted context (guards against BPE boundary merges).
        while chunks:
            candidate_body = "\n\n".join(chunks)
            wrapped = _wrap_untrusted_block(artifacts.url, page.category, candidate_body)
            candidate_full = (
                f"{current_formatted}\n\n{wrapped}" if current_formatted else wrapped
            )
            if estimate_tokens(candidate_full, target_model).tokens <= budget:
                break
            chunks.pop()
            doc_truncated = True

        if doc_truncated:
            any_truncated = True

        final_text = "\n\n".join(chunks)
        if final_text:
            formatted_blocks.append(_wrap_untrusted_block(artifacts.url, page.category, final_text))

        token_est = estimate_tokens(final_text, target_model)
        last_method = token_est.method
        last_approx = token_est.is_approximate

        raw_chars = artifacts.raw_html_chars
        cleaned_chars = len(final_text)
        reduction = (
            round(max(0.0, (1.0 - (cleaned_chars / raw_chars)) * 100.0), 2)
            if raw_chars > 0
            else 0.0
        )

        documents.append(
            CleanedDocument(
                url=artifacts.url,
                domain=domain,
                category=page.category,
                title=artifacts.title,
                cleaned_text=final_text,
                char_count=cleaned_chars,
                raw_html_chars=raw_chars,
                reduction_pct=reduction,
                estimated_tokens=token_est.tokens,
                token_count_method=token_est.method,
                token_count_approximate=token_est.is_approximate,
                relevance_score=rel_score,
                truncated=doc_truncated,
                untrusted_source=True,
                content_sections=chunks,
                extracted_emails=artifacts.emails,
                extracted_linkedin_urls=[
                    *artifacts.linkedin_profile_urls,
                    *artifacts.linkedin_company_urls,
                ],
                evidence=page_evidence,
            )
        )

    formatted_context = format_untrusted_context(documents)
    formatted_est = estimate_tokens(formatted_context, target_model)
    total_cleaned_chars = sum(d.char_count for d in documents)
    total_doc_tokens = sum(d.estimated_tokens for d in documents)
    total_reduction = (
        round(max(0.0, (1.0 - (total_cleaned_chars / total_raw_chars)) * 100.0), 2)
        if total_raw_chars > 0
        else 0.0
    )

    return PreprocessingBatchResult(
        domain=domain,
        documents=documents,
        raw_html_chars=total_raw_chars,
        cleaned_chars=total_cleaned_chars,
        reduction_pct=total_reduction,
        total_estimated_tokens=total_doc_tokens,
        formatted_context_tokens=formatted_est.tokens,
        token_count_method=last_method,
        token_count_approximate=last_approx,
        token_budget=budget,
        budget_truncated=any_truncated,
        extracted_emails=all_emails,
        extracted_linkedin_profile_urls=all_profiles,
        extracted_linkedin_company_urls=all_companies,
        extracted_linkedin_urls=[*all_profiles, *all_companies],
        evidence=all_evidence,
    )


def preprocess_crawl_result(
    crawl_result: DomainCrawlResult,
    *,
    settings: Settings | None = None,
    max_input_tokens: int | None = None,
    model: str | None = None,
) -> PreprocessingBatchResult:
    """Preprocess all crawled pages in a DomainCrawlResult."""
    return preprocess_crawled_pages(
        crawl_result.domain,
        crawl_result.crawled_pages,
        settings=settings,
        max_input_tokens=max_input_tokens,
        model=model,
    )


def format_untrusted_context(documents: Sequence[CleanedDocument]) -> str:
    """Wrap cleaned documents in explicit untrusted-data delimiters for future LLM prompts."""
    blocks: list[str] = []
    for doc in documents:
        if not doc.cleaned_text:
            continue
        blocks.append(_wrap_untrusted_block(str(doc.url), doc.category, doc.cleaned_text))
    return "\n\n".join(blocks)
