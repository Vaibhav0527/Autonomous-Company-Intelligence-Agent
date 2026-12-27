"""Unit tests for dynamic page discovery, URL categorization, and sitemap parsing."""

from backend.app.crawler.discovery import (
    categorize_url,
    discover_links_from_html,
    is_same_company_domain,
    merge_discovered_pages,
    parse_sitemap_urls,
)
from backend.app.schemas.common import PageCategory


def test_is_same_company_domain() -> None:
    """Only root domain and www subdomain should match."""
    assert is_same_company_domain("https://postman.com/about", "postman.com") is True
    assert is_same_company_domain("https://www.postman.com/pricing", "postman.com") is True
    assert is_same_company_domain("https://twitter.com/postman", "postman.com") is False
    assert is_same_company_domain("https://evilpostman.com/", "postman.com") is False


def test_categorize_url_prioritizes_high_signal_pages() -> None:
    """About, team, and contact pages should outrank blog and other pages."""
    cat_home, score_home = categorize_url("https://vapi.ai/")
    cat_about, score_about = categorize_url("https://vapi.ai/about")
    cat_contact, score_contact = categorize_url("https://vapi.ai/contact")
    cat_blog, score_blog = categorize_url("https://vapi.ai/blog/launch")

    assert cat_home == PageCategory.HOME
    assert cat_about == PageCategory.ABOUT
    assert cat_contact == PageCategory.CONTACT
    assert cat_blog == PageCategory.BLOG
    assert score_home >= score_about >= score_contact > score_blog


def test_discover_links_from_html_filters_noise_and_external_links() -> None:
    """HTML discovery should exclude assets, mailto, login, and external links."""
    html = """
    <html><body>
      <nav>
        <a href="/about">About Us</a>
        <a href="/pricing/">Pricing</a>
        <a href="https://www.supabase.com/contact">Contact</a>
        <a href="/login">Sign In</a>
        <a href="/assets/logo.png">Logo</a>
        <a href="mailto:hello@supabase.com">Email</a>
        <a href="https://github.com/supabase">GitHub</a>
      </nav>
    </body></html>
    """
    pages = discover_links_from_html(html, "https://supabase.com/", "supabase.com", max_pages=10)
    urls = [str(p.url) for p in pages]

    assert "https://supabase.com/about" in urls
    assert "https://supabase.com/pricing" in urls
    assert "https://www.supabase.com/contact" in urls
    assert all("/login" not in u for u in urls)
    assert all("logo.png" not in u for u in urls)
    assert all("github.com" not in u for u in urls)


def test_parse_sitemap_urls_and_merge() -> None:
    """Sitemap parser should extract relevant URLs and merge cleanly with HTML links."""
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://vapi.ai/about</loc></url>
      <url><loc>https://vapi.ai/team</loc></url>
      <url><loc>https://vapi.ai/privacy</loc></url>
      <url><loc>https://other.com/about</loc></url>
    </urlset>
    """
    sitemap_pages = parse_sitemap_urls(xml, "vapi.ai", max_urls=10)
    sitemap_urls = [str(p.url) for p in sitemap_pages]
    assert "https://vapi.ai/about" in sitemap_urls
    assert "https://vapi.ai/team" in sitemap_urls
    assert all("privacy" not in u for u in sitemap_urls)
    assert all("other.com" not in u for u in sitemap_urls)

    merged = merge_discovered_pages(sitemap_pages, sitemap_pages, max_pages=5)
    assert len(merged) == 2
