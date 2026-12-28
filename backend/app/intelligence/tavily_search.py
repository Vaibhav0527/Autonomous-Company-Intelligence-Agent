"""Tavily external search integration for missing founder/leadership LinkedIn profiles."""

import asyncio
import inspect
import re
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlparse

from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import get_logger
from backend.app.schemas.common import FieldAvailability, PageCategory, SourceEvidence
from backend.app.schemas.intelligence import CompanyIntelligence, LeadershipMember

logger = get_logger(__name__)

_LINKEDIN_PROFILE_RE = re.compile(
    r"https?://(?:[a-z]{2,3}\.|www\.)?linkedin\.com/in/[A-Za-z0-9\-_%]+/?",
    re.IGNORECASE,
)
_NON_LEADERSHIP_ROLE_RE = re.compile(
    r"\b(?:investors?|backers?|advisors?|board\s+members?|board\s+observers?|"
    r"customers?|clients?|speakers?|guests?|podcast|angel|venture|capital|portfolio)\b",
    re.IGNORECASE,
)
_LEADERSHIP_ROLE_RE = re.compile(
    r"\b(?:co-?founders?|founders?|chief\s+executive\s+officer|ceo|cto|coo|cfo|cpo|cmo|cro|"
    r"president)\b",
    re.IGNORECASE,
)
_AT_OTHER_ORG_RE = re.compile(
    r"\b(?:at|of|@)\s+([A-Z][A-Za-z0-9.&'\-]+(?:\s+[A-Z][A-Za-z0-9.&'\-]+){0,2})",
)
_NON_PERSON_WORDS = frozenset(
    {
        "ceo",
        "cto",
        "coo",
        "cfo",
        "cpo",
        "cmo",
        "cro",
        "vp",
        "president",
        "founder",
        "co-founder",
        "chief",
        "officer",
        "head",
        "director",
        "linkedin",
        "profile",
        "company",
        "inc",
        "llc",
        "corp",
        "ai",
        "io",
    }
)


class SearchClient(Protocol):
    """Protocol for external web search clients."""

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        include_domains: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Execute a web search and return result dicts with url, title, content."""
        ...


class TavilySearchClient:
    """Tavily Search API client using the official tavily-python SDK."""

    def __init__(self, api_key: str, *, timeout_s: float = 15.0) -> None:
        self._api_key = api_key
        self._timeout_s = timeout_s

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        include_domains: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        from tavily import TavilyClient

        domains_filter = include_domains if include_domains is not None else ["linkedin.com"]
        client = TavilyClient(api_key=self._api_key)
        response = await asyncio.wait_for(
            asyncio.to_thread(
                client.search,
                query=query,
                search_depth="basic",
                max_results=max_results,
                include_domains=domains_filter,
            ),
            timeout=self._timeout_s,
        )
        results = response.get("results", []) if isinstance(response, dict) else []
        return [r for r in results if isinstance(r, dict)]


def create_search_client(settings: Settings | None = None) -> SearchClient | None:
    """Return a TavilySearchClient when TAVILY_API_KEY is configured, else None."""
    cfg = settings or get_settings()
    if not cfg.has_tavily_key or cfg.TAVILY_API_KEY is None:
        return None
    return TavilySearchClient(
        api_key=cfg.TAVILY_API_KEY.get_secret_value(),
        timeout_s=float(cfg.SEARCH_REQUEST_TIMEOUT),
    )


def _canonical_linkedin_profile(raw_url: str) -> str | None:
    match = _LINKEDIN_PROFILE_RE.search(raw_url.strip())
    if not match:
        return None
    parsed = urlparse(match.group(0))
    return f"https://www.linkedin.com{parsed.path.rstrip('/')}"


def _score_search_candidate(
    result: dict[str, Any],
    *,
    member: LeadershipMember,
    company_name: str | None,
    domain: str,
) -> tuple[str, int, str] | None:
    """Validate profile owner identity and company association for a Tavily result.

    Requires the profile owner's name in the LinkedIn title (and slug consistency),
    preventing incidental snippet mentions (e.g. interviewing another person) from matching.
    """
    raw_url = str(result.get("url") or "").strip()
    canonical_url = _canonical_linkedin_profile(raw_url)
    if canonical_url is None:
        return None

    title = str(result.get("title") or "")
    content = str(result.get("content") or "")
    combined = f"{title}\n{content}".lower()

    # 1. Require full normalized name in the profile owner segment of the title.
    owner_segment = re.split(r"\s+[-–|]\s+", title, maxsplit=1)[0].lower()
    name_tokens = [t.lower() for t in member.name.split() if len(t) >= 2]
    if not name_tokens or not all(tok in owner_segment for tok in name_tokens):
        return None

    # 2. Verify URL slug is not clearly another person's name when alphabetic.
    slug = canonical_url.rsplit("/", 1)[-1].lower()
    slug_alpha = re.sub(r"[^a-z]", "", slug)
    if len(slug_alpha) >= 4 and not any(tok in slug_alpha for tok in name_tokens):
        return None

    # 3. Require target company association in title/content.
    domain_root = domain.split(".", 1)[0].lower()
    comp_lower = company_name.strip().lower() if company_name else ""
    has_company = (comp_lower and comp_lower in combined) or (domain_root in combined)
    if not has_company:
        return None

    score = 3
    if member.role and any(
        tok in combined
        for tok in re.split(r"[\s/,&\-—]+", member.role.lower())
        if len(tok) >= 2
    ):
        score += 1

    excerpt = " ".join(f"{title} — {content}".split())[:450]
    return canonical_url, score, excerpt


@dataclass
class TavilyEnrichmentResult:
    """Result of Tavily LinkedIn enrichment for a company's leadership."""

    intelligence: CompanyIntelligence
    search_requests: int = 0
    profiles_enriched: int = 0
    estimated_search_cost_usd: float | None = None
    added_evidence: list[SourceEvidence] = field(default_factory=list)


