"""
Personalization Agent — generates personalized outreach via Claude API.

API fallback:
  Tier 1 — Claude API (if ANTHROPIC_API_KEY is valid)
  Tier 2 — Generates a template message using company data (no API needed)

Website research fallback:
  Tier 1 — urllib direct HTTP fetch
  Tier 2 — Playwright browser fetch (for JS-heavy sites)
"""

import json
import re
import urllib.request
import urllib.error
from typing import Optional

from bs4 import BeautifulSoup

from database.db_manager import (
    get_high_value_leads_without_outreach, add_outreach,
    get_company_by_id, get_signals_for_company,
)
from database.models import Company, Signal
from utils.config import (
    ANTHROPIC_API_KEY, CLAUDE_MODEL, CLAUDE_MAX_TOKENS,
    PERSONALIZATION_PROMPT, OUTREACH_SUBJECT_PROMPT, RATE_LIMITS, BROWSER_HEADLESS,
)
from utils.logger import get_logger
from utils.rate_limiter import RateLimiter, with_retry
from utils.api_checker import is_valid

log = get_logger("personalization_agent")
_limiter = RateLimiter(requests_per_minute=RATE_LIMITS["claude"], name="claude")
_http_limiter = RateLimiter(requests_per_minute=15, name="web_fetch")
_ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"


# ── Claude API call ───────────────────────────────────────────────────────────

