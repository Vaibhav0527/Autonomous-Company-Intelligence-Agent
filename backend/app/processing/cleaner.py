"""HTML cleaning, hidden-content removal, and contact/leadership preservation."""

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import trafilatura
from bs4 import BeautifulSoup, Tag

_EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}\b")
_LINKEDIN_RE = re.compile(
    r"https?://(?:www\.)?linkedin\.com/(?P<kind>in|company)/[A-Za-z0-9\-_%]+/?",
    re.IGNORECASE,
)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200d\ufeff]")

_IGNORED_EMAIL_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js")
_IGNORED_EMAIL_DOMAINS = frozenset({"example.com", "example.org", "sentry.io", "wixpress.com"})

_NON_VISIBLE_TAGS = ("script", "style", "noscript", "svg", "iframe", "canvas", "template")
_CHROME_BOILERPLATE_MARKERS = re.compile(
    r"(?:cookie|consent|gdpr|onetrust|cookiebot|cybot|newsletter-popup|"
    r"modal-backdrop|breadcrumb|skip-to-content|social-share)",
    re.IGNORECASE,
)
_TESTIMONIAL_MARKERS = re.compile(
    r"(?:testimonial|quote|review|customer-story|case-study)",
    re.IGNORECASE,
)
_HIDDEN_STYLE_RE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\s*;|$)",
    re.IGNORECASE,
)
_LEADERSHIP_ROLE_RE = re.compile(
    r"\b(?:CEO|CTO|COO|CFO|CPO|CMO|CRO|President|Co-Founder|Founder|"
    r"Chief\s+\w+\s+Officer|VP\s+of\s+\w+|Vice\s+President|Head\s+of\s+\w+)\b",
    re.IGNORECASE,
)
_PERSON_NAME_RE = re.compile(r"\b[A-Z][a-zA-Z'\-]+(?:\s+[A-Z][a-zA-Z'\-]+){1,3}\b")


@dataclass
class CleanedPageArtifacts:
    """Intermediate cleaned output for a single crawled HTML page."""

    url: str
    title: str | None
    cleaned_text: str
    sections: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    linkedin_profile_urls: list[str] = field(default_factory=list)
    linkedin_company_urls: list[str] = field(default_factory=list)
    leadership_snippets: list[str] = field(default_factory=list)
    raw_html_chars: int = 0
    extraction_method: str = "trafilatura+bs4"

    @property
    def linkedin_urls(self) -> list[str]:
        """Combined deduplicated LinkedIn URLs (profiles first, then company pages)."""
        return [*self.linkedin_profile_urls, *self.linkedin_company_urls]


def _sanitize_untrusted_text(text: str) -> str:
    """Strip control/zero-width characters and normalize whitespace safely."""
    cleaned = _CONTROL_CHARS_RE.sub("", text)
    lines = [" ".join(line.split()) for line in cleaned.splitlines()]
    return "\n".join(line for line in lines if line)


def _strip_non_visible_elements(soup: BeautifulSoup) -> None:
    """Remove scripts, styles, templates, and all hidden elements/subtrees FIRST."""
    for tag in soup.find_all(_NON_VISIBLE_TAGS):
        tag.decompose()

    for tag in list(soup.find_all(True)):
        if not isinstance(tag, Tag) or tag.attrs is None:
            continue
        if tag.name in ("html", "body"):
            continue
        if tag.has_attr("hidden") or str(tag.get("aria-hidden", "")).lower() == "true":
            tag.decompose()
            continue
        style = str(tag.get("style", ""))
        if style and _HIDDEN_STYLE_RE.search(style):
            tag.decompose()


def extract_emails_from_html(
    soup: BeautifulSoup,
    *,
    seed_mailto_links: list[str] | None = None,
) -> list[str]:
    """Deterministically extract public emails from visible mailto links and visible text."""
    seen: set[str] = set()
    emails: list[str] = []

    def _add_email(candidate: str) -> None:
        normalized = candidate.strip().lower().rstrip(".,;:")
        if not normalized or "@" not in normalized:
            return
        if normalized.endswith(_IGNORED_EMAIL_EXTENSIONS):
            return
        domain_part = normalized.split("@", 1)[1]
        if domain_part in _IGNORED_EMAIL_DOMAINS:
            return
        if normalized not in seen:
            seen.add(normalized)
            emails.append(normalized)

    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        if href.lower().startswith("mailto:"):
            addr = href[7:].split("?", 1)[0]
            _add_email(addr)

    visible = soup.get_text(" ", strip=True)
    for match in _EMAIL_RE.findall(visible):
        _add_email(match)

    # Ignore seed_mailto_links when not present in visible DOM to prevent hidden-content leaks.
    _ = seed_mailto_links
    return emails