async def enrich_missing_linkedin_profiles(
    intelligence: CompanyIntelligence,
    search_client: SearchClient | None,
    *,
    max_searches: int = 5,
) -> TavilyEnrichmentResult:
    """Search Tavily for missing founder/executive LinkedIn URLs with strict validation."""
    if search_client is None or not intelligence.leadership or max_searches <= 0:
        return TavilyEnrichmentResult(
            intelligence=intelligence,
            search_requests=0,
            estimated_search_cost_usd=0.0,
        )

    missing_indices = [
        idx for idx, m in enumerate(intelligence.leadership) if m.linkedin_url is None
    ]
    if not missing_indices:
        return TavilyEnrichmentResult(
            intelligence=intelligence,
            search_requests=0,
            estimated_search_cost_usd=0.0,
        )

    updated_members = list(intelligence.leadership)
    added_evidence: list[SourceEvidence] = []
    search_requests = 0
    profiles_enriched = 0
    company_label = intelligence.company_name or intelligence.domain.split(".", 1)[0]

    for idx in missing_indices[:max_searches]:
        member = updated_members[idx]
        role_part = f' "{member.role}"' if member.role else ""
        query = f'"{member.name}" "{company_label}"{role_part} site:linkedin.com/in'

        search_requests += 1
        try:
            results = await search_client.search(query, max_results=5)
        except Exception as exc:
            logger.warning(
                "Tavily search failed gracefully",
                extra={"domain": intelligence.domain, "member": member.name, "error": str(exc)},
            )
            continue

        scored: dict[str, tuple[int, str]] = {}
        for item in results:
            candidate = _score_search_candidate(
                item,
                member=member,
                company_name=intelligence.company_name,
                domain=intelligence.domain,
            )
            if candidate is None:
                continue
            url_str, score, excerpt = candidate
            existing = scored.get(url_str)
            if existing is None or score > existing[0]:
                scored[url_str] = (score, excerpt)

        if not scored:
            continue

        ranked = sorted(scored.items(), key=lambda kv: kv[1][0], reverse=True)
        # Reject ambiguous matches when top two distinct profiles tie on score.
        if len(ranked) > 1 and ranked[0][1][0] == ranked[1][1][0]:
            logger.info(
                "Rejected ambiguous LinkedIn search match",
                extra={"domain": intelligence.domain, "member": member.name},
            )
            continue

        best_url, (_, best_excerpt) = ranked[0]
        # When role was previously missing, recover verified target-company role from title.
        updated_role = member.role
        if not updated_role:
            best_item = next(
                (
                    it
                    for it in results
                    if _canonical_linkedin_profile(str(it.get("url") or "")) == best_url
                ),
                None,
            )
            if best_item is not None:
                title_parts = re.split(
                    r"\s+[-–|]\s+", str(best_item.get("title") or ""), maxsplit=2
                )
                headline = title_parts[1].strip() if len(title_parts) > 1 else ""
                if (
                    headline
                    and len(headline) <= 80
                    and _LEADERSHIP_ROLE_RE.search(headline)
                    and not _NON_LEADERSHIP_ROLE_RE.search(headline)
                ):
                    domain_root = intelligence.domain.split(".", 1)[0].lower()
                    comp_lower = (
                        intelligence.company_name.strip().lower()
                        if intelligence.company_name
                        else ""
                    )
                    at_other = False
                    for org_match in _AT_OTHER_ORG_RE.finditer(headline):
                        org_name = org_match.group(1).strip().lower()
                        if (
                            org_name
                            and org_name != domain_root
                            and (
                                not comp_lower
                                or (comp_lower not in org_name and org_name not in comp_lower)
                            )
                        ):
                            at_other = True
                            break
                    if not at_other:
                        updated_role = headline

        updated_members[idx] = member.model_copy(
            update={"linkedin_url": best_url, "role": updated_role}
        )
        profiles_enriched += 1
        added_evidence.append(
            SourceEvidence(
                url=best_url,
                page_category=PageCategory.TEAM,
                field_name="leadership",
                excerpt=best_excerpt,
                source_type="tavily",
            )
        )

    if profiles_enriched == 0:
        return TavilyEnrichmentResult(
            intelligence=intelligence,
            search_requests=search_requests,
            profiles_enriched=0,
        )

    new_intel = intelligence.model_copy(
        update={
            "leadership": updated_members,
            "sources": [*intelligence.sources, *added_evidence],
        }
    )
    return TavilyEnrichmentResult(
        intelligence=new_intel,
        search_requests=search_requests,
        profiles_enriched=profiles_enriched,
        added_evidence=added_evidence,
    )


