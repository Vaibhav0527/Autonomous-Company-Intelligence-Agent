"""Phase 3.1 regression tests for strict token budgets, hidden content, and evidence rules."""

import pytest

from backend.app.cli import main as cli_main
from backend.app.processing.cleaner import clean_html_document
from backend.app.processing.pipeline import format_untrusted_context, preprocess_crawled_pages
from backend.app.processing.tokenizer import chunk_text_semantically, estimate_tokens
from backend.app.schemas.common import PageCategory
from backend.app.schemas.domain import CrawledPage


def test_many_short_paragraphs_strictly_respect_budget() -> None:
    """Hundreds of short paragraphs with separators must never exceed max_tokens."""
    text = "\n\n".join(f"Short line {i}." for i in range(300))
    budget = 120
    chunks, truncated = chunk_text_semantically(text, budget, model="gemini-2.5-flash")
    assert truncated is True
    assert len(chunks) > 0
    joined = "\n\n".join(chunks)
    assert estimate_tokens(joined, "gemini-2.5-flash").tokens <= budget


def test_oversized_paragraph_and_long_unbroken_text_fit_without_exceeding() -> None:
    """Oversized single paragraphs and unbroken strings must truncate cleanly within budget."""
    unbroken = "A" * 4000
    budget = 80
    chunks, truncated = chunk_text_semantically(unbroken, budget, model="gemini-2.5-flash")
    assert truncated is True
    assert len(chunks) == 1
    assert len(chunks[0]) > 0
    assert estimate_tokens("\n\n".join(chunks), "gemini-2.5-flash").tokens <= budget


def test_zero_and_negative_budget_validation() -> None:
    """Zero or negative token budgets must raise ValueError / CLI exit code 2."""
    with pytest.raises(ValueError):
        chunk_text_semantically("hello", -1)

    pages = [
        CrawledPage(
            url="https://acme.ai/",
            domain="acme.ai",
            category=PageCategory.HOME,
            status_code=200,
            success=True,
            html_content="<html><body><main><p>Hello world</p></main></body></html>",
        )
    ]
    with pytest.raises(ValueError):
        preprocess_crawled_pages("acme.ai", pages, max_input_tokens=0)
    with pytest.raises(ValueError):
        preprocess_crawled_pages("acme.ai", pages, max_input_tokens=-10)

    assert cli_main(["--preprocess", "--domains", "acme.ai", "--max-tokens", "0"]) == 2


def test_formatted_context_strictly_within_budget_across_multiple_pages() -> None:
    """Full formatted context including wrappers and separators must stay <= budget."""
    pages = [
        CrawledPage(
            url=f"https://acme.ai/page-{i}",
            domain="acme.ai",
            category=PageCategory.ABOUT if i == 0 else PageCategory.PRODUCT,
            status_code=200,
            success=True,
            html_content=(
                "<html><body><main>"
                + "".join(
                    f"<p>Paragraph {i}-{j} with detailed company context.</p>" for j in range(30)
                )
                + "</main></body></html>"
            ),
        )
        for i in range(4)
    ]

    budget = 500
    result = preprocess_crawled_pages(
        "acme.ai",
        pages,
        max_input_tokens=budget,
        model="gemini-2.5-flash",
    )
    formatted = format_untrusted_context(result.documents)
    actual_formatted_tokens = estimate_tokens(formatted, "gemini-2.5-flash").tokens

    assert result.formatted_context_tokens == actual_formatted_tokens
    assert result.formatted_context_tokens <= budget
    assert result.total_estimated_tokens <= budget
    assert result.budget_truncated is True


def test_hidden_content_and_seed_links_cannot_contaminate_signals() -> None:
    """Hidden elements, scripts, templates, and hidden seeds must never leak into signals."""
    html = """
    <html>
      <head>
        <script>const secret = "script-leak@acme.ai";</script>
        <template><div>template-leak@acme.ai — Fake CEO</div></template>
      </head>
      <body>
        <div hidden><a href="mailto:hidden-attr@acme.ai">Hidden</a></div>
        <div aria-hidden="true">aria-leak@acme.ai</div>
        <div style="display: none">display-none@acme.ai</div>
        <div style="visibility: hidden">visibility-hidden@acme.ai</div>
        <div style="opacity: 0">opacity-zero@acme.ai</div>
        <div style="display:none">
          <div class="nested-visible-child">
            <span>Hidden Parent CEO</span>
            <a href="mailto:nested-parent@acme.ai">Email</a>
            <a href="https://linkedin.com/in/hidden-parent-ceo">LI</a>
          </div>
        </div>
        <main>
          <p>Acme builds cloud databases for engineering teams.</p>
        </main>
        <footer>
          <a href="mailto:visible-footer@acme.ai">visible-footer@acme.ai</a>
        </footer>
      </body>
    </html>
    """
    artifacts = clean_html_document(
        html,
        "https://acme.ai/",
        seed_mailto_links=["hidden-attr@acme.ai", "visible-footer@acme.ai"],
        seed_linkedin_links=["https://www.linkedin.com/in/hidden-parent-ceo"],
    )

    assert artifacts.emails == ["visible-footer@acme.ai"]
    assert "https://www.linkedin.com/in/hidden-parent-ceo" not in artifacts.linkedin_urls
    assert artifacts.leadership_snippets == []


