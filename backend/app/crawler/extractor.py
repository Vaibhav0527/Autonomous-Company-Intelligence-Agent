"""Lightweight HTML signal extraction (titles, regions, mailto, LinkedIn, visible text)."""

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

_LINKEDIN_RE = re.compile(
    r"https?://(?:www\.)?linkedin\.com/(?:in|company)/[A-Za-z0-9\-_%]+/?",
    re.IGNORECASE,
)


@dataclass
class PageSignals:
    """Structured signals extracted from a rendered HTML page."""

    source_url: str
    title: str | None = None
    meta_description: str | None = None
    visible_text: str | None = None
    html_regions: dict[str, str] = field(default_factory=dict)
    mailto_links: list[str] = field(default_factory=list)
    linkedin_links: list[str] = field(default_factory=list)


def extract_page_signals(
    html: str,
    source_url: str,
    *,
    max_visible_chars: int = 12000,
    max_region_chars: int = 4000,
) -> PageSignals:
    """Extract page title, meta description, HTML regions, mailto, LinkedIn, and visible text."""
    soup = BeautifulSoup(html, "html.parser")

    title: str | None = None
    if soup.title and soup.title.string:
        title = " ".join(soup.title.string.split()) or None

    meta_description: str | None = None
    meta_tag = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    if meta_tag and meta_tag.get("content"):
        meta_description = " ".join(str(meta_tag["content"]).split()) or None

    mailto_seen: set[str] = set()
    mailto_links: list[str] = []
    linkedin_seen: set[str] = set()
    linkedin_links: list[str] = []

    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        if not href:
            continue
        lower_href = href.lower()
        if lower_href.startswith("mailto:"):
            email_part = href[7:].split("?", 1)[0].strip().lower()
            if email_part and "@" in email_part and email_part not in mailto_seen:
                mailto_seen.add(email_part)
                mailto_links.append(email_part)
            continue

        resolved = urljoin(source_url, href)
        match = _LINKEDIN_RE.search(resolved)
        if match:
            parsed = urlparse(match.group(0))
            clean_li = f"https://www.linkedin.com{parsed.path.rstrip('/')}"
            if clean_li.lower() not in linkedin_seen:
                linkedin_seen.add(clean_li.lower())
                linkedin_links.append(clean_li)

    # Extract useful structural HTML regions before stripping scripts/styles.
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()

    html_regions: dict[str, str] = {}
    for region_name in ("header", "main", "footer"):
        region_tag = soup.find(region_name)
        if region_tag is not None:
            region_text = " ".join(region_tag.get_text(" ", strip=True).split())
            if region_text:
                html_regions[region_name] = region_text[:max_region_chars]

    body = soup.body or soup
    visible_raw = " ".join(body.get_text(" ", strip=True).split())
    visible_text = visible_raw[:max_visible_chars] if visible_raw else None

    return PageSignals(
        source_url=source_url,
        title=title,
        meta_description=meta_description,
        visible_text=visible_text,
        html_regions=html_regions,
        mailto_links=mailto_links,
        linkedin_links=linkedin_links,
    )