def _extract_discovered_leader(
    result: dict[str, Any],
    *,
    company_name: str | None,
    domain: str,
) -> tuple[LeadershipMember, int, str] | None:
    """Extract and strictly verify a founder/executive from a Tavily LinkedIn result."""
    raw_url = str(result.get("url") or "").strip()
    canonical_url = _canonical_linkedin_profile(raw_url)
    if canonical_url is None:
        return None

    title = str(result.get("title") or "").strip()
    content = str(result.get("content") or "").strip()
    parts = re.split(r"\s+[-–|]\s+", title, maxsplit=2)
    owner_raw = re.sub(r"\([^)]*\)", "", parts[0]).strip()
    headline = parts[1].strip() if len(parts) > 1 else ""

    name_tokens = [t for t in owner_raw.split() if t]
    if not (2 <= len(name_tokens) <= 3):
        return None
    if not all(re.match(r"^[A-Z][a-zA-Z'\-]+$", tok) for tok in name_tokens):
        return None
    lower_tokens = [t.lower() for t in name_tokens]
    if any(tok in _NON_PERSON_WORDS for tok in lower_tokens):
        return None

    domain_root = domain.split(".", 1)[0].lower()
    comp_lower = company_name.strip().lower() if company_name else ""
    owner_lower = owner_raw.lower()
    if domain_root in owner_lower or (comp_lower and comp_lower in owner_lower):
        return None

    slug = canonical_url.rsplit("/", 1)[-1].lower()
    slug_alpha = re.sub(r"[^a-z]", "", slug)
    if len(slug_alpha) >= 4 and not any(tok in slug_alpha for tok in lower_tokens):
        return None

    combined = f"{title}\n{content}"
    combined_lower = combined.lower()
    has_company = (comp_lower and comp_lower in combined_lower) or (domain_root in combined_lower)
    if not has_company:
        return None

    if _NON_LEADERSHIP_ROLE_RE.search(headline or title):
        return None

    role_match = _LEADERSHIP_ROLE_RE.search(headline) or _LEADERSHIP_ROLE_RE.search(content)
    if not role_match:
        return None

    # Reject if the headline explicitly places the role at another organization.
    for org_match in _AT_OTHER_ORG_RE.finditer(headline or content[:250]):
        org_name = org_match.group(1).strip().lower()
        if (
            org_name
            and org_name != domain_root
            and (not comp_lower or (comp_lower not in org_name and org_name not in comp_lower))
            and not (
                (comp_lower and comp_lower in headline.lower())
                or domain_root in headline.lower()
            )
        ):
            return None

    role_text = role_match.group(0).strip()
    if headline and len(headline) <= 80 and not _NON_LEADERSHIP_ROLE_RE.search(headline):
        role_text = headline

    score = 3
    if (comp_lower and comp_lower in headline.lower()) or domain_root in headline.lower():
        score += 2
    if _LEADERSHIP_ROLE_RE.search(headline):
        score += 1

    excerpt = " ".join(f"{title} — {content}".split())[:450]
    member = LeadershipMember(
        name=" ".join(name_tokens),
        role=role_text,
        linkedin_url=canonical_url,
    )
    return member, score, excerpt