def test_separates_company_vs_profile_linkedin_and_excludes_testimonials() -> None:
    """Company LinkedIn and customer testimonials must not become leadership evidence."""
    html = """
    <html><body><main>
      <p>Acme builds developer tools.</p>
      <blockquote>
        "My biggest regret is not switching to Acme sooner." — Jakob Stein, VP of Engineering
      </blockquote>
      <div class="testimonial-card">
        <span>Sarah Connor, Head of Platform</span>
        <p>"Acme saved us 10 hours a week."</p>
      </div>
      <section class="leadership-section">
        <div class="leader-card">
          <span>Alice Wong — Co-Founder &amp; CEO</span>
          <a href="https://www.linkedin.com/in/alicewong">LinkedIn</a>
        </div>
        <div class="leader-card">
          <span>Bob Patel — Co-Founder &amp; CTO</span>
          <a href="https://www.linkedin.com/in/bobpatel">LinkedIn</a>
        </div>
      </section>
      <a href="https://www.linkedin.com/in/bare-profile-no-role">Random Link</a>
    </main>
    <footer>
      <a href="https://www.linkedin.com/company/acme-corp">Company LinkedIn</a>
    </footer></body></html>
    """
    pages = [
        CrawledPage(
            url="https://acme.ai/about",
            domain="acme.ai",
            category=PageCategory.ABOUT,
            status_code=200,
            success=True,
            html_content=html,
        )
    ]
    result = preprocess_crawled_pages("acme.ai", pages, max_input_tokens=4000)

    assert result.extracted_linkedin_company_urls == ["https://www.linkedin.com/company/acme-corp"]
    assert "https://www.linkedin.com/in/alicewong" in result.extracted_linkedin_profile_urls
    assert "https://www.linkedin.com/in/bobpatel" in result.extracted_linkedin_profile_urls

    leadership_ev = [e for e in result.evidence if e.field_name == "leadership"]
    assert len(leadership_ev) == 2
    excerpts = " ".join(e.excerpt or "" for e in leadership_ev)
    assert "Alice Wong" in excerpts
    assert "Bob Patel" in excerpts
    assert "Jakob Stein" not in excerpts
    assert "Sarah Connor" not in excerpts
    assert "acme-corp" not in excerpts
    assert "bare-profile-no-role" not in excerpts

    company_ev = [e for e in result.evidence if e.field_name == "company_profile"]
    assert len(company_ev) == 1


def test_empty_visible_dom_does_not_reintroduce_hidden_seed_signals() -> None:
    """When visible DOM is empty after stripping hidden nodes, seed links must not leak."""
    html = """
    <html><body>
      <div style="display:none">
        <a href="mailto:hidden-only@acme.ai">Email</a>
        <a href="https://www.linkedin.com/in/hidden-only-ceo">LinkedIn</a>
      </div>
    </body></html>
    """
    artifacts = clean_html_document(
        html,
        "https://acme.ai/",
        seed_mailto_links=["hidden-only@acme.ai"],
        seed_linkedin_links=["https://www.linkedin.com/in/hidden-only-ceo"],
    )
    assert artifacts.emails == []
    assert artifacts.linkedin_urls == []


def test_parent_section_excludes_nested_testimonial_descendant_leadership() -> None:
    """Parent <section> wrapping a testimonial card must produce zero leadership evidence."""
    html = """
    <html><body><main>
      <section>
        <div class="testimonial-card">
          <p>Ravi Singh, CEO</p>
          <p>We love this software.</p>
        </div>
      </section>
    </main></body></html>
    """
    pages = [
        CrawledPage(
            url="https://acme.ai/",
            domain="acme.ai",
            category=PageCategory.HOME,
            status_code=200,
            success=True,
            html_content=html,
        )
    ]
    result = preprocess_crawled_pages("acme.ai", pages, max_input_tokens=4000)
    leadership_ev = [e for e in result.evidence if e.field_name == "leadership"]
    assert leadership_ev == []
    assert result.documents[0].cleaned_text != ""
    assert "Leadership:" not in result.documents[0].cleaned_text
