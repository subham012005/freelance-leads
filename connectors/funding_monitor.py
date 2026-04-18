"""
Funding Monitor — 3-tier fallback system:

  Tier 1 (API)     — Crunchbase API with CRUNCHBASE_API_KEY
  Tier 2 (urllib)  — Google News RSS (free, no key needed)
  Tier 3 (browser) — Playwright scrapes TechCrunch / news sites directly

Automatically falls back if a key is missing, invalid, or the request fails.
"""

import re
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Optional

from bs4 import BeautifulSoup
from utils.config import CRUNCHBASE_API_KEY, TARGET_COUNTRIES, RATE_LIMITS
from utils.logger import get_logger
from utils.rate_limiter import RateLimiter, with_retry
from utils.api_checker import is_valid

log = get_logger("funding_monitor")
_limiter = RateLimiter(requests_per_minute=RATE_LIMITS["default"], name="funding")

_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; GenAI-LeadAgent/1.0)", "Accept": "*/*"}
_GOOGLE_NEWS_RSS = "https://news.google.com/rss/search?q={query}&hl=en-US&gl=US&ceid=US:en"
_FUNDING_KW = ["raises", "funding", "seed round", "Series A", "Series B", "venture capital", "investment round", "backed by"]
_AI_KW = ["AI", "artificial intelligence", "machine learning", "LLM", "generative AI", "SaaS", "startup"]

_BROWSER_SOURCES = [
    "https://techcrunch.com/category/funding/",
    "https://news.ycombinator.com/news",
]


@dataclass
class FundingSignal:
    company_name: str
    country: str
    amount: Optional[str]
    round_type: Optional[str]
    description: str
    source_url: str
    raw: dict = field(default_factory=dict)
    source_tier: str = "rss"


def _http_get(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")


def _extract_amount(text: str) -> Optional[str]:
    m = re.search(r"\$[\d,.]+\s*(?:million|billion|M|B)\b", text, re.IGNORECASE)
    return m.group(0) if m else None


def _extract_round_type(text: str) -> Optional[str]:
    for rt in ["Series C", "Series B", "Series A", "Seed", "Pre-seed", "Angel"]:
        if rt.lower() in text.lower():
            return rt
    return None


def _is_relevant(title: str, desc: str) -> bool:
    combined = (title + " " + desc).lower()
    return any(k.lower() in combined for k in _FUNDING_KW) and any(k.lower() in combined for k in _AI_KW)


def _parse_company_name(title: str) -> str:
    for trigger in ["raises", "secures", "gets", "closes", "announces", "lands"]:
        idx = title.lower().find(trigger)
        if idx > 2:
            return title[:idx].strip().strip(",")
    return " ".join(title.split()[:3])


def _make_signal(title: str, desc: str, link: str, country: str, tier: str) -> Optional[FundingSignal]:
    if not _is_relevant(title, desc):
        return None
    return FundingSignal(
        company_name=_parse_company_name(title),
        country=country,
        amount=_extract_amount(title + " " + desc),
        round_type=_extract_round_type(title + " " + desc),
        description=title,
        source_url=link,
        raw={"title": title, "desc": desc},
        source_tier=tier,
    )


# ── Tier 1: Crunchbase API ────────────────────────────────────────────────────

def _scan_via_crunchbase(countries: list[str]) -> list[FundingSignal]:
    if not CRUNCHBASE_API_KEY:
        return []
    signals: list[FundingSignal] = []
    for country in countries:
        location = "United States" if country == "US" else "United Kingdom"
        url = (
            f"https://api.crunchbase.com/api/v4/searches/funding_rounds"
            f"?user_key={CRUNCHBASE_API_KEY}"
        )
        payload = {
            "field_ids": ["identifier", "funded_organization_identifier", "announced_on",
                          "investment_type", "money_raised", "funded_organization_short_description"],
            "query": [
                {"type": "predicate", "field_id": "funded_organization_location_identifiers",
                 "operator_id": "includes", "values": [location]},
                {"type": "predicate", "field_id": "announced_on",
                 "operator_id": "gte", "values": ["2024-01-01"]},
            ],
            "sort": [{"field_id": "announced_on", "sort_value": "desc"}],
            "limit": 25,
        }
        import json
        _limiter.wait()
        try:
            data = payload.copy()
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": "GenAI-LeadAgent/1.0"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                result = json.loads(resp.read().decode("utf-8"))
            for entity in result.get("entities", []):
                props = entity.get("properties", {})
                org = props.get("funded_organization_identifier", {}).get("value", "Unknown")
                amount_val = props.get("money_raised", {})
                amount_str = None
                if amount_val:
                    amount_str = f"${amount_val.get('value_usd', 0):,.0f}"
                desc = props.get("funded_organization_short_description", "")
                signals.append(FundingSignal(
                    company_name=org,
                    country=country,
                    amount=amount_str,
                    round_type=props.get("investment_type", "").replace("_", " ").title(),
                    description=desc,
                    source_url=f"https://www.crunchbase.com/organization/{org.lower().replace(' ', '-')}",
                    source_tier="crunchbase_api",
                ))
        except Exception as exc:
            log.warning("[Funding/crunchbase] Failed for %s: %s", country, exc)
    return signals


# ── Tier 2: Google News RSS ───────────────────────────────────────────────────

def _scan_via_rss(countries: list[str]) -> list[FundingSignal]:
    signals: list[FundingSignal] = []
    for country in countries:
        query = f"AI startup funding {'USA' if country == 'US' else 'UK'} 2024 OR 2025"
        url = _GOOGLE_NEWS_RSS.format(query=urllib.parse.quote(query))
        log.info("[Funding/rss] Scanning %s — query: %r", country, query)
        _limiter.wait()
        try:
            xml_text = with_retry(_http_get, url)
            root = ET.fromstring(xml_text)
            for item in root.iter("item"):
                title = item.findtext("title") or ""
                link = item.findtext("link") or ""
                desc = item.findtext("description") or ""
                sig = _make_signal(title, desc, link, country, "rss")
                if sig:
                    signals.append(sig)
        except Exception as exc:
            log.warning("[Funding/rss] Failed for %s: %s", country, exc)
    return signals


# ── Tier 3: Browser scrape ───────────────────────────────────────────────────

def _scan_via_browser(countries: list[str]) -> list[FundingSignal]:
    log.info("[Funding/browser] Starting browser-based funding scan")
    try:
        from connectors.browser_scraper import BrowserSession
    except Exception as exc:
        log.error("[Funding/browser] Browser unavailable: %s", exc)
        return []

    signals: list[FundingSignal] = []
    country = countries[0] if countries else "US"

    with BrowserSession(headless=True) as browser:
        for source_url in _BROWSER_SOURCES:
            html = browser.get(source_url, wait_seconds=3, scroll=True)
            if not html:
                continue
            soup = BeautifulSoup(html, "html.parser")
            # Extract article headlines
            for el in soup.select("article h2, article h3, .post-block__title, .story-card h2")[:30]:
                text = el.get_text(strip=True)
                link_el = el.find("a") or el.find_parent("a")
                link = link_el.get("href", source_url) if link_el else source_url
                if not link.startswith("http"):
                    from urllib.parse import urljoin
                    link = urljoin(source_url, link)
                sig = _make_signal(text, text, link, country, "browser")
                if sig:
                    signals.append(sig)
                    log.debug("[Funding/browser] %s | %s | %s", sig.company_name, sig.round_type, sig.amount)

    return signals


# ── Public entry point ────────────────────────────────────────────────────────

def scan_funding(countries: Optional[list[str]] = None) -> list[FundingSignal]:
    """
    Scan for startup funding signals.

    Fallback order:
      1. Crunchbase API           (if CRUNCHBASE_API_KEY is valid)
      2. Google News RSS          (free, always available)
      3. Playwright browser scrape (TechCrunch, HN)
    """
    if countries is None:
        countries = TARGET_COUNTRIES

    # Tier 1: Crunchbase API
    if is_valid("crunchbase"):
        log.info("[Funding] Using Tier 1 — Crunchbase API")
        try:
            signals = _scan_via_crunchbase(countries)
            if signals:
                log.info("[Funding] Tier 1 returned %d signals", len(signals))
                return signals
            log.warning("[Funding] Tier 1 returned 0 — falling back to Tier 2")
        except Exception as exc:
            log.warning("[Funding] Tier 1 failed: %s — falling back to Tier 2", exc)

    # Tier 2: RSS
    log.info("[Funding] Using Tier 2 — Google News RSS")
    try:
        signals = _scan_via_rss(countries)
        if signals:
            log.info("[Funding] Tier 2 returned %d signals", len(signals))
            return signals
        log.warning("[Funding] Tier 2 returned 0 — falling back to Tier 3 (browser)")
    except Exception as exc:
        log.warning("[Funding] Tier 2 failed: %s — falling back to Tier 3 (browser)", exc)

    # Tier 3: Browser
    log.info("[Funding] Using Tier 3 — Playwright browser scrape")
    try:
        signals = _scan_via_browser(countries)
        log.info("[Funding] Tier 3 returned %d signals", len(signals))
        return signals
    except Exception as exc:
        log.error("[Funding] All tiers failed. Last error: %s", exc)
        return []