def extract_linkedin_urls_from_html(
    soup: BeautifulSoup,
    base_url: str,
    *,
    seed_linkedin_links: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Extract and separate LinkedIn individual (/in/) and company (/company/) URLs."""
    seen_profiles: set[str] = set()
    profiles: list[str] = []
    seen_companies: set[str] = set()
    companies: list[str] = []

    def _add_li(raw_url: str) -> None:
        match = _LINKEDIN_RE.search(raw_url)
        if not match:
            return
        kind = match.group("kind").lower()
        parsed = urlparse(match.group(0))
        clean = f"https://www.linkedin.com{parsed.path.rstrip('/')}"
        key = clean.lower()
        if kind == "in":
            if key not in seen_profiles:
                seen_profiles.add(key)
                profiles.append(clean)
        elif key not in seen_companies:
            seen_companies.add(key)
            companies.append(clean)

    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        if "linkedin.com" in href.lower():
            _add_li(urljoin(base_url, href))

    # Ignore seed_linkedin_links when not present in visible DOM to prevent hidden-content leaks.
    _ = seed_linkedin_links
    return profiles, companies


def _is_inside_testimonial(tag: Tag) -> bool:
    """Return True if tag, ancestor, or parent card is a quote/testimonial container."""
    if tag.name in ("html", "body", "main"):
        return False
    current: Tag | None = tag
    for depth in range(5):
        if current is None or not isinstance(current, Tag):
            break
        if current.name in ("blockquote", "q"):
            return True
        classes = " ".join(str(c) for c in (current.get("class") or []))
        elem_id = str(current.get("id") or "")
        if _TESTIMONIAL_MARKERS.search(f"{classes} {elem_id}"):
            return True
        # If an immediate parent card (div/li/article, < 500 chars) contains a quote,
        # treat attribution children inside that card as testimonial attribution.
        if depth == 1 and current.name in ("div", "li", "article"):
            parent_text = " ".join(current.get_text(" ", strip=True).split())
            if len(parent_text) <= 500 and any(q in parent_text for q in ('"', "“", "”")):
                return True
        current = current.parent if isinstance(current.parent, Tag) else None
    return False


def _extract_leadership_relationships(soup: BeautifulSoup, base_url: str) -> list[str]:
    """Preserve visible person + role + LinkedIn profile associations, excluding quotes."""
    # Work on a copy with all testimonial/quote subtrees removed so parent containers
    # cannot inherit leadership-like text from nested testimonial descendants.
    leadership_soup = BeautifulSoup(str(soup), "html.parser")
    for tag in list(leadership_soup.find_all(True)):
        if isinstance(tag, Tag) and tag.attrs is not None and _is_inside_testimonial(tag):
            tag.decompose()

    snippets: list[str] = []
    seen: set[str] = set()

    # Check leaf-most card containers first so outer wrappers don't swallow individual cards.
    candidates = leadership_soup.find_all(
        ["p", "li", "tr", "figcaption", "article", "div", "section"]
    )
    for container in candidates:
        if not isinstance(container, Tag):
            continue
        # Skip containers that wrap multiple sub-cards with leadership roles.
        child_role_divs = [
            child
            for child in container.find_all(["div", "li", "article"], recursive=False)
            if _LEADERSHIP_ROLE_RE.search(child.get_text(" ", strip=True))
        ]
        if len(child_role_divs) > 1:
            continue

        text = " ".join(container.get_text(" ", strip=True).split())
        if not (10 <= len(text) <= 240):
            continue
        if any(q in text for q in ('"', "“", "”")):
            continue
        if not _LEADERSHIP_ROLE_RE.search(text) or not _PERSON_NAME_RE.search(text):
            continue

        profiles, _ = extract_linkedin_urls_from_html(container, base_url)
        entry = f"{text} ({profiles[0]})" if profiles else text
        key = entry.lower()
        if key not in seen:
            seen.add(key)
            snippets.append(entry)

    # Also inspect visible image alt captions in non-testimonial regions.
    for img in leadership_soup.find_all("img", alt=True):
        if not isinstance(img, Tag):
            continue
        alt_text = " ".join(str(img.get("alt") or "").split())
        if not (10 <= len(alt_text) <= 200) or any(q in alt_text for q in ('"', "“", "”")):
            continue
        if _LEADERSHIP_ROLE_RE.search(alt_text) and _PERSON_NAME_RE.search(alt_text):
            key = alt_text.lower()
            if key not in seen:
                seen.add(key)
                snippets.append(alt_text)

    return snippets[:25]


def _strip_chrome_boilerplate(soup: BeautifulSoup) -> None:
    """Remove cookie banners, dialogs, and navigation/footer chrome after signal preservation."""
    for tag in list(soup.find_all(True)):
        if not isinstance(tag, Tag) or tag.attrs is None:
            continue
        if tag.name in ("html", "body"):
            continue
        role = str(tag.get("role", "")).lower()
        classes = " ".join(str(c) for c in (tag.get("class") or []))
        elem_id = str(tag.get("id") or "")
        marker_text = f"{classes} {elem_id}"
        if (
            role in ("banner", "navigation", "dialog")
            or tag.name in ("nav", "footer")
            or _CHROME_BOILERPLATE_MARKERS.search(marker_text)
        ):
            tag.decompose()


def _extract_bs4_structured_sections(soup: BeautifulSoup) -> list[str]:
    """Fallback & structural extractor preserving headings, paragraphs, and list items."""
    root = soup.find("main") or soup.find("article") or soup.body or soup
    sections: list[str] = []
    seen: set[str] = set()

    for elem in root.find_all(["h1", "h2", "h3", "h4", "p", "li", "dt", "dd"]):
        text = " ".join(elem.get_text(" ", strip=True).split())
        if len(text) < 4:
            continue
        if elem.name in ("h1", "h2", "h3", "h4"):
            formatted = f"## {text}"
        elif elem.name == "li":
            formatted = f"- {text}"
        else:
            formatted = text

        key = formatted.lower()
        if key not in seen:
            seen.add(key)
            sections.append(formatted)

    return sections


def clean_html_document(
    html: str,
    url: str,
    *,
    title: str | None = None,
    seed_mailto_links: list[str] | None = None,
    seed_linkedin_links: list[str] | None = None,
) -> CleanedPageArtifacts:
    """Clean raw HTML: strip hidden nodes first, preserve visible signals, then strip chrome."""
    raw_len = len(html)
    soup = BeautifulSoup(html, "html.parser")

    if title is None and soup.title and soup.title.string:
        title = " ".join(soup.title.string.split()) or None

    # Step 1: Remove hidden, script, style, SVG, and template elements FIRST.
    _strip_non_visible_elements(soup)

    # Step 2: Preserve visible contact info, separated LinkedIn URLs, and leadership cards
    # BEFORE removing footer/nav chrome.
    emails = extract_emails_from_html(soup, seed_mailto_links=seed_mailto_links)
    profile_urls, company_urls = extract_linkedin_urls_from_html(
        soup,
        url,
        seed_linkedin_links=seed_linkedin_links,
    )
    leadership_snippets = _extract_leadership_relationships(soup, url)

    # Step 3: Strip cookie banners, nav, and footer boilerplate.
    _strip_chrome_boilerplate(soup)
    cleaned_html = str(soup)

    # Step 4: Extract main prose with Trafilatura, plus BS4 structured fallback.
    heading_texts_lower = {
        " ".join(h.get_text(" ", strip=True).split()).lower()
        for h in soup.find_all(["h1", "h2", "h3", "h4"])
        if h.get_text(" ", strip=True)
    }
    trafilatura_text = trafilatura.extract(
        cleaned_html,
        url=url,
        include_comments=False,
        include_tables=True,
        include_links=False,
        favor_recall=True,
        output_format="txt",
    )
    bs4_sections = _extract_bs4_structured_sections(soup)

    sections: list[str] = []
    if trafilatura_text and len(trafilatura_text.strip()) >= 80:
        method = "trafilatura+bs4"
        for block in trafilatura_text.splitlines():
            sanitized = _sanitize_untrusted_text(block)
            if sanitized:
                if sanitized.lower() in heading_texts_lower and not sanitized.startswith("## "):
                    sanitized = f"## {sanitized}"
                sections.append(sanitized)
    else:
        method = "bs4_fallback"
        for sec in bs4_sections:
            sanitized = _sanitize_untrusted_text(sec)
            if sanitized:
                sections.append(sanitized)

    joined_lower = "\n".join(sections).lower()
    for snippet in leadership_snippets:
        sanitized_snippet = _sanitize_untrusted_text(snippet)
        if sanitized_snippet and sanitized_snippet.lower() not in joined_lower:
            sections.append(f"Leadership: {sanitized_snippet}")

    missing_emails = [e for e in emails if e.lower() not in joined_lower]
    if missing_emails:
        sections.append(f"Public Contact Emails: {', '.join(missing_emails)}")

    cleaned_text = "\n\n".join(sections)
    return CleanedPageArtifacts(
        url=url,
        title=title,
        cleaned_text=cleaned_text,
        sections=sections,
        emails=emails,
        linkedin_profile_urls=profile_urls,
        linkedin_company_urls=company_urls,
        leadership_snippets=leadership_snippets,
        raw_html_chars=raw_len,
        extraction_method=method,
    )
