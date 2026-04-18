"""
Contact Form Sender — uses Playwright browser to find and submit company contact forms.

How it works:
  1. Opens the company website
  2. Finds the contact page (tries /contact, /contact-us, footer links)
  3. Fills in name, email, subject, message fields
  4. Submits the form
  5. Takes a screenshot as proof

Configuration in .env:
  YOUR_NAME=Your Full Name
  YOUR_EMAIL=you@email.com
  YOUR_TITLE=Generative AI Consultant
"""

import os
import re
import time
from pathlib import Path
from typing import Optional
from utils.logger import get_logger

log = get_logger("contact_form_sender")

YOUR_NAME     = os.getenv("YOUR_NAME", "")
YOUR_EMAIL    = os.getenv("EMAIL_ADDRESS", "")
YOUR_TITLE    = os.getenv("YOUR_TITLE", "Generative AI Consultant")
BROWSER_HEADLESS = os.getenv("BROWSER_HEADLESS", "true").lower() != "false"

_SCREENSHOTS_DIR = Path(__file__).resolve().parents[1] / "data" / "contact_form_screenshots"

_CONTACT_PATHS = [
    "/contact", "/contact-us", "/contact-us/", "/contact/",
    "/get-in-touch", "/reach-out", "/talk-to-us", "/hello",
    "/about/contact",
]

_NAME_SELECTORS = [
    "input[name='name']", "input[name='full_name']", "input[name='fullName']",
    "input[id*='name']", "input[placeholder*='name' i]", "input[placeholder*='Name' i]",
]
_EMAIL_SELECTORS = [
    "input[type='email']", "input[name='email']",
    "input[id*='email']", "input[placeholder*='email' i]",
]
_SUBJECT_SELECTORS = [
    "input[name='subject']", "input[id*='subject']",
    "input[placeholder*='subject' i]",
]
_MESSAGE_SELECTORS = [
    "textarea[name='message']", "textarea[name='body']",
    "textarea[id*='message']", "textarea[placeholder*='message' i]",
    "textarea",
]
_SUBMIT_SELECTORS = [
    "button[type='submit']", "input[type='submit']",
    "button:has-text('Send')", "button:has-text('Submit')",
    "button:has-text('Send Message')", "button:has-text('Get in touch')",
]


class ContactFormSender:
    """Submits contact forms using a Playwright browser."""

    def __init__(self, headless: bool = True):
        self.headless = headless
        self._playwright = None
        self._browser = None
        self._context = None
        _SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._playwright = sync_playwright().__enter__()
        self._browser = self._playwright.chromium.launch(
            headless=self.headless,
            args=["--no-sandbox"],
        )
        self._context = self._browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
        )
        return self

    def __exit__(self, *args):
        try:
            if self._context: self._context.close()
            if self._browser: self._browser.close()
            if self._playwright: self._playwright.__exit__(*args)
        except Exception:
            pass

    def _find_contact_url(self, page, base_url: str) -> Optional[str]:
        """Try common contact page paths, then look for footer links."""
        for path in _CONTACT_PATHS:
            url = base_url.rstrip("/") + path
            try:
                resp = page.goto(url, wait_until="domcontentloaded", timeout=8000)
                if resp and resp.status == 200:
                    # Check page has a form
                    if page.query_selector("form"):
                        log.debug("[ContactForm] Found contact page at %s", url)
                        return url
            except Exception:
                pass

        # Look for contact link in footer
        try:
            page.goto(base_url, wait_until="domcontentloaded", timeout=10000)
            time.sleep(1)
            links = page.query_selector_all("a[href*='contact']")
            for link in links[:5]:
                href = link.get_attribute("href")
                if href:
                    if href.startswith("/"):
                        href = base_url.rstrip("/") + href
                    elif not href.startswith("http"):
                        href = base_url.rstrip("/") + "/" + href
                    try:
                        resp = page.goto(href, wait_until="domcontentloaded", timeout=8000)
                        if resp and resp.status == 200 and page.query_selector("form"):
                            return href
                    except Exception:
                        pass
        except Exception:
            pass

        return None

    def _fill_field(self, page, selectors: list[str], value: str) -> bool:
        for sel in selectors:
            el = page.query_selector(sel)
            if el and el.is_visible():
                try:
                    el.fill(value)
                    return True
                except Exception:
                    pass
        return False

    def submit_contact_form(
        self,
        website: str,
        company_name: str,
        subject: str,
        message: str,
        dry_run: bool = False,
    ) -> bool:
        """
        Find and fill the contact form on a company's website.

        Args:
            website:      Company website URL.
            company_name: Used for screenshot naming and logging.
            subject:      Form subject line.
            message:      Message body.
            dry_run:      If True, fill form but don't submit.

        Returns:
            True on success.
        """
        if not website or not website.startswith("http"):
            log.warning("[ContactForm] No valid website for %s", company_name)
            return False

        if not YOUR_NAME or not YOUR_EMAIL:
            log.error("[ContactForm] Set YOUR_NAME and EMAIL_ADDRESS in .env")
            return False

        page = self._context.new_page()
        try:
            # Find contact page
            contact_url = self._find_contact_url(page, website)
            if not contact_url:
                log.warning("[ContactForm] No contact form found for %s (%s)", company_name, website)
                return False

            log.info("[ContactForm] Submitting form at %s for %s", contact_url, company_name)
            page.goto(contact_url, wait_until="domcontentloaded")
            time.sleep(2)

            # Fill fields
            self._fill_field(page, _NAME_SELECTORS, YOUR_NAME)
            self._fill_field(page, _EMAIL_SELECTORS, YOUR_EMAIL)
            self._fill_field(page, _SUBJECT_SELECTORS, subject)
            self._fill_field(page, _MESSAGE_SELECTORS, message)

            time.sleep(1)

            # Screenshot before submit
            safe_name = re.sub(r"[^\w]", "_", company_name)[:40]
            page.screenshot(path=str(_SCREENSHOTS_DIR / f"before_submit_{safe_name}.png"))

            if dry_run:
                log.info("[ContactForm][DRY RUN] Form filled for %s — not submitting", company_name)
                return True

            # Submit
            submitted = False
            for sel in _SUBMIT_SELECTORS:
                btn = page.query_selector(sel)
                if btn and btn.is_visible():
                    btn.click()
                    submitted = True
                    break

            if not submitted:
                log.warning("[ContactForm] Could not find submit button for %s", company_name)
                return False

            time.sleep(3)
            page.screenshot(path=str(_SCREENSHOTS_DIR / f"after_submit_{safe_name}.png"))
            log.info("[ContactForm] Form submitted for %s", company_name)
            return True

        except Exception as exc:
            log.error("[ContactForm] Error for %s: %s", company_name, exc)
            return False
        finally:
            page.close()
