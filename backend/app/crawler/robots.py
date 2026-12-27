"""robots.txt fetching and responsible crawl-policy enforcement."""

from dataclasses import dataclass
from urllib.robotparser import RobotFileParser

from backend.app.crawler.network_safety import safe_http_get

_DEFAULT_CRAWLER_AGENT = "LeadScope"


@dataclass
class RobotsPolicy:
    """Parsed robots.txt policy for a single domain."""

    domain: str
    found: bool = False
    crawl_delay: float | None = None
    _parser: RobotFileParser | None = None

    def can_fetch(self, url: str, user_agent: str = _DEFAULT_CRAWLER_AGENT) -> bool:
        """Return True if the URL is permitted by robots.txt (or if no policy exists)."""
        if self._parser is None:
            return True
        return self._parser.can_fetch(user_agent, url)


async def fetch_robots_policy(
    domain: str,
    *,
    user_agent: str = _DEFAULT_CRAWLER_AGENT,
    timeout: float = 5.0,
    max_redirects: int = 5,
    allow_localhost: bool = False,
) -> RobotsPolicy:
    """Fetch and parse https://{domain}/robots.txt; fail-open on 404/network errors."""
    host = domain.split(":", 1)[0]
    scheme = "http" if allow_localhost and host in ("127.0.0.1", "localhost") else "https"
    robots_url = f"{scheme}://{domain}/robots.txt"

    try:
        resp = await safe_http_get(
            robots_url,
            headers={"User-Agent": user_agent},
            timeout=timeout,
            max_redirects=max_redirects,
            allow_localhost=allow_localhost,
        )
        if resp.status_code != 200:
            return RobotsPolicy(domain=domain, found=False)

        parser = RobotFileParser()
        parser.parse(resp.text.splitlines())

        raw_delay = parser.crawl_delay(user_agent) or parser.crawl_delay("*")
        delay = float(raw_delay) if raw_delay is not None else None

        return RobotsPolicy(
            domain=domain,
            found=True,
            crawl_delay=delay,
            _parser=parser,
        )
    except Exception:
        return RobotsPolicy(domain=domain, found=False)
