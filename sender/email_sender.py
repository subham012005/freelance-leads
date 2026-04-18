"""
Email Sender — sends outreach emails via SMTP.

Supports:
  - Gmail (App Password)
  - Outlook / Hotmail
  - Any SMTP provider

Configuration in .env:
  EMAIL_PROVIDER=gmail          # gmail | outlook | custom
  EMAIL_ADDRESS=you@gmail.com
  EMAIL_PASSWORD=your_app_password   # Gmail: 16-char App Password
  SMTP_HOST=smtp.gmail.com      # only needed for EMAIL_PROVIDER=custom
  SMTP_PORT=587                 # only needed for EMAIL_PROVIDER=custom

Gmail setup:
  1. Enable 2FA on your Google account
  2. Go to myaccount.google.com/apppasswords
  3. Create an App Password for "Mail"
  4. Put the 16-char password in EMAIL_PASSWORD
"""

import os
import smtplib
import time
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional
from utils.logger import get_logger

log = get_logger("email_sender")

# SMTP provider presets
_PROVIDERS = {
    "gmail":   {"host": "smtp.gmail.com",        "port": 587},
    "outlook": {"host": "smtp-mail.outlook.com", "port": 587},
    "yahoo":   {"host": "smtp.mail.yahoo.com",   "port": 587},
    "zoho":    {"host": "smtp.zoho.com",          "port": 587},
}

EMAIL_PROVIDER = os.getenv("EMAIL_PROVIDER", "gmail").lower()
EMAIL_ADDRESS  = os.getenv("EMAIL_ADDRESS", "")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD", "")
SMTP_HOST      = os.getenv("SMTP_HOST", "")
SMTP_PORT      = int(os.getenv("SMTP_PORT", "587"))


def _get_smtp_settings() -> tuple[str, int]:
    if EMAIL_PROVIDER == "custom":
        return SMTP_HOST, SMTP_PORT
    preset = _PROVIDERS.get(EMAIL_PROVIDER, _PROVIDERS["gmail"])
    return preset["host"], preset["port"]


def is_configured() -> bool:
    """Return True if email credentials are present."""
    return bool(EMAIL_ADDRESS and EMAIL_PASSWORD)


def send_email(
    to_address: str,
    subject: str,
    body: str,
    from_name: str = "GenAI Consultant",
    dry_run: bool = False,
) -> bool:
    """
    Send a single email.

    Args:
        to_address:  Recipient email address.
        subject:     Email subject line.
        body:        Plain-text message body.
        from_name:   Display name for the sender.
        dry_run:     If True, log the email but don't actually send it.

    Returns:
        True on success, False on failure.
    """
    if not is_configured():
        log.error("Email not configured — set EMAIL_ADDRESS and EMAIL_PASSWORD in .env")
        return False

    if dry_run:
        log.info("[DRY RUN] Would send email to %s | Subject: %s", to_address, subject)
        log.info("[DRY RUN] Body preview: %s...", body[:100])
        return True

    host, port = _get_smtp_settings()

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = f"{from_name} <{EMAIL_ADDRESS}>"
    msg["To"]      = to_address
    msg.attach(MIMEText(body, "plain", "utf-8"))

    try:
        with smtplib.SMTP(host, port, timeout=30) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(EMAIL_ADDRESS, EMAIL_PASSWORD)
            server.sendmail(EMAIL_ADDRESS, to_address, msg.as_string())
        log.info("Email sent -> %s | %s", to_address, subject)
        return True
    except smtplib.SMTPAuthenticationError:
        log.error("SMTP auth failed — check EMAIL_ADDRESS and EMAIL_PASSWORD in .env")
        return False
    except smtplib.SMTPRecipientsRefused:
        log.error("Recipient refused: %s", to_address)
        return False
    except Exception as exc:
        log.error("Failed to send email to %s: %s", to_address, exc)
        return False


def test_connection() -> bool:
    """Test SMTP connection and credentials without sending anything."""
    if not is_configured():
        log.error("Email not configured — set EMAIL_ADDRESS and EMAIL_PASSWORD in .env")
        return False
    host, port = _get_smtp_settings()
    try:
        with smtplib.SMTP(host, port, timeout=10) as server:
            server.ehlo()
            server.starttls()
            server.login(EMAIL_ADDRESS, EMAIL_PASSWORD)
        log.info("SMTP connection OK — %s via %s:%d", EMAIL_ADDRESS, host, port)
        return True
    except Exception as exc:
        log.error("SMTP connection failed: %s", exc)
        return False