_OFFICIAL_NAME_ROLE_RE = re.compile(
    r"\b([A-Z][a-zA-Z'\-]+(?:\s+[A-Z][a-zA-Z'\-]+){1,2})"
    r"(?:\s*,\s*|\s+[-–]\s+|\s+is\s+(?:the\s+)?|\s+(?=(?:Founder|CEO|CTO|Co-Founder)\b))"
    r"((?i:Co-?Founder(?:\s*(?:&|and)\s*(?:CEO|CTO|COO|CPO|President))?|"
    r"Founder(?:\s*(?:&|and)\s*(?:CEO|CTO|COO|CPO|President))?|"
    r"CEO(?:\s*(?:&|and)\s*Co-?Founder)?|"
    r"CTO(?:\s*(?:&|and)\s*Co-?Founder)?|"
    r"Chief\s+Executive\s+Officer))",
)
_ROLE_THEN_NAME_RE = re.compile(
    r"\b((?:Co-?Founders?|Founders?|CEO|CTO|Chief\s+Executive\s+Officer))"
    r"(?:\s*[:\-]\s*|\s+)"
    r"([A-Z][a-zA-Z'\-]+(?:\s+[A-Z][a-zA-Z'\-]+){1,2})",
)
_EXCLUDED_OFFICIAL_PATHS = (
    "/customers",
    "/case-studies",
    "/testimonials",
    "/showcase",
    "/investors",
)


def _extract_official_domain_leaders(
    results: list[dict[str, Any]],
    *,
    company_name: str | None,
    domain: str,
) -> list[tuple[LeadershipMember, str, str]]:
    """Extract verified founder/executive identities from official company domain results."""
    domain_root = domain.split(".", 1)[0].lower()
    comp_lower = company_name.strip().lower() if company_name else ""
    found: dict[str, tuple[LeadershipMember, str, str]] = {}

    for item in results:
        raw_url = str(item.get("url") or "").strip()
        parsed = urlparse(raw_url)
        host = (parsed.hostname or "").lower().removeprefix("www.")
        if not host or (host != domain and not host.endswith(f".{domain}")):
            continue
        if any(seg in parsed.path.lower() for seg in _EXCLUDED_OFFICIAL_PATHS):
            continue

        title = str(item.get("title") or "").strip()
        content = str(item.get("content") or "").strip()
        text = f"{title}\n{content}"
        text_lower = text.lower()
        if not ((comp_lower and comp_lower in text_lower) or domain_root in text_lower):
            continue

        # A first-party conference page may list executives from many companies.
        labels = {domain_root, comp_lower} - {""}
        organization = "|".join(re.escape(label) for label in labels)
        matches = [
            (m, m[1], m[2]) for m in _OFFICIAL_NAME_ROLE_RE.finditer(text)
        ] + [(m, m[2], m[1]) for m in _ROLE_THEN_NAME_RE.finditer(text)]
        for match, name_raw, role_raw in matches:
            tokens = name_raw.split()
            if not 2 <= len(tokens) <= 3:
                continue
            if any(tok.lower() in _NON_PERSON_WORDS for tok in tokens):
                continue
            if any(label in name_raw.lower() for label in labels):
                continue
            start = max(text.rfind(ch, 0, match.start()) for ch in ".;\n") + 1
            before = text[start:match.start()].lower()
            after = text[match.end():].lower()
            affiliation = re.match(r"[ \t]*(?:(?:at|of|for)\b|@|,)[ \t]+", after)
            if affiliation and not re.match(r"(?:and|who|is|will)\b", after[affiliation.end():]):
                if not re.match(rf"(?:{organization})\b", after[affiliation.end():]):
                    continue
            elif not re.search(
                rf"\b(?:{organization})(?:'s)?\s+(?:(?:was\s+)?(?:started|founded)\s+by\s+)?$",
                before,
            ) and not re.search(
                rf"\b(?:{organization})\s+(?:was\s+)?(?:started|founded)\s+by\b", before
            ) and not re.search(r"\bour\s*$", before):
                continue
            context = text[max(start, match.start() - 90):match.end()]
            if _NON_LEADERSHIP_ROLE_RE.search(context) or re.search(
                r"\b(?:former|previous|ex)[ -]", context, re.I
            ):
                continue
            excerpt = " ".join(text[max(start, match.start() - 90):match.end() + 90].split())
            found.setdefault(
                name_raw.lower(),
                (LeadershipMember(name=name_raw, role=role_raw, source_url=raw_url),
                 raw_url, excerpt),
            )

    return list(found.values())[:5]


