"""
Reddit Monitor — 3-tier fallback system:

  Tier 1 (API)     — PRAW with REDDIT_CLIENT_ID + REDDIT_CLIENT_SECRET
  Tier 2 (urllib)  — Reddit's public JSON API (no auth, rate-limited)
  Tier 3 (browser) — Playwright scrapes reddit.com directly

Falls back automatically if credentials are missing or invalid.
"""

import json
import re
import urllib.request
import urllib.parse
from dataclasses import dataclass, field
from typing import Optional

from bs4 import BeautifulSoup
from utils.config import (
    REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_USER_AGENT,
    TARGET_SUBREDDITS, LLM_KEYWORDS, RATE_LIMITS,
)
from utils.logger import get_logger
from utils.rate_limiter import RateLimiter, with_retry
from utils.api_checker import is_valid

log = get_logger("reddit_monitor")
_limiter = RateLimiter(requests_per_minute=RATE_LIMITS["reddit"], name="reddit")
_REDDIT_JSON = "https://www.reddit.com/r/{subreddit}/search.json"


@dataclass
class RedditSignal:
    subreddit: str
    post_title: str
    post_url: str
    author: str
    company_name: Optional[str]
    matched_keyword: str
    upvotes: int
    comment_count: int
    selftext_snippet: str
    raw: dict = field(default_factory=dict)
    source_tier: str = "json_api"


def _extract_company_mention(text: str) -> Optional[str]:
    for pat in [
        r"\bmy (?:startup|company|business)\b[,\s]+([A-Z][a-zA-Z0-9]+)",
        r"\bwe(?:'re| are) building ([A-Z][a-zA-Z0-9]+)",
        r"\bat ([A-Z][a-zA-Z][a-zA-Z0-9]+)\b",
    ]:
        m = re.search(pat, text)
        if m:
            return m.group(1)
    return None


def _make_signal(post: dict, subreddit: str, keyword: str, tier: str) -> RedditSignal:
    text = post.get("selftext", "")
    url = post.get("url") or f"https://reddit.com{post.get('permalink', '')}"
    return RedditSignal(
        subreddit=subreddit,
        post_title=post.get("title", ""),
        post_url=url,
        author=str(post.get("author", "")),
        company_name=_extract_company_mention(post.get("title", "") + " " + text),
        matched_keyword=keyword,
        upvotes=post.get("score", 0),
        comment_count=post.get("num_comments", 0),
        selftext_snippet=text[:300],
        raw=post,
        source_tier=tier,
    )


# ── Tier 1: PRAW authenticated API ───────────────────────────────────────────

def _scan_via_praw(subreddits: list[str], keywords: list[str]) -> list[RedditSignal]:
    try:
        import praw
        reddit = praw.Reddit(
            client_id=REDDIT_CLIENT_ID,
            client_secret=REDDIT_CLIENT_SECRET,
            user_agent=REDDIT_USER_AGENT,
        )
        seen: set[str] = set()
        signals: list[RedditSignal] = []
        for subreddit in subreddits:
            for keyword in keywords:
                try:
                    for post in reddit.subreddit(subreddit).search(
                        keyword, sort="new", time_filter="week", limit=25
                    ):
                        url = f"https://reddit.com{post.permalink}"
                        if url in seen:
                            continue
                        seen.add(url)
                        signals.append(RedditSignal(
                            subreddit=subreddit,
                            post_title=post.title,
                            post_url=url,
                            author=str(post.author),
                            company_name=_extract_company_mention(post.title + " " + post.selftext),
                            matched_keyword=keyword,
                            upvotes=post.score,
                            comment_count=post.num_comments,
                            selftext_snippet=post.selftext[:300],
                            raw={"title": post.title, "score": post.score},
                            source_tier="praw",
                        ))
                except Exception as exc:
                    log.warning("[Reddit/praw] r/%s + %r: %s", subreddit, keyword, exc)
        return signals
    except Exception as exc:
        log.warning("[Reddit/praw] PRAW failed: %s", exc)
        return []


# ── Tier 2: Public JSON API ───────────────────────────────────────────────────

def _http_get_json(url: str, headers: dict, timeout: int = 15) -> dict:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _scan_via_json_api(subreddits: list[str], keywords: list[str]) -> list[RedditSignal]:
    seen: set[str] = set()
    signals: list[RedditSignal] = []
    headers = {"User-Agent": REDDIT_USER_AGENT}

    for subreddit in subreddits:
        for keyword in keywords[:3]:
            params = urllib.parse.urlencode({
                "q": keyword, "sort": "new", "limit": 25, "t": "week", "restrict_sr": "true"
            })
            url = f"{_REDDIT_JSON.format(subreddit=subreddit)}?{params}"
            _limiter.wait()
            try:
                data = with_retry(_http_get_json, url, headers)
                for child in data.get("data", {}).get("children", []):
                    if child.get("kind") != "t3":
                        continue
                    post = child["data"]
                    post_url = f"https://reddit.com{post.get('permalink', '')}"
                    if post_url in seen:
                        continue
                    seen.add(post_url)
                    signals.append(_make_signal(post, subreddit, keyword, "json_api"))
            except Exception as exc:
                log.warning("[Reddit/json_api] r/%s + %r: %s", subreddit, keyword, exc)

    return signals


