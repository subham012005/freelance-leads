"""
LinkedIn Sender — opens LinkedIn in Playwright browser and sends connection requests
or InMail messages automatically.

How it works:
  1. Opens LinkedIn in a real browser
  2. Logs in with your credentials
  3. Searches for the founder/CTO at the target company
  4. Sends a connection request with the personalized note
  5. Saves a screenshot as proof

Configuration in .env:
  LINKEDIN_EMAIL=you@email.com
  LINKEDIN_PASSWORD=your_password

IMPORTANT:
  - LinkedIn limits connection requests to ~100/week
  - This uses a real browser session — looks identical to a human
  - Messages are capped at 300 chars for connection notes
  - Run with BROWSER_HEADLESS=false to watch it work
"""

import os
import time
import re
import urllib.parse
from pathlib import Path
from typing import Optional
from utils.logger import get_logger

log = get_logger("linkedin_sender")

LINKEDIN_EMAIL    = os.getenv("LINKEDIN_EMAIL", "")
LINKEDIN_PASSWORD = os.getenv("LINKEDIN_PASSWORD", "")
BROWSER_HEADLESS  = os.getenv("BROWSER_HEADLESS", "true").lower() != "false"

_SCREENSHOTS_DIR = Path(__file__).resolve().parents[1] / "data" / "linkedin_screenshots"


def is_configured() -> bool:
    return bool(LINKEDIN_EMAIL and LINKEDIN_PASSWORD)


class LinkedInSender:
    """
    Sends LinkedIn connection requests using Playwright browser automation.
    """

    def __init__(self, headless: bool = True):
        self.headless = headless
        self._browser_session = None
        self._page = None
        self._playwright = None
        self._browser = None
        self._context = None
        self._logged_in = False
        _SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._playwright = sync_playwright().__enter__()
        self._browser = self._playwright.chromium.launch(
            headless=self.headless,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
        )
        self._context = self._browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
        )
        self._page = self._context.new_page()
        return self

    def __exit__(self, *args):
        try:
            if self._context: self._context.close()
            if self._browser: self._browser.close()
            if self._playwright: self._playwright.__exit__(*args)
        except Exception:
            pass

    def login(self) -> bool:
        """Log into LinkedIn."""
        if self._logged_in:
            return True
        log.info("[LinkedIn] Logging in as %s", LINKEDIN_EMAIL)
        try:
            self._page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded")
            time.sleep(2)
            self._page.fill("#username", LINKEDIN_EMAIL)
            self._page.fill("#password", LINKEDIN_PASSWORD)
            self._page.click("button[type='submit']")
            time.sleep(3)

            # Check if login succeeded
            if "feed" in self._page.url or "checkpoint" in self._page.url:
                self._logged_in = True
                log.info("[LinkedIn] Login successful")
                return True
            else:
                log.error("[LinkedIn] Login failed — check LINKEDIN_EMAIL and LINKEDIN_PASSWORD in .env")
                self._page.screenshot(path=str(_SCREENSHOTS_DIR / "login_failed.png"))
                return False
        except Exception as exc:
            log.error("[LinkedIn] Login error: %s", exc)
            return False

    def find_and_connect(
        self,
        company_name: str,
        message: str,
        job_titles: Optional[list[str]] = None,
    ) -> bool:
        """
        Search for founder/CTO at company and send connection request.

        Args:
            company_name: Target company name.
            message:      Personalized connection note (max 300 chars).
            job_titles:   Job titles to search for (default: founder/CTO roles).

        Returns:
            True if connection request was sent.
        """
        if not self._logged_in and not self.login():
            return False

        if job_titles is None:
            job_titles = ["Founder", "Co-Founder", "CEO", "CTO", "CPO", "Head of Product"]

        # Truncate message to LinkedIn's 300-char limit
        note = message[:297] + "..." if len(message) > 300 else message

        for title in job_titles[:3]:
            query = f"{title} {company_name}"
            search_url = f"https://www.linkedin.com/search/results/people/?keywords={urllib.parse.quote(query)}&origin=GLOBAL_SEARCH_HEADER"

            log.info("[LinkedIn] Searching: %s", query)
            self._page.goto(search_url, wait_until="domcontentloaded")
            time.sleep(3)

            # Find first result
            result = self._page.query_selector(".entity-result__title-text a, .reusable-search__result-container a[href*='/in/']")
            if not result:
                continue

            profile_url = result.get_attribute("href")
            if not profile_url:
                continue

            if not profile_url.startswith("http"):
                profile_url = "https://www.linkedin.com" + profile_url

            log.info("[LinkedIn] Found profile: %s", profile_url)
            self._page.goto(profile_url, wait_until="domcontentloaded")
            time.sleep(3)

            # Click Connect button
            connect_btn = self._page.query_selector("button:has-text('Connect'), .pvs-profile-actions button:has-text('Connect')")
            if not connect_btn:
                # Try More button then Connect
                more_btn = self._page.query_selector("button:has-text('More')")
                if more_btn:
                    more_btn.click()
                    time.sleep(1)
                    connect_btn = self._page.query_selector("div[aria-label='Connect'] span, li-icon[type='connect']")

            if not connect_btn:
                log.debug("[LinkedIn] No Connect button found for %s/%s", company_name, title)
                continue

            connect_btn.click()
            time.sleep(2)

            # Click "Add a note"
            add_note_btn = self._page.query_selector("button:has-text('Add a note')")
            if add_note_btn:
                add_note_btn.click()
                time.sleep(1)
                # Type the message
                textarea = self._page.query_selector("textarea#custom-message")
                if textarea:
                    textarea.fill(note)
                    time.sleep(1)

            # Click Send
            send_btn = self._page.query_selector("button:has-text('Send')")
            if send_btn:
                send_btn.click()
                time.sleep(2)
                # Screenshot as confirmation
                safe_name = re.sub(r"[^\w]", "_", company_name)[:40]
                screenshot_path = _SCREENSHOTS_DIR / f"sent_{safe_name}.png"
                self._page.screenshot(path=str(screenshot_path))
                log.info("[LinkedIn] Connection request sent to %s (%s) at %s", title, company_name, profile_url)
                return True

            # Close modal if something went wrong
            close_btn = self._page.query_selector("button[aria-label='Dismiss'], button.artdeco-modal__dismiss")
            if close_btn:
                close_btn.click()

        log.warning("[LinkedIn] Could not find connectable profile for %s", company_name)
        return False
