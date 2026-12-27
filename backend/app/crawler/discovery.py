"""Dynamic relevant-page discovery and semantic URL categorization."""

import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup

from backend.app.schemas.common import PageCategory
from backend.app.schemas.domain import DiscoveredPage

_EXCLUDED_EXTENSIONS = frozenset(
    {
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".svg",
        ".webp",
        ".ico",
        ".css",
        ".js",
        ".mjs",
        ".json",
        ".xml",
        ".zip",
        ".tar",
        ".gz",
        ".mp4",
        ".mp3",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
    }
)

_NOISE_PATH_KEYWORDS = (
    "/login",
    "/signin",
    "/sign-in",
    "/signup",
    "/sign-up",
    "/register",
    "/auth",
    "/oauth",
    "/privacy",
    "/terms",
    "/cookie",
    "/legal",
    "/gdpr",
    "/security-policy",
    "/wp-json",
    "/feed",
)

_CATEGORY_RULES: tuple[tuple[PageCategory, float, tuple[str, ...]], ...] = (
    (PageCategory.ABOUT, 0.95, ("about", "company", "who-we-are", "our-story", "mission")),
    (PageCategory.TEAM, 0.95, ("team", "leadership", "founders", "people", "executives")),
    (PageCategory.CONTACT, 0.90, ("contact", "get-in-touch", "reach-us", "support", "sales")),
    (PageCategory.PRICING, 0.80, ("pricing", "plans", "enterprise")),
    (PageCategory.PRODUCT, 0.75, ("product", "platform", "features", "solutions", "overview")),
    (PageCategory.CUSTOMERS, 0.70, ("customers", "case-studies", "use-cases")),
    (PageCategory.CAREERS, 0.55, ("careers", "jobs", "hiring")),
    (PageCategory.BLOG, 0.40, ("blog", "news", "press", "announcements")),
)


def _canonicalize_url(raw_url: str) -> str | None:
    """Normalize URL by stripping fragment and trailing slash (except root)."""
    parsed = urlparse(raw_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    lower_path = path.lower()
    if any(lower_path.endswith(ext) for ext in _EXCLUDED_EXTENSIONS):
        return None
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, "", parsed.query, ""))


def is_same_company_domain(candidate_url: str, root_domain: str) -> bool:
    """Return True if candidate_url belongs to root_domain or www.root_domain."""
    host = (urlparse(candidate_url).hostname or "").lower().rstrip(".")
    normalized_root = root_domain.lower().rstrip(".")
    return host in {normalized_root, f"www.{normalized_root}"}


def categorize_url(url: str, anchor_text: str | None = None) -> tuple[PageCategory, float]:
    """Classify a candidate URL and assign a discovery priority score in [0, 1]."""
    parsed = urlparse(url)
    path = (parsed.path or "/").lower()

    if path in ("", "/"):
        return PageCategory.HOME, 1.0

    if any(noise in path for noise in _NOISE_PATH_KEYWORDS):
        return PageCategory.OTHER, 0.05

    combined = f"{path} {(anchor_text or '').lower()}"
    for category, score, keywords in _CATEGORY_RULES:
        if any(kw in combined for kw in keywords):
            # Prefer shallow paths (e.g. /about over /blog/2024/about-something)
            depth = len([seg for seg in path.split("/") if seg])
            depth_penalty = min(0.15, max(0, depth - 1) * 0.05)
            return category, round(max(0.1, score - depth_penalty), 3)

    depth = len([seg for seg in path.split("/") if seg])
    if depth == 1:
        return PageCategory.OTHER, 0.35
    return PageCategory.OTHER, 0.20


def discover_links_from_html(
    html: str,
    base_url: str,
    domain: str,
    *,
    max_pages: int = 10,
) -> list[DiscoveredPage]:
    """Extract, filter, categorize, and rank internal links from rendered HTML."""
    soup = BeautifulSoup(html, "html.parser")
    by_url: dict[str, DiscoveredPage] = {}

    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue

        resolved = urljoin(base_url, href)
        canonical = _canonicalize_url(resolved)
        if not canonical or not is_same_company_domain(canonical, domain):
            continue

        anchor_text = " ".join(anchor.get_text(" ", strip=True).split()) or None
        category, score = categorize_url(canonical, anchor_text)
        if score < 0.15:
            continue

        existing = by_url.get(canonical)
        if existing is None or score > existing.priority_score:
            by_url[canonical] = DiscoveredPage(
                url=canonical,
                domain=domain,
                category=category,
                priority_score=score,
                anchor_text=anchor_text[:120] if anchor_text else None,
                discovered_from="homepage",
            )

    ranked = sorted(by_url.values(), key=lambda p: p.priority_score, reverse=True)
    return ranked[:max_pages]


def parse_sitemap_urls(
    sitemap_xml: str,
    domain: str,
    *,
    max_urls: int = 50,
) -> list[DiscoveredPage]:
    """Parse <loc> URLs from a sitemap.xml document and rank relevant pages."""
    if not sitemap_xml.strip():
        return []
    try:
        root = ET.fromstring(sitemap_xml)
    except ET.ParseError:
        return []

    discovered: dict[str, DiscoveredPage] = {}
    for elem in root.iter():
        if not elem.tag.endswith("loc") or not elem.text:
            continue
        canonical = _canonicalize_url(elem.text.strip())
        if not canonical or not is_same_company_domain(canonical, domain):
            continue
        category, score = categorize_url(canonical)
        if score < 0.35:
            continue
        if canonical not in discovered:
            discovered[canonical] = DiscoveredPage(
                url=canonical,
                domain=domain,
                category=category,
                priority_score=score,
                discovered_from="sitemap",
            )
        if len(discovered) >= max_urls:
            break

    return sorted(discovered.values(), key=lambda p: p.priority_score, reverse=True)


def merge_discovered_pages(
    *page_lists: list[DiscoveredPage],
    max_pages: int,
) -> list[DiscoveredPage]:
    """Merge and deduplicate discovered pages, keeping highest priority scores."""
    by_url: dict[str, DiscoveredPage] = {}
    for pages in page_lists:
        for page in pages:
            key = str(page.url)
            existing = by_url.get(key)
            if existing is None or page.priority_score > existing.priority_score:
                by_url[key] = page

    ranked = sorted(by_url.values(), key=lambda p: p.priority_score, reverse=True)
    return ranked[:max_pages]