# ── Tier 3: Browser scrape ───────────────────────────────────────────────────

def _scan_via_browser(subreddits: list[str], keywords: list[str]) -> list[RedditSignal]:
    log.info("[Reddit/browser] Starting browser-based Reddit scan")
    try:
        from connectors.browser_scraper import BrowserSession
    except Exception as exc:
        log.error("[Reddit/browser] Browser unavailable: %s", exc)
        return []

    seen: set[str] = set()
    signals: list[RedditSignal] = []

    with BrowserSession(headless=True) as browser:
        for subreddit in subreddits[:3]:
            for keyword in keywords[:2]:
                search_url = (
                    f"https://www.reddit.com/r/{subreddit}/search/"
                    f"?q={urllib.parse.quote(keyword)}&sort=new&restrict_sr=on&t=week"
                )
                html = browser.get(
                    search_url,
                    wait_for_selector="[data-testid='post-container'], .Post",
                    wait_seconds=3,
                )
                if not html:
                    continue
                soup = BeautifulSoup(html, "html.parser")

                # New Reddit selectors
                for post_el in soup.select("[data-testid='post-container'], .Post")[:20]:
                    title_el = post_el.select_one("h3, [data-testid='post-content'] h3")
                    link_el = post_el.select_one("a[data-click-id='body'], a[href*='/comments/']")
                    if not title_el:
                        continue
                    title = title_el.get_text(strip=True)
                    link = link_el.get("href", "") if link_el else ""
                    if link.startswith("/"):
                        link = "https://www.reddit.com" + link
                    if not link or link in seen:
                        continue
                    seen.add(link)

                    # Extract upvotes
                    votes_el = post_el.select_one("[id^='vote-arrows'] button, .score")
                    votes = 0
                    if votes_el:
                        try:
                            votes = int(re.sub(r"[^\d]", "", votes_el.get_text(strip=True)))
                        except ValueError:
                            pass

                    signals.append(RedditSignal(
                        subreddit=subreddit,
                        post_title=title,
                        post_url=link,
                        author="",
                        company_name=_extract_company_mention(title),
                        matched_keyword=keyword,
                        upvotes=votes,
                        comment_count=0,
                        selftext_snippet="",
                        raw={"title": title, "url": link},
                        source_tier="browser",
                    ))
                    log.debug("[Reddit/browser] r/%s | %s", subreddit, title[:60])

    return signals


# ── Public entry point ────────────────────────────────────────────────────────

def scan_reddit(
    subreddits: Optional[list[str]] = None,
    keywords: Optional[list[str]] = None,
) -> list[RedditSignal]:
    """
    Scan Reddit for GenAI demand signals.

    Fallback order:
      1. PRAW authenticated API   (if REDDIT_CLIENT_ID + SECRET are valid)
      2. Reddit public JSON API   (no auth, always available)
      3. Playwright browser scrape (for when JSON API is rate-limited)
    """
    if subreddits is None: subreddits = TARGET_SUBREDDITS
    if keywords is None: keywords = LLM_KEYWORDS[:6]

    # Tier 1: PRAW
    if is_valid("reddit"):
        log.info("[Reddit] Using Tier 1 — PRAW authenticated API")
        try:
            signals = _scan_via_praw(subreddits, keywords)
            if signals:
                log.info("[Reddit] Tier 1 returned %d signals", len(signals))
                return signals
            log.warning("[Reddit] Tier 1 returned 0 — falling back to Tier 2")
        except Exception as exc:
            log.warning("[Reddit] Tier 1 failed: %s — falling back to Tier 2", exc)

    # Tier 2: public JSON API
    log.info("[Reddit] Using Tier 2 — public JSON API")
    try:
        signals = _scan_via_json_api(subreddits, keywords)
        if signals:
            log.info("[Reddit] Tier 2 returned %d signals", len(signals))
            return signals
        log.warning("[Reddit] Tier 2 returned 0 — falling back to Tier 3 (browser)")
    except Exception as exc:
        log.warning("[Reddit] Tier 2 failed: %s — falling back to Tier 3 (browser)", exc)

    # Tier 3: Browser
    log.info("[Reddit] Using Tier 3 — Playwright browser scrape")
    try:
        signals = _scan_via_browser(subreddits, keywords)
        log.info("[Reddit] Tier 3 returned %d signals", len(signals))
        return signals
    except Exception as exc:
        log.error("[Reddit] All tiers failed. Last error: %s", exc)
        return []
