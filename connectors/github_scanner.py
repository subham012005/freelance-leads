"""
GitHub Signal Scanner — 3-tier fallback system:

  Tier 1 (API)     — GitHub REST API with GITHUB_TOKEN (5000 req/hr)
  Tier 2 (urllib)  — GitHub REST API unauthenticated (60 req/hr, still works)
  Tier 3 (browser) — Playwright scrapes github.com/search directly

API key check runs at first call. If the key is missing or invalid, falls back
automatically without crashing.
"""

import json
import re
import urllib.request
import urllib.parse
from dataclasses import dataclass, field
from typing import Optional

from bs4 import BeautifulSoup
from utils.config import GITHUB_TOKEN, LLM_KEYWORDS, RATE_LIMITS
from utils.logger import get_logger
from utils.rate_limiter import RateLimiter, with_retry
from utils.api_checker import is_valid

log = get_logger("github_scanner")
_limiter = RateLimiter(requests_per_minute=RATE_LIMITS["github"], name="github")

_BASE = "https://api.github.com"
_BASE_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "GenAI-LeadAgent/1.0",
}


@dataclass
class GitHubSignal:
    org_name: str
    repo_name: str
    repo_url: str
    description: str
    matched_keyword: str
    stars: int
    language: Optional[str]
    topics: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)
    source_tier: str = "api"


# ── Tier 1 & 2: REST API ─────────────────────────────────────────────────────

