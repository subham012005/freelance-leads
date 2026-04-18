"""
Job Board Scraper — 3-tier fallback system:

  Tier 1 (API)     — Adzuna API (only if ADZUNA_APP_ID + ADZUNA_APP_KEY set)
  Tier 2 (urllib)  — Indeed RSS + LinkedIn (tries once, fails fast if blocked)
  Tier 3 (browser) — Playwright browser (handles all bot-blocking)

Indeed RSS and LinkedIn block plain urllib heavily (403). This scraper
fails fast (1 attempt only) on Tier 1 & 2, and goes straight to browser.
"""

import json
import os
import urllib.request
import urllib.parse
import urllib.error
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Optional

from bs4 import BeautifulSoup
from utils.config import TARGET_JOB_TITLES, RATE_LIMITS
from utils.logger import get_logger
from utils.rate_limiter import RateLimiter

log = get_logger("job_board_scraper")
_limiter = RateLimiter(requests_per_minute=RATE_LIMITS["job_board"], name="job_board")

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36"
_LOCATION_MAP = {"US": ["United States", "Remote"], "UK": ["United Kingdom", "Remote"]}
_LINKEDIN_JOBS = "https://www.linkedin.com/jobs/search/?keywords={query}&location={location}&f_TPR=r86400&sortBy=DD"
_INDEED_RSS    = "https://www.indeed.com/rss?q={query}&l={location}&sort=date"
_ADZUNA_BASE   = "https://api.adzuna.com/v1/api/jobs"

ADZUNA_APP_ID  = os.getenv("ADZUNA_APP_ID", "")
ADZUNA_APP_KEY = os.getenv("ADZUNA_APP_KEY", "")


@dataclass
class JobSignal:
    company_name: str
    job_title: str
    location: str
    country: str
    job_url: str
    description_snippet: str
    source: str
    raw: dict = field(default_factory=dict)
    source_tier: str = "urllib"


