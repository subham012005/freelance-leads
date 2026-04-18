"""
ProductHunt Monitor — 3-tier fallback system:

  Tier 1 (API)     — ProductHunt GraphQL API with PRODUCTHUNT_TOKEN
  Tier 2 (urllib)  — ProductHunt public page direct HTTP scrape
  Tier 3 (browser) — Playwright opens producthunt.com in real browser

Falls back automatically if token is missing or the scrape is blocked.
"""

import json
import os
import urllib.request
from dataclasses import dataclass, field
from typing import Optional

from bs4 import BeautifulSoup
from utils.config import RATE_LIMITS
from utils.logger import get_logger
from utils.rate_limiter import RateLimiter, with_retry

log = get_logger("producthunt_monitor")
_limiter = RateLimiter(requests_per_minute=RATE_LIMITS["producthunt"], name="producthunt")

_PH_API = "https://api.producthunt.com/v2/api/graphql"
_PH_HOME = "https://www.producthunt.com/"

_AI_TOPICS = {"artificial-intelligence", "machine-learning", "developer-tools", "productivity", "saas", "chatbots", "no-code"}
_AI_KEYWORDS = ["ai", "llm", "gpt", "openai", "chatbot", "automation", "generative", "nlp", "ml", "copilot", "agent"]

_GQL_QUERY = """{
  posts(order: NEWEST, first: 30) {
    edges {
      node {
        id name tagline url votesCount website
        topics { edges { node { slug name } } }
        makers { name }
      }
    }
  }
}"""


@dataclass
class ProductSignal:
    product_name: str
    maker_name: str
    tagline: str
    url: str
    votes: int
    topics: list[str] = field(default_factory=list)
    website: Optional[str] = None
    raw: dict = field(default_factory=dict)
    source_tier: str = "graphql"


def _is_ai_relevant(name: str, tagline: str, topic_slugs: set) -> bool:
    combined = (name + " " + tagline).lower()
    return any(k in combined for k in _AI_KEYWORDS) or bool(topic_slugs & _AI_TOPICS)


def _parse_raw_product(p: dict, tier: str) -> Optional[ProductSignal]:
    name = p.get("name", "")
    tagline = p.get("tagline", "")
    topic_slugs = {e["node"]["slug"] for e in p.get("topics", {}).get("edges", [])}
    if not _is_ai_relevant(name.lower(), tagline.lower(), topic_slugs):
        return None
    makers = p.get("makers", [])
    return ProductSignal(
        product_name=name,
        maker_name=makers[0]["name"] if makers else "Unknown",
        tagline=tagline,
        url=p.get("url", ""),
        votes=p.get("votesCount", 0),
        topics=[e["node"]["name"] for e in p.get("topics", {}).get("edges", [])],
        website=p.get("website"),
        raw=p,
        source_tier=tier,
    )


# ── Tier 1: GraphQL API ───────────────────────────────────────────────────────

def _scan_via_graphql() -> list[ProductSignal]:
    token = os.getenv("PRODUCTHUNT_TOKEN", "")
    if not token:
        return []
    _limiter.wait()
    payload = json.dumps({"query": _GQL_QUERY}).encode("utf-8")
    req = urllib.request.Request(_PH_API, data=payload, headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "GenAI-LeadAgent/1.0",
    }, method="POST")
    try:
        def _post():
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        data = with_retry(_post)
        nodes = [e["node"] for e in data.get("data", {}).get("posts", {}).get("edges", [])]
        signals = []
        for p in nodes:
            sig = _parse_raw_product(p, "graphql_api")
            if sig:
                signals.append(sig)
                log.debug("[PH/graphql] %s | %d votes", sig.product_name, sig.votes)
        return signals
    except Exception as exc:
        log.warning("[PH/graphql] Failed: %s", exc)
        return []


# ── Tier 2: urllib scrape ─────────────────────────────────────────────────────

def _scan_via_urllib() -> list[ProductSignal]:
    _limiter.wait()
    req = urllib.request.Request(_PH_HOME, headers={"User-Agent": "Mozilla/5.0"})
    try:
        def _get():
            with urllib.request.urlopen(req, timeout=20) as resp:
                charset = resp.headers.get_content_charset() or "utf-8"
                return resp.read().decode(charset, errors="replace")
        html = with_retry(_get)
    except Exception as exc:
        log.warning("[PH/urllib] Failed: %s", exc)
        return []

    soup = BeautifulSoup(html, "html.parser")
    signals = []
    for card in soup.select("[data-test='product-item']")[:30]:
        name_el = card.select_one("h3, [data-test='product-name']")
        tagline_el = card.select_one("p")
        link_el = card.select_one("a[href*='/posts/']")
        if not name_el:
            continue
        name = name_el.get_text(strip=True)
        tagline = tagline_el.get_text(strip=True) if tagline_el else ""
        url = "https://www.producthunt.com" + link_el["href"] if link_el else _PH_HOME
        if not _is_ai_relevant(name.lower(), tagline.lower(), set()):
            continue
        signals.append(ProductSignal(
            product_name=name, maker_name="Unknown", tagline=tagline,
            url=url, votes=0, source_tier="urllib",
        ))
        log.debug("[PH/urllib] %s | %s", name, tagline[:50])
    return signals