async def discover_leadership_via_tavily(
    intelligence: CompanyIntelligence,
    search_client: SearchClient | None,
    *,
    max_searches: int = 2,
) -> TavilyEnrichmentResult:
    """Discover missing founder/executive identities from official domain, then LinkedIn."""
    if search_client is None or intelligence.leadership or max_searches <= 0:
        return TavilyEnrichmentResult(
            intelligence=intelligence,
            search_requests=0,
            estimated_search_cost_usd=0.0,
        )

    company_label = intelligence.company_name or intelligence.domain.split(".", 1)[0]
    search_requests = 0

    # Stage 1: Official company domain search (blogs, press, about, announcements).
    official_query = f'"{company_label}" (founder OR "co-founder" OR CEO OR CTO OR "founded by")'
    sig = inspect.signature(search_client.search)
    official_results: list[dict[str, Any]] = []
    if "include_domains" in sig.parameters:
        search_requests += 1
        try:
            official_results = await search_client.search(
                official_query,
                max_results=5,
                include_domains=[intelligence.domain],
            )
        except Exception as exc:
            logger.warning(
                "Tavily official-domain search failed gracefully",
                extra={"domain": intelligence.domain, "error": str(exc)},
            )

    official_leaders = _extract_official_domain_leaders(
        official_results,
        company_name=intelligence.company_name,
        domain=intelligence.domain,
    )
    if official_leaders:
        members = [m for m, _, _ in official_leaders]
        added_evidence = [
            SourceEvidence(
                url=src_url,
                page_category=PageCategory.BLOG,
                field_name="leadership",
                excerpt=excerpt,
                source_type="tavily",
            )
            for _, src_url, excerpt in official_leaders
        ]
        new_intel = intelligence.model_copy(
            update={
                "leadership": members,
                "leadership_availability": FieldAvailability.AVAILABLE,
                "sources": [*intelligence.sources, *added_evidence],
            }
        )
        return TavilyEnrichmentResult(
            intelligence=new_intel,
            search_requests=search_requests,
            profiles_enriched=0,
            estimated_search_cost_usd=None,
            added_evidence=added_evidence,
        )

    if search_requests >= max_searches:
        return TavilyEnrichmentResult(
            intelligence=intelligence,
            search_requests=search_requests,
            profiles_enriched=0,
            estimated_search_cost_usd=None,
        )

    # Stage 2: Fallback LinkedIn profile discovery when official domain yielded none.
    query = f'"{company_label}" (founder OR "co-founder" OR CEO) site:linkedin.com/in'
    search_requests += 1
    try:
        results = await search_client.search(query, max_results=5)
    except Exception as exc:
        logger.warning(
            "Tavily leadership discovery failed gracefully",
            extra={"domain": intelligence.domain, "error": str(exc)},
        )
        return TavilyEnrichmentResult(
            intelligence=intelligence,
            search_requests=search_requests,
            profiles_enriched=0,
            estimated_search_cost_usd=None,
        )

    candidates_by_name: dict[str, tuple[LeadershipMember, int, str]] = {}
    seen_urls: set[str] = set()
    for item in results:
        extracted = _extract_discovered_leader(
            item,
            company_name=intelligence.company_name,
            domain=intelligence.domain,
        )
        if extracted is None:
            continue
        member, score, excerpt = extracted
        norm_name = member.name.lower()
        assert member.linkedin_url is not None
        if member.linkedin_url in seen_urls and norm_name not in candidates_by_name:
            continue
        existing = candidates_by_name.get(norm_name)
        if existing is None or score > existing[1]:
            candidates_by_name[norm_name] = (member, score, excerpt)
            seen_urls.add(member.linkedin_url)

    if not candidates_by_name:
        return TavilyEnrichmentResult(
            intelligence=intelligence,
            search_requests=search_requests,
            profiles_enriched=0,
            estimated_search_cost_usd=None,
        )

    ranked = sorted(candidates_by_name.values(), key=lambda x: x[1], reverse=True)[:5]
    members = [m for m, _, _ in ranked]
    added_evidence = [
        SourceEvidence(
            url=m.linkedin_url or f"https://{intelligence.domain}",
            page_category=PageCategory.TEAM,
            field_name="leadership",
            excerpt=excerpt,
            source_type="tavily",
        )
        for m, _, excerpt in ranked
    ]
    new_intel = intelligence.model_copy(
        update={
            "leadership": members,
            "leadership_availability": FieldAvailability.AVAILABLE,
            "sources": [*intelligence.sources, *added_evidence],
        }
    )
    return TavilyEnrichmentResult(
        intelligence=new_intel,
        search_requests=search_requests,
        profiles_enriched=len(members),
        estimated_search_cost_usd=None,
        added_evidence=added_evidence,
    )