def _http_get_once(url: str, timeout: int = 10) -> str:
    """Single attempt HTTP GET — raises immediately on any error, no retries."""
    req = urllib.request.Request(url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")


# ── Tier 1: Adzuna API ────────────────────────────────────────────────────────

def _scan_via_adzuna(job_titles: list[str], countries: list[str]) -> list[JobSignal]:
    signals: list[JobSignal] = []
    country_map = {"US": "us", "UK": "gb"}
    for country in countries:
        cc = country_map.get(country, "us")
        for title in job_titles[:3]:
            params = {
                "results_per_page": 20, "what": title,
                "content-type": "application/json",
                "app_id": ADZUNA_APP_ID, "app_key": ADZUNA_APP_KEY,
            }
            url = f"{_ADZUNA_BASE}/{cc}/search/1?{urllib.parse.urlencode(params)}"
            _limiter.wait()
            try:
                data = json.loads(_http_get_once(url))
                for job in data.get("results", []):
                    company = job.get("company", {}).get("display_name", "Unknown")
                    signals.append(JobSignal(
                        company_name=company, job_title=job.get("title", title),
                        location=job.get("location", {}).get("display_name", ""),
                        country=country, job_url=job.get("redirect_url", ""),
                        description_snippet=job.get("description", "")[:300],
                        source="adzuna", raw=job, source_tier="api",
                    ))
                    log.debug("[Jobs/adzuna] %s | %s", company, title)
            except Exception as exc:
                log.warning("[Jobs/adzuna] %r/%s failed (1 attempt): %s", title, country, exc)
    return signals


# ── Tier 2: urllib (single attempt, fail fast) ────────────────────────────────

def _scrape_indeed_rss_once(job_title: str, location: str, country: str) -> list[JobSignal]:
    """Single attempt — returns [] immediately on any HTTP error."""
    url = _INDEED_RSS.format(query=urllib.parse.quote(job_title), location=urllib.parse.quote(location))
    _limiter.wait()
    try:
        xml_text = _http_get_once(url)
    except Exception as exc:
        log.debug("[Jobs/indeed_rss] Blocked (1 attempt): %s", exc)
        return []
    signals = []
    try:
        root = ET.fromstring(xml_text)
        for item in root.iter("item"):
            title = item.findtext("title") or ""
            link  = item.findtext("link") or ""
            desc  = item.findtext("description") or ""
            parts = title.split(" - ")
            company = parts[1].strip() if len(parts) >= 2 else (title.split()[0] if title else "Unknown")
            snippet = BeautifulSoup(desc, "html.parser").get_text()[:300]
            signals.append(JobSignal(
                company_name=company, job_title=job_title, location=location,
                country=country, job_url=link, description_snippet=snippet,
                source="indeed_rss", raw={"title": title}, source_tier="urllib",
            ))
    except ET.ParseError:
        pass
    return signals


def _scrape_linkedin_urllib_once(job_title: str, location: str, country: str) -> list[JobSignal]:
    """Single attempt — returns [] immediately on any HTTP error."""
    url = _LINKEDIN_JOBS.format(query=urllib.parse.quote(job_title), location=urllib.parse.quote(location))
    _limiter.wait()
    try:
        html = _http_get_once(url)
    except Exception as exc:
        log.debug("[Jobs/linkedin_urllib] Blocked (1 attempt): %s", exc)
        return []
    soup = BeautifulSoup(html, "html.parser")
    signals = []
    for card in (soup.select(".base-card") or soup.select(".job-search-card"))[:10]:
        title_el   = card.select_one(".base-search-card__title")
        company_el = card.select_one(".base-search-card__subtitle")
        link_el    = card.select_one("a.base-card__full-link")
        loc_el     = card.select_one(".job-search-card__location")
        if not title_el or not company_el:
            continue
        signals.append(JobSignal(
            company_name=company_el.get_text(strip=True),
            job_title=title_el.get_text(strip=True),
            location=loc_el.get_text(strip=True) if loc_el else location,
            country=country, job_url=link_el["href"] if link_el else url,
            description_snippet="", source="linkedin_urllib", source_tier="urllib",
        ))
    return signals


# ── Tier 3: Browser ───────────────────────────────────────────────────────────

def _scrape_via_browser(job_titles: list[str], countries: list[str]) -> list[JobSignal]:
    log.info("[Jobs/browser] Opening browser for LinkedIn + Indeed")
    try:
        from connectors.browser_scraper import BrowserSession
    except Exception as exc:
        log.error("[Jobs/browser] Browser unavailable: %s", exc)
        return []

    signals: list[JobSignal] = []
    seen: set[str] = set()

    with BrowserSession(headless=True) as browser:
        for country in countries:
            for job_title in job_titles[:3]:
                location = "United States" if country == "US" else "United Kingdom"

                # LinkedIn
                li_url = _LINKEDIN_JOBS.format(
                    query=urllib.parse.quote(job_title),
                    location=urllib.parse.quote(location),
                )
                html = browser.get(li_url, wait_for_selector=".base-card, .job-search-card", wait_seconds=4)
                if html:
                    soup = BeautifulSoup(html, "html.parser")
                    for card in soup.select(".base-card, .job-search-card")[:15]:
                        t_el = card.select_one(".base-search-card__title, h3")
                        c_el = card.select_one(".base-search-card__subtitle, h4")
                        l_el = card.select_one("a.base-card__full-link, a[href*='/jobs/view/']")
                        if not t_el or not c_el:
                            continue
                        company = c_el.get_text(strip=True)
                        key = f"{company}|{job_title}"
                        if key in seen:
                            continue
                        seen.add(key)
                        signals.append(JobSignal(
                            company_name=company,
                            job_title=t_el.get_text(strip=True),
                            location=location, country=country,
                            job_url=l_el["href"] if l_el else li_url,
                            description_snippet="", source="linkedin_browser",
                            source_tier="browser",
                        ))
                        log.debug("[Jobs/browser] LinkedIn: %s | %s", company, job_title)

                # Indeed
                indeed_url = (
                    f"https://www.indeed.com/jobs?q={urllib.parse.quote(job_title)}"
                    f"&l={urllib.parse.quote(location)}&sort=date"
                )
                html = browser.get(indeed_url, wait_for_selector=".job_seen_beacon, .tapItem", wait_seconds=4)
                if html:
                    soup = BeautifulSoup(html, "html.parser")
                    for card in soup.select(".job_seen_beacon, .tapItem")[:15]:
                        t_el = card.select_one("h2.jobTitle span, [data-testid='jobTitle']")
                        c_el = card.select_one("[data-testid='company-name'], .companyName")
                        l_el = card.select_one("a[id^='job_'], a[data-jk]")
                        if not t_el or not c_el:
                            continue
                        company = c_el.get_text(strip=True)
                        key = f"{company}|{job_title}"
                        if key in seen:
                            continue
                        seen.add(key)
                        href = l_el.get("href", indeed_url) if l_el else indeed_url
                        if href.startswith("/"):
                            href = "https://www.indeed.com" + href
                        signals.append(JobSignal(
                            company_name=company,
                            job_title=t_el.get_text(strip=True),
                            location=location, country=country,
                            job_url=href, description_snippet="",
                            source="indeed_browser", source_tier="browser",
                        ))
                        log.debug("[Jobs/browser] Indeed: %s | %s", company, job_title)

    return signals


# ── Public entry point ────────────────────────────────────────────────────────

def scan_job_boards(
    job_titles: Optional[list[str]] = None,
    countries: Optional[list[str]] = None,
    sources: Optional[list[str]] = None,
) -> list[JobSignal]:
    """
    Scan job boards for AI/ML engineer postings.

    Fallback order:
      1. Adzuna API      — only if ADZUNA_APP_ID + ADZUNA_APP_KEY set in .env
      2. Indeed RSS + LinkedIn urllib  — single attempt each, fast fail
      3. Playwright browser            — handles all bot-blocking reliably
    """
    if job_titles is None: job_titles = TARGET_JOB_TITLES[:4]
    if countries is None:  countries  = ["US", "UK"]

    # Tier 1 — only if Adzuna keys are present
    if ADZUNA_APP_ID and ADZUNA_APP_KEY:
        log.info("[Jobs] Tier 1 — Adzuna API")
        try:
            signals = _scan_via_adzuna(job_titles, countries)
            if signals:
                log.info("[Jobs] Tier 1 returned %d signals", len(signals))
                return signals
        except Exception as exc:
            log.warning("[Jobs] Tier 1 failed: %s", exc)
        log.warning("[Jobs] Tier 1 empty — trying Tier 2")
    else:
        log.info("[Jobs] Tier 1 skipped (no ADZUNA keys) — going to Tier 2")

    # Tier 2 — single attempt per URL, fail fast
    log.info("[Jobs] Tier 2 — urllib (Indeed RSS + LinkedIn, 1 attempt each)")
    seen: set[str] = set()
    all_signals: list[JobSignal] = []
    for country in countries:
        for title in job_titles[:3]:
            for location in _LOCATION_MAP.get(country, [country])[:2]:
                for s in _scrape_indeed_rss_once(title, location, country):
                    key = f"{s.company_name}|{s.job_title}"
                    if key not in seen:
                        seen.add(key)
                        all_signals.append(s)
                for s in _scrape_linkedin_urllib_once(title, location, country):
                    key = f"{s.company_name}|{s.job_title}"
                    if key not in seen:
                        seen.add(key)
                        all_signals.append(s)

    if all_signals:
        log.info("[Jobs] Tier 2 returned %d signals", len(all_signals))
        return all_signals

    # Tier 3 — browser (most reliable)
    log.info("[Jobs] Tier 2 returned 0 — escalating to Tier 3 (Playwright browser)")
    try:
        signals = _scrape_via_browser(job_titles, countries)
        log.info("[Jobs] Tier 3 returned %d signals", len(signals))
        return signals
    except Exception as exc:
        log.error("[Jobs] All tiers failed: %s", exc)
        return []
