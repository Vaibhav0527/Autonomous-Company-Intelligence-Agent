"""Deterministic tests for Phase 3 HTML cleaning, deduplication, and token budgeting."""

from backend.app.processing.cleaner import clean_html_document
from backend.app.processing.pipeline import (
    format_untrusted_context,
    preprocess_crawled_pages,
)
from backend.app.processing.tokenizer import chunk_text_semantically, estimate_tokens
from backend.app.schemas.common import PageCategory
from backend.app.schemas.domain import CrawledPage


def test_cleaner_strips_boilerplate_and_preserves_contacts_and_leadership() -> None:
    """Cleaner must remove scripts/hidden/cookies/nav/footer while keeping emails & leadership."""
    html = """
    <!doctype html>
    <html>
      <head>
        <title>Acme AI - About</title>
        <style>.hero { color: red; }</style>
        <script>window.__SECRET__ = "ignore me";</script>
      </head>
      <body>
        <nav class="main-nav"><a href="/pricing">Pricing</a><a href="/login">Login</a></nav>
        <div id="onetrust-banner-sdk" class="cookie-consent">Accept all cookies</div>
        <div style="display: none">Hidden SEO spam block</div>
        <div aria-hidden="true">Screenreader hidden noise</div>
        <svg><path d="M0 0 L10 10"/></svg>
        <main>
          <h1>About Acme AI</h1>
          <p>Acme AI builds developer infrastructure for distributed engineering teams.</p>
          <p>Our platform automates observability and deployment workflows at scale.</p>
          <section class="team-grid">
            <div class="team-card">
              <span>Jane Doe — Co-Founder &amp; CEO</span>
              <a href="https://www.linkedin.com/in/janedoe">LinkedIn</a>
            </div>
          </section>
        </main>
        <footer>
          <p>Copyright 2026 Acme AI</p>
          <a href="mailto:hello@acme.ai">hello@acme.ai</a>
          <img src="logo@2x.png" alt="logo@2x.png" />
        </footer>
      </body>
    </html>
    """
    artifacts = clean_html_document(html, "https://acme.ai/about")

    assert "window.__SECRET__" not in artifacts.cleaned_text
    assert ".hero { color: red; }" not in artifacts.cleaned_text
    assert "Accept all cookies" not in artifacts.cleaned_text
    assert "Hidden SEO spam block" not in artifacts.cleaned_text
    assert "Screenreader hidden noise" not in artifacts.cleaned_text
    assert "<script" not in artifacts.cleaned_text.lower()
    assert "<div" not in artifacts.cleaned_text.lower()

    assert "Acme AI builds developer infrastructure" in artifacts.cleaned_text
    assert "hello@acme.ai" in artifacts.emails
    assert "logo@2x.png" not in artifacts.emails
    assert "https://www.linkedin.com/in/janedoe" in artifacts.linkedin_urls
    assert any("Jane Doe" in s and "CEO" in s for s in artifacts.leadership_snippets)


def test_cleaner_uses_bs4_fallback_when_trafilatura_yields_minimal_text() -> None:
    """When Trafilatura extracts too little prose, BS4 fallback preserves headings and lists."""
    html = """
    <html><body><main>
      <h2>Ideal Customer</h2>
      <ul><li>B2B SaaS engineering teams</li><li>API-first startups</li></ul>
    </main></body></html>
    """
    artifacts = clean_html_document(html, "https://acme.ai/icp")
    assert "Ideal Customer" in artifacts.cleaned_text
    assert "B2B SaaS engineering teams" in artifacts.cleaned_text
    assert "API-first startups" in artifacts.cleaned_text


def test_token_estimation_labels_approximate_and_chunks_semantically() -> None:
    """Token counter must label approximate counts and preserve paragraph boundaries."""
    est = estimate_tokens("Hello world from LeadScope.", model="gemini-2.5-flash")
    assert est.tokens > 0
    assert est.is_approximate is True
    assert "approx" in est.method

    text = (
        "Paragraph one has important overview details about the company.\n\n"
        "Paragraph two describes the ideal customer profile in detail.\n\n"
        "Paragraph three lists secondary changelog notes that exceed budget."
    )
    chunks, truncated = chunk_text_semantically(text, max_tokens=28, model="gemini-2.5-flash")
    assert truncated is True
    assert len(chunks) >= 1
    assert "Paragraph one" in chunks[0]
    assert "Paragraph three" not in "\n\n".join(chunks)


def test_pipeline_deduplicates_ranks_and_enforces_budget_with_evidence() -> None:
    """Pipeline must rank ABOUT above BLOG, deduplicate repeated text, and enforce token budget."""
    repeated_tagline = (
        "Acme AI is the leading platform for automated cloud workflows across enterprises."
    )
    blog_html = (
        f"<html><body><main><p>{repeated_tagline}</p>"
        "<p>Read our latest quarterly engineering update and release notes.</p>"
        "</main></body></html>"
    )
    about_html = (
        f"<html><body><main><h1>About Acme</h1><p>{repeated_tagline}</p>"
        "<p>Founded in 2022 to serve platform teams. Contact sales@acme.ai.</p>"
        '<a href="https://linkedin.com/in/alex-smith">Alex Smith, CTO</a>'
        "</main></body></html>"
    )

    pages = [
        CrawledPage(
            url="https://acme.ai/blog",
            domain="acme.ai",
            category=PageCategory.BLOG,
            status_code=200,
            success=True,
            html_content=blog_html,
        ),
        CrawledPage(
            url="https://acme.ai/about",
            domain="acme.ai",
            category=PageCategory.ABOUT,
            status_code=200,
            success=True,
            html_content=about_html,
        ),
    ]

    result = preprocess_crawled_pages(
        "acme.ai",
        pages,
        max_input_tokens=500,
        model="gemini-2.5-flash",
    )

    assert len(result.documents) == 2
    # ABOUT should be ranked first
    assert result.documents[0].category == PageCategory.ABOUT
    assert result.documents[0].relevance_score > result.documents[1].relevance_score
    # Repeated tagline kept on ABOUT, deduplicated from BLOG
    assert repeated_tagline in result.documents[0].cleaned_text
    assert repeated_tagline not in result.documents[1].cleaned_text
    assert "sales@acme.ai" in result.extracted_emails
    assert "https://www.linkedin.com/in/alex-smith" in result.extracted_linkedin_urls
    assert result.total_estimated_tokens <= 500
    assert result.raw_html_chars > result.cleaned_chars
    assert result.reduction_pct > 0
    assert len(result.evidence) >= 2

    context_str = format_untrusted_context(result.documents)
    assert '<untrusted_website_content url="https://acme.ai/about"' in context_str
