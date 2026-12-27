"""Dynamic relevant-page discovery and semantic URL categorization."""

import re
import xml.etree.ElementTree as ET
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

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

_SEGMENT_SPLIT_RE = re.compile(r"[-_]+")

# Category base priorities for ranking discovered pages within budget.
_CATEGORY_BASE_PRIORITY: dict[PageCategory, float] = {
    PageCategory.ABOUT: 0.95,
    PageCategory.TEAM: 0.95,
    PageCategory.CONTACT: 0.90,
    PageCategory.PRICING: 0.80,
    PageCategory.PRODUCT: 0.75,
    PageCategory.CUSTOMERS: 0.70,
    PageCategory.CAREERS: 0.60,
    PageCategory.BLOG: 0.45,
}

# Exact token weights per category: (strong_tokens, weak_or_container_tokens)
_CATEGORY_TOKEN_WEIGHTS: dict[PageCategory, tuple[frozenset[str], frozenset[str]]] = {
    PageCategory.ABOUT: (
        frozenset({"about", "who-we-are", "our-story", "story", "mission"}),
        frozenset({"company"}),
    ),
    PageCategory.TEAM: (
        frozenset({"team", "leadership", "founders", "founder", "people", "executives", "board"}),
        frozenset({"teams"}),
    ),
    PageCategory.CONTACT: (
        frozenset({"contact", "contact-us", "get-in-touch", "reach-us", "support", "sales"}),
        frozenset({"help"}),
    ),
    PageCategory.PRICING: (
        frozenset({"pricing", "plans", "enterprise"}),
        frozenset({"cost", "billing"}),
    ),
    PageCategory.PRODUCT: (
        frozenset({"product", "products", "platform", "features", "solutions", "capabilities"}),
        frozenset({"overview", "use-cases"}),
    ),
    PageCategory.CUSTOMERS: (
        frozenset({"customers", "case-studies", "testimonials"}),
        frozenset({"stories"}),
    ),
    PageCategory.CAREERS: (
        frozenset({"careers", "jobs", "hiring"}),
        frozenset({"join"}),
    ),
    PageCategory.BLOG: (
        frozenset({"blog", "news", "press", "media", "newsroom", "announcements"}),
        frozenset({"changelog", "updates"}),
    ),
}


_TRACKING_PARAMS = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid", "ref"})
_PAGINATION_RE = re.compile(r"(?:[?&]page=\d+|/page/\d+/?$)", re.IGNORECASE)


def is_pagination_url(url: str) -> bool:
    """Return True if the URL appears to be a paginated listing."""
    return bool(_PAGINATION_RE.search(url))


def _canonicalize_url(raw_url: str) -> str | None:
    """Normalize URL by stripping fragment, tracking params, and trailing slash."""
    parsed = urlparse(raw_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    lower_path = path.lower()
    if any(lower_path.endswith(ext) for ext in _EXCLUDED_EXTENSIONS):
        return None
    clean_query = ""
    if parsed.query:
        filtered_pairs = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
        ]
        clean_query = urlencode(sorted(filtered_pairs))
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, "", clean_query, ""))


def is_same_company_domain(candidate_url: str, root_domain: str) -> bool:
    """Return True if candidate_url belongs to root_domain or www.root_domain."""
    host = (urlparse(candidate_url).hostname or "").lower().rstrip(".")
    normalized_root = root_domain.lower().rstrip(".")
    return host in {normalized_root, f"www.{normalized_root}"}


def categorize_url(url: str, anchor_text: str | None = None) -> tuple[PageCategory, float]:
    """Classify a candidate URL using segment-positional and token-specificity scoring."""
    parsed = urlparse(url)
    path = (parsed.path or "/").lower()

    if path in ("", "/"):
        return PageCategory.HOME, 1.0

    if any(noise in path for noise in _NOISE_PATH_KEYWORDS):
        return PageCategory.OTHER, 0.05

    segments = [seg for seg in path.split("/") if seg]
    anchor_tokens = set(_SEGMENT_SPLIT_RE.split((anchor_text or "").lower()))

    scores: dict[PageCategory, float] = {}
    num_segments = len(segments)
    for idx, seg in enumerate(segments):
        is_leaf = idx == num_segments - 1
        # Leaf segments carry higher specificity than parent container segments.
        pos_weight = 0.55 + 0.45 * ((idx + 1) / num_segments)
        seg_tokens = set(_SEGMENT_SPLIT_RE.split(seg))

        for category, (strong_tokens, weak_tokens) in _CATEGORY_TOKEN_WEIGHTS.items():
            matched_weight = 0.0
            if seg in strong_tokens or (seg_tokens & strong_tokens):
                matched_weight = 1.0
            elif seg in weak_tokens or (seg_tokens & weak_tokens):
                # Container/plural tokens (like "company" in /company/careers or
                # "teams" in /solutions/innovation-teams) score lower when not a standalone root.
                matched_weight = 0.85 if (is_leaf and num_segments == 1) else 0.45

            if matched_weight > 0.0:
                candidate_score = matched_weight * pos_weight
                if candidate_score > scores.get(category, 0.0):
                    scores[category] = candidate_score

    # Add modest anchor-text signal as a tie-breaker or fallback.
    if anchor_tokens:
        for category, (strong_tokens, _) in _CATEGORY_TOKEN_WEIGHTS.items():
            if anchor_tokens & strong_tokens:
                scores[category] = scores.get(category, 0.0) + 0.15

    if scores:
        best_category = max(
            scores,
            key=lambda cat: (round(scores[cat], 4), _CATEGORY_BASE_PRIORITY[cat]),
        )
        base_priority = _CATEGORY_BASE_PRIORITY[best_category]
        depth_penalty = min(0.15, max(0, num_segments - 1) * 0.04)
        return best_category, round(max(0.15, base_priority - depth_penalty), 3)

    if num_segments == 1:
        return PageCategory.OTHER, 0.35
    return PageCategory.OTHER, 0.20


def discover_links_from_html(
    html: str,
    base_url: str,
    domain: str,
    *,
    max_pages: int | None = 10,
    max_pagination: int = 2,
    discovered_from: str = "homepage",
) -> list[DiscoveredPage]:
    """Extract, filter, categorize, and rank internal links from rendered HTML."""
    soup = BeautifulSoup(html, "html.parser")
    by_url: dict[str, DiscoveredPage] = {}
    pagination_count = 0

    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href", "")).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue

        resolved = urljoin(base_url, href)
        canonical = _canonicalize_url(resolved)
        if not canonical or not is_same_company_domain(canonical, domain):
            continue

        if is_pagination_url(canonical):
            if canonical not in by_url and pagination_count >= max_pagination:
                continue
            if canonical not in by_url:
                pagination_count += 1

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
                discovered_from=discovered_from,
            )

    ranked = sorted(by_url.values(), key=lambda p: p.priority_score, reverse=True)
    return ranked[:max_pages] if max_pages is not None else ranked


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
    return ranked[:max_pages] if max_pages is not None else ranked