def _call_claude(prompt: str) -> Optional[str]:
    """Call Claude API. Returns None if key is invalid or call fails."""
    if not is_valid("anthropic"):
        return None
    _limiter.wait()
    payload = json.dumps({
        "model": CLAUDE_MODEL,
        "max_tokens": CLAUDE_MAX_TOKENS,
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")
    req = urllib.request.Request(
        _ANTHROPIC_URL, data=payload,
        headers={
            "x-api-key": ANTHROPIC_API_KEY,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
            "User-Agent": "GenAI-LeadAgent/1.0",
        },
        method="POST",
    )
    def _post():
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    try:
        data = with_retry(_post, max_attempts=3)
        return "\n".join(b["text"] for b in data.get("content", []) if b.get("type") == "text").strip()
    except Exception as exc:
        log.error("Claude API call failed: %s", exc)
        return None


# ── Template fallback (no API needed) ────────────────────────────────────────

def _generate_template_message(company: Company, signals: list[Signal]) -> str:
    """
    Generates a reasonable outreach message using templates and company data.
    Used when Claude API is unavailable.
    """
    signal_types = {s.signal_type for s in signals}
    country = company.country or "US"
    industry = company.industry or "technology"
    name = company.name

    # Opening line based on strongest signal
    if "FUNDING" in signal_types:
        opening = f"Congratulations on your recent funding — it's clear {name} is building something the market wants."
    elif "AI_JOB" in signal_types:
        opening = f"I noticed {name} is actively hiring AI/ML talent, which tells me you're serious about building intelligence into your product."
    elif "LLM_REPO" in signal_types:
        opening = f"I came across {name}'s work on GitHub and was impressed by the LLM experimentation happening there."
    elif "PRODUCT_LAUNCH" in signal_types:
        opening = f"Your recent product launch caught my attention — the problem {name} is tackling is exactly where generative AI can create a serious moat."
    else:
        opening = f"I've been following {name}'s work and think there's a real opportunity to accelerate what you're building with generative AI."

    body = (
        f"{opening}\n\n"
        f"I'm a generative AI consultant specializing in helping {industry} companies in the {country} "
        f"build practical LLM-powered features — things like intelligent document processing, "
        f"customer-facing AI assistants, and automated workflows that cut manual work by 60–80%.\n\n"
        f"I have a specific idea for how this could apply to {name} that I'd love to share in a "
        f"20-minute call. No pitch — just a concrete technical idea and an honest conversation about "
        f"whether it's worth pursuing.\n\n"
        f"Would you be open to a quick chat this week or next?"
    )
    return body


def _generate_template_subject(company: Company) -> str:
    industry = company.industry or "tech"
    return f"GenAI idea for {company.name} ({industry})"


# ── Website research ──────────────────────────────────────────────────────────

def _fetch_website_urllib(url: str) -> str:
    """Tier 1: fetch via urllib."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    def _get():
        with urllib.request.urlopen(req, timeout=15) as resp:
            charset = resp.headers.get_content_charset() or "utf-8"
            return resp.read().decode(charset, errors="replace")
    html = with_retry(_get, max_attempts=2)
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()
    return re.sub(r"\s+", " ", soup.get_text(separator=" ", strip=True))[:1000]


def _fetch_website_browser(url: str) -> str:
    """Tier 2: fetch via Playwright browser (handles JS-heavy sites)."""
    try:
        from connectors.browser_scraper import BrowserSession
        with BrowserSession(headless=BROWSER_HEADLESS) as browser:
            text = browser.get_text(url, wait_seconds=3)
            return text[:1000]
    except Exception as exc:
        log.warning("Browser website fetch failed for %s: %s", url, exc)
        return ""


def _fetch_website_text(url: str) -> str:
    """Try urllib first, fall back to browser."""
    if not url or not url.startswith("http"):
        return ""
    _http_limiter.wait()
    try:
        return _fetch_website_urllib(url)
    except Exception as exc:
        log.debug("urllib fetch failed for %s: %s — trying browser", url, exc)
    try:
        return _fetch_website_browser(url)
    except Exception as exc:
        log.warning("Both website fetch methods failed for %s: %s", url, exc)
        return ""


# ── Signal summary ────────────────────────────────────────────────────────────

def _build_signals_summary(signals: list[Signal]) -> str:
    parts = []
    for s in signals:
        try:
            data = json.loads(s.signal_data or "{}")
        except json.JSONDecodeError:
            data = {}
        parts.append(f"- {s.signal_type}: {json.dumps(data)[:120]}")
    return "\n".join(parts) if parts else "No signals"


# ── Agent ─────────────────────────────────────────────────────────────────────

class PersonalizationAgent:

    def personalize(self, lead_id: int, company: Company, signals: list[Signal]) -> bool:
        log.info("Personalizing for lead %d — company: %s", lead_id, company.name)

        # Research website
        website_text = _fetch_website_text(company.website or "")
        description = (company.description or "")
        if website_text:
            description = (description + " " + website_text).strip()[:600]

        signals_summary = _build_signals_summary(signals)

        # Tier 1: Claude API
        message_body = None
        subject = None

        if is_valid("anthropic"):
            log.info("Using Claude API for personalization (lead %d)", lead_id)
            message_body = _call_claude(PERSONALIZATION_PROMPT.format(
                company_name=company.name,
                website=company.website or "N/A",
                description=description[:500] or "Unknown",
                industry=company.industry or "technology",
                country=company.country or "US",
                signals=signals_summary,
            ))
            if message_body:
                subject = _call_claude(OUTREACH_SUBJECT_PROMPT.format(
                    company_name=company.name,
                    industry=company.industry or "tech",
                ))

        # Tier 2: Template fallback
        if not message_body:
            log.info("Claude API unavailable — using template fallback for lead %d", lead_id)
            message_body = _generate_template_message(company, signals)
            subject = _generate_template_subject(company)

        if not subject:
            subject = f"GenAI opportunity for {company.name}"

        # Store for all three outreach channels
        for channel in ["email", "linkedin", "contact_form"]:
            add_outreach(lead_id=lead_id, channel=channel, subject=subject, message_body=message_body)

        log.info("Outreach generated for lead %d (%s) [via %s]",
                 lead_id, company.name, "claude_api" if is_valid("anthropic") else "template")
        return True

    def run(self) -> dict[str, int]:
        log.info("=" * 60)
        log.info("Personalization Agent starting")
        log.info("=" * 60)

        # Log which mode we're in
        if is_valid("anthropic"):
            log.info("Claude API: ACTIVE (personalized messages)")
        else:
            log.info("Claude API: NOT AVAILABLE — using template messages")

        leads = get_high_value_leads_without_outreach()
        log.info("Found %d HIGH_VALUE_LEADs awaiting personalization", len(leads))
        counts = {"total": len(leads), "personalized": 0, "failed": 0}

        for lead in leads:
            company = get_company_by_id(lead.company_id)
            signals = get_signals_for_company(lead.company_id)
            if not company:
                log.warning("Lead %d has no company record — skipping", lead.id)
                counts["failed"] += 1
                continue
            try:
                if self.personalize(lead.id, company, signals):
                    counts["personalized"] += 1
                else:
                    counts["failed"] += 1
            except Exception as exc:
                log.error("Personalization failed for lead %d: %s", lead.id, exc)
                counts["failed"] += 1

        log.info("=" * 60)
        log.info("Personalization complete — %d done | %d failed", counts["personalized"], counts["failed"])
        log.info("=" * 60)
        return counts