def _api_headers(use_token: bool) -> dict:
    h = dict(_BASE_HEADERS)
    if use_token and GITHUB_TOKEN:
        h["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return h


def _http_get_json(url: str, headers: dict, timeout: int = 15) -> dict:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _scan_via_api(keywords: list[str], max_per_keyword: int, use_token: bool) -> list[GitHubSignal]:
    tier = "api_key" if use_token else "api_anon"
    headers = _api_headers(use_token)
    seen: set[str] = set()
    signals: list[GitHubSignal] = []

    for keyword in keywords:
        log.info("[GitHub/%s] Scanning keyword: %r", tier, keyword)
        for page in range(1, max_per_keyword + 1):
            params = urllib.parse.urlencode({
                "q": f"{keyword} in:readme,description,topics",
                "sort": "updated", "order": "desc", "per_page": 20, "page": page,
            })
            url = f"{_BASE}/search/repositories?{params}"
            _limiter.wait()
            try:
                data = with_retry(_http_get_json, url, headers)
            except Exception as exc:
                log.error("[GitHub/%s] Search failed for %r p%d: %s", tier, keyword, page, exc)
                break
            items = data.get("items", [])
            if not items:
                break
            for repo in items:
                repo_url = repo.get("html_url", "")
                owner = repo.get("owner", {})
                if repo_url in seen or owner.get("type") != "Organization":
                    continue
                seen.add(repo_url)
                signals.append(GitHubSignal(
                    org_name=owner.get("login", ""),
                    repo_name=repo.get("name", ""),
                    repo_url=repo_url,
                    description=repo.get("description") or "",
                    matched_keyword=keyword,
                    stars=repo.get("stargazers_count", 0),
                    language=repo.get("language"),
                    topics=repo.get("topics", []),
                    raw=repo,
                    source_tier=tier,
                ))
    return signals


# ── Tier 3: Browser scrape ───────────────────────────────────────────────────

def _scan_via_browser(keywords: list[str]) -> list[GitHubSignal]:
    log.info("[GitHub/browser] Starting browser-based GitHub search")
    try:
        from connectors.browser_scraper import BrowserSession
    except Exception as exc:
        log.error("[GitHub/browser] Browser unavailable: %s", exc)
        return []

    seen: set[str] = set()
    signals: list[GitHubSignal] = []

    with BrowserSession(headless=True) as browser:
        for keyword in keywords[:5]:   # limit browser searches
            search_url = f"https://github.com/search?q={urllib.parse.quote(keyword)}&type=repositories&s=updated"
            html = browser.get(search_url, wait_for_selector="[data-testid='results-list']", scroll=True)
            if not html:
                continue
            soup = BeautifulSoup(html, "html.parser")
            # GitHub search results
            for card in soup.select("[data-testid='results-list'] li, .repo-list-item"):
                link_el = card.select_one("a[href*='/']")
                if not link_el:
                    continue
                href = link_el.get("href", "")
                if not href.startswith("/"):
                    continue
                parts = href.strip("/").split("/")
                if len(parts) < 2:
                    continue
                org, repo = parts[0], parts[1]
                repo_url = f"https://github.com/{org}/{repo}"
                if repo_url in seen:
                    continue
                seen.add(repo_url)
                desc_el = card.select_one("p")
                stars_el = card.select_one("[href$='/stargazers']")
                stars = 0
                if stars_el:
                    stars_text = stars_el.get_text(strip=True).replace(",", "").replace("k", "000")
                    try:
                        stars = int(re.sub(r"[^\d]", "", stars_text))
                    except ValueError:
                        pass
                signals.append(GitHubSignal(
                    org_name=org,
                    repo_name=repo,
                    repo_url=repo_url,
                    description=desc_el.get_text(strip=True) if desc_el else "",
                    matched_keyword=keyword,
                    stars=stars,
                    language=None,
                    source_tier="browser",
                ))
                log.debug("[GitHub/browser] %s/%s [%d*]", org, repo, stars)

    return signals


# ── Org details (best-effort, no fallback needed) ────────────────────────────

def get_org_details(org_login: str) -> Optional[dict]:
    use_token = bool(GITHUB_TOKEN)
    headers = _api_headers(use_token)
    _limiter.wait()
    try:
        return with_retry(_http_get_json, f"{_BASE}/orgs/{org_login}", headers)
    except Exception as exc:
        log.warning("Could not fetch org details for %r: %s", org_login, exc)
        return None


# ── Public entry point ────────────────────────────────────────────────────────

def scan_github(keywords: Optional[list[str]] = None, max_per_keyword: int = 2) -> list[GitHubSignal]:
    """
    Scan GitHub for LLM/AI organizations.

    Fallback order:
      1. GitHub API + GITHUB_TOKEN       (if key is valid)
      2. GitHub API unauthenticated      (always available, lower rate limit)
      3. Playwright browser scrape       (if API is blocked/failing)
    """
    if keywords is None:
        keywords = LLM_KEYWORDS

    # Tier 1: authenticated API
    if is_valid("github"):
        log.info("[GitHub] Using Tier 1 — authenticated API")
        try:
            signals = _scan_via_api(keywords, max_per_keyword, use_token=True)
            if signals:
                log.info("[GitHub] Tier 1 returned %d signals", len(signals))
                return signals
            log.warning("[GitHub] Tier 1 returned 0 results — trying Tier 2")
        except Exception as exc:
            log.warning("[GitHub] Tier 1 failed: %s — falling back to Tier 2", exc)

    # Tier 2: unauthenticated API
    log.info("[GitHub] Using Tier 2 — unauthenticated API")
    try:
        signals = _scan_via_api(keywords[:4], 1, use_token=False)  # limit to avoid rate limit
        if signals:
            log.info("[GitHub] Tier 2 returned %d signals", len(signals))
            return signals
        log.warning("[GitHub] Tier 2 returned 0 results — trying Tier 3 (browser)")
    except Exception as exc:
        log.warning("[GitHub] Tier 2 failed: %s — falling back to Tier 3 (browser)", exc)

    # Tier 3: browser
    log.info("[GitHub] Using Tier 3 — Playwright browser scrape")
    try:
        signals = _scan_via_browser(keywords[:4])
        log.info("[GitHub] Tier 3 returned %d signals", len(signals))
        return signals
    except Exception as exc:
        log.error("[GitHub] All tiers failed. Last error: %s", exc)
        return []
