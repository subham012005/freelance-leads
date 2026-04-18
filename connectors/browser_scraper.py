"""
Browser Scraper — Playwright-based browser automation for Tier 3 fallback.

Provides a BrowserSession context manager that opens a real Chromium browser,
navigates to URLs, waits for content, and returns rendered HTML.

Playwright is installed automatically on first use if missing.

Usage:
    from connectors.browser_scraper import BrowserSession, is_playwright_available

    if is_playwright_available():
        with BrowserSession(headless=True) as browser:
            html = browser.get("https://example.com", wait_for_selector="h1")
"""

import subprocess
import sys
import time
from typing import Optional
from utils.logger import get_logger

log = get_logger("browser_scraper")

# Cache the availability check result
_playwright_available: Optional[bool] = None


def is_playwright_available() -> bool:
    """
    Return True if Playwright + Chromium are installed and usable.
    Attempts auto-install on first call if not found.
    Result is cached after the first check.
    """
    global _playwright_available
    if _playwright_available is not None:
        return _playwright_available

    # 1. Check if already importable
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
        _playwright_available = True
        log.debug("[browser] Playwright already installed")
        return True
    except ImportError:
        pass

    # 2. Try to install automatically
    log.info("[browser] Playwright not found — attempting auto-install...")
    try:
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "playwright"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.check_call(
            [sys.executable, "-m", "playwright", "install", "chromium", "--with-deps"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        from playwright.sync_api import sync_playwright  # noqa: F401
        log.info("[browser] Playwright installed successfully")
        _playwright_available = True
        return True
    except Exception as exc:
        log.warning("[browser] Could not auto-install Playwright: %s", exc)
        log.warning("[browser] To install manually: pip install playwright && playwright install chromium")
        _playwright_available = False
        return False


def _ensure_playwright() -> bool:
    """Alias kept for internal use."""
    return is_playwright_available()


class BrowserSession:
    """
    Context manager for a Playwright Chromium browser session.

    Args:
        headless: Run without a visible window (default True).
                  Set False to watch the browser — useful for debugging.
        slow_mo:  Milliseconds to slow each action (for debugging).
        timeout:  Default page load timeout in milliseconds.
    """

    def __init__(
        self,
        headless: bool = True,
        slow_mo: int = 0,
        timeout: int = 30_000,
    ):
        self.headless = headless
        self.slow_mo = slow_mo
        self.timeout = timeout
        self._playwright = None
        self._browser = None
        self._context = None

    def __enter__(self) -> "BrowserSession":
        if not is_playwright_available():
            raise RuntimeError(
                "Playwright is not available. "
                "Install with: pip install playwright && playwright install chromium"
            )

        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().__enter__()
        self._browser = self._playwright.chromium.launch(
            headless=self.headless,
            slow_mo=self.slow_mo,
            args=[
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
            ],
        )
        self._context = self._browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="en-US",
            timezone_id="America/New_York",
            java_script_enabled=True,
        )
        # Block images/fonts to speed up scraping
        self._context.route(
            "**/*.{png,jpg,jpeg,gif,webp,svg,ico,woff,woff2,ttf,eot}",
            lambda route: route.abort(),
        )
        log.info("[browser] Chromium started (headless=%s)", self.headless)
        return self

    def __exit__(self, *args):
        try:
            if self._context:
                self._context.close()
            if self._browser:
                self._browser.close()
            if self._playwright:
                self._playwright.__exit__(*args)
        except Exception as exc:
            log.warning("[browser] Error during shutdown: %s", exc)
        log.info("[browser] Chromium closed")

    def get(
        self,
        url: str,
        wait_for_selector: Optional[str] = None,
        wait_seconds: float = 2.0,
        scroll: bool = False,
        retries: int = 2,
    ) -> Optional[str]:
        """
        Navigate to `url` and return the fully rendered HTML.

        Args:
            url:               URL to load.
            wait_for_selector: CSS selector to wait for before capturing HTML.
            wait_seconds:      Extra seconds to wait after load (lazy content).
            scroll:            Scroll to bottom to trigger lazy-loaded items.
            retries:           Retry attempts on failure.

        Returns:
            Rendered HTML string, or None on failure.
        """
        for attempt in range(1, retries + 2):
            page = None
            try:
                page = self._context.new_page()
                page.set_default_timeout(self.timeout)

                log.debug("[browser] GET %s (attempt %d)", url, attempt)
                page.goto(url, wait_until="domcontentloaded")

                if wait_for_selector:
                    try:
                        page.wait_for_selector(wait_for_selector, timeout=8_000)
                    except Exception:
                        log.debug("[browser] Selector %r not found — continuing anyway", wait_for_selector)

                if wait_seconds > 0:
                    time.sleep(wait_seconds)

                if scroll:
                    for _ in range(4):
                        page.evaluate("window.scrollBy(0, window.innerHeight)")
                        time.sleep(0.4)

                html = page.content()
                log.debug("[browser] Received %d chars from %s", len(html), url)
                return html

            except Exception as exc:
                log.warning("[browser] Attempt %d/%d failed for %s: %s", attempt, retries + 1, url, exc)
                if attempt > retries:
                    log.error("[browser] All retries exhausted for %s", url)
                    return None
            finally:
                if page:
                    try:
                        page.close()
                    except Exception:
                        pass

        return None

    def get_text(self, url: str, **kwargs) -> str:
        """Convenience: navigate to url and return clean plain text."""
        from bs4 import BeautifulSoup
        html = self.get(url, **kwargs)
        if not html:
            return ""
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header"]):
            tag.decompose()
        return " ".join(soup.get_text(separator=" ").split())[:2000]