# ── Tier 3: Browser scrape ───────────────────────────────────────────────────

def _scan_via_browser() -> list[ProductSignal]:
    log.info("[PH/browser] Starting browser-based ProductHunt scan")
    try:
        from connectors.browser_scraper import BrowserSession
    except Exception as exc:
        log.error("[PH/browser] Browser unavailable: %s", exc)
        return []

    with BrowserSession(headless=True) as browser:
        html = browser.get(
            _PH_HOME,
            wait_for_selector="[data-test='product-item'], section[class*='styles_item']",
            wait_seconds=4,
            scroll=True,
        )

    if not html:
        return []

    soup = BeautifulSoup(html, "html.parser")
    signals = []

    # Try multiple possible selectors as PH updates its markup
    selectors = [
        "[data-test='product-item']",
        "section[class*='styles_item']",
        "li[class*='item']",
    ]
    cards = []
    for sel in selectors:
        cards = soup.select(sel)
        if cards:
            break

    for card in cards[:30]:
        # Product name
        name_el = (card.select_one("h3") or
                   card.select_one("[class*='title']") or
                   card.select_one("strong"))
        # Tagline
        tagline_el = (card.select_one("p") or
                      card.select_one("[class*='tagline']") or
                      card.select_one("[class*='description']"))
        # Link
        link_el = card.select_one("a[href*='/posts/']") or card.select_one("a")
        # Votes
        votes_el = card.select_one("[class*='vote'], [data-test*='vote'], button[class*='vote']")

        if not name_el:
            continue

        name = name_el.get_text(strip=True)
        tagline = tagline_el.get_text(strip=True) if tagline_el else ""
        url = "https://www.producthunt.com" + link_el["href"] if link_el and link_el.get("href", "").startswith("/") else _PH_HOME
        votes = 0
        if votes_el:
            import re
            try:
                votes = int(re.sub(r"[^\d]", "", votes_el.get_text(strip=True)))
            except ValueError:
                pass

        if not _is_ai_relevant(name.lower(), tagline.lower(), set()):
            continue

        signals.append(ProductSignal(
            product_name=name, maker_name="Unknown", tagline=tagline,
            url=url, votes=votes, source_tier="browser",
        ))
        log.debug("[PH/browser] %s | %d votes | %s", name, votes, tagline[:50])

    return signals


# ── Public entry point ────────────────────────────────────────────────────────

def scan_producthunt() -> list[ProductSignal]:
    """
    Scan ProductHunt for new AI/SaaS product launches.

    Fallback order:
      1. ProductHunt GraphQL API  (if PRODUCTHUNT_TOKEN is set)
      2. urllib direct HTTP scrape
      3. Playwright browser scrape (handles JS-rendered content)
    """
    # Tier 1: GraphQL API
    if os.getenv("PRODUCTHUNT_TOKEN"):
        log.info("[PH] Using Tier 1 — GraphQL API")
        try:
            signals = _scan_via_graphql()
            if signals:
                log.info("[PH] Tier 1 returned %d signals", len(signals))
                return signals
            log.warning("[PH] Tier 1 returned 0 — falling back to Tier 2")
        except Exception as exc:
            log.warning("[PH] Tier 1 failed: %s — falling back to Tier 2", exc)

    # Tier 2: urllib
    log.info("[PH] Using Tier 2 — urllib HTML scrape")
    try:
        signals = _scan_via_urllib()
        if signals:
            log.info("[PH] Tier 2 returned %d signals", len(signals))
            return signals
        log.warning("[PH] Tier 2 returned 0 — falling back to Tier 3 (browser)")
    except Exception as exc:
        log.warning("[PH] Tier 2 failed: %s — falling back to Tier 3 (browser)", exc)

    # Tier 3: Browser
    log.info("[PH] Using Tier 3 — Playwright browser scrape")
    try:
        signals = _scan_via_browser()
        log.info("[PH] Tier 3 returned %d signals", len(signals))
        return signals
    except Exception as exc:
        log.error("[PH] All tiers failed. Last error: %s", exc)
        return []
