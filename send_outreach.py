"""
Outreach Send Manager — reads outreach_queue.json and sends messages
through the appropriate channel (email / LinkedIn / contact form).

Usage:
    python send_outreach.py --dry-run          # Preview without sending
    python send_outreach.py --channel email    # Send emails only
    python send_outreach.py --channel linkedin # Send LinkedIn requests only
    python send_outreach.py --channel contact  # Submit contact forms only
    python send_outreach.py --all              # Send all channels
    python send_outreach.py --limit 10         # Send max 10 messages
    python send_outreach.py --visible          # Show browser window
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils.logger import get_logger
from database.db_manager import init_db, mark_outreach_sent

log = get_logger("send_outreach")

QUEUE_FILE = Path(__file__).resolve().parents[1] / "data" / "outreach_queue.json"


def load_queue() -> list[dict]:
    if not QUEUE_FILE.exists():
        log.error("outreach_queue.json not found — run the pipeline first")
        return []
    with open(QUEUE_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_queue(items: list[dict]) -> None:
    with open(QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False, default=str)


def print_summary(items: list[dict]) -> None:
    pending   = [i for i in items if i.get("status") == "PENDING"]
    sent      = [i for i in items if i.get("status") == "SENT"]
    skipped   = [i for i in items if i.get("status") == "SKIPPED"]
    by_channel = {}
    for i in pending:
        c = i.get("channel", "?")
        by_channel[c] = by_channel.get(c, 0) + 1

    print("\n" + "=" * 60)
    print("  OUTREACH QUEUE SUMMARY")
    print("=" * 60)
    print(f"  Total items  : {len(items)}")
    print(f"  PENDING      : {len(pending)}")
    print(f"  SENT         : {len(sent)}")
    print(f"  SKIPPED      : {len(skipped)}")
    print(f"\n  Pending by channel:")
    for ch, count in by_channel.items():
        print(f"    {ch:<20} {count}")
    print("=" * 60 + "\n")

    # Show first 5 pending
    if pending:
        print("  First 5 pending messages:")
        for item in pending[:5]:
            print(f"\n  Company : {item.get('to_company', '?')}")
            print(f"  Channel : {item.get('channel', '?')}")
            print(f"  Subject : {item.get('subject', item.get('connection_note', '')[:60])}")
            body = item.get('body') or item.get('full_message') or item.get('message', '')
            print(f"  Preview : {body[:120]}...")
        print()


def send_email_items(items: list[dict], dry_run: bool, delay: float) -> tuple[int, int]:
    from sender.email_sender import send_email, is_configured

    if not is_configured():
        log.warning("Email not configured — set EMAIL_ADDRESS and EMAIL_PASSWORD in .env")
        log.warning("Skipping %d email items", len(items))
        return 0, len(items)

    sent_count = 0
    failed_count = 0

    for item in items:
        to_addr = item.get("to_email", "")
        if not to_addr:
            # Try to find email from website domain
            website = item.get("to_website", "")
            if website:
                domain = website.replace("https://", "").replace("http://", "").split("/")[0]
                to_addr = f"hello@{domain}"
                log.info("[Email] No direct email — trying %s", to_addr)
            else:
                log.warning("[Email] No email address for %s — skipping", item.get("to_company"))
                failed_count += 1
                continue

        success = send_email(
            to_address=to_addr,
            subject=item.get("subject", ""),
            body=item.get("body", ""),
            dry_run=dry_run,
        )

        if success:
            item["status"] = "SENT" if not dry_run else "PENDING"
            if not dry_run:
                mark_outreach_sent(item["outreach_id"])
            sent_count += 1
        else:
            failed_count += 1

        if not dry_run:
            time.sleep(delay)

    return sent_count, failed_count


def send_linkedin_items(items: list[dict], dry_run: bool, delay: float, headless: bool) -> tuple[int, int]:
    from sender.linkedin_sender import LinkedInSender, is_configured

    if not is_configured():
        log.warning("LinkedIn not configured — set LINKEDIN_EMAIL and LINKEDIN_PASSWORD in .env")
        return 0, len(items)

    sent_count = 0
    failed_count = 0

    if dry_run:
        for item in items:
            log.info("[DRY RUN][LinkedIn] Would send to %s | Note: %s...",
                     item.get("to_company"), item.get("connection_note", "")[:60])
            sent_count += 1
        return sent_count, 0

    with LinkedInSender(headless=headless) as sender:
        if not sender.login():
            return 0, len(items)

        for item in items:
            company = item.get("to_company", "")
            message = item.get("connection_note") or item.get("full_message", "")

            success = sender.find_and_connect(company_name=company, message=message)

            if success:
                item["status"] = "SENT"
                mark_outreach_sent(item["outreach_id"])
                sent_count += 1
            else:
                failed_count += 1

            time.sleep(delay)

    return sent_count, failed_count


def send_contact_form_items(items: list[dict], dry_run: bool, delay: float, headless: bool) -> tuple[int, int]:
    from sender.contact_form_sender import ContactFormSender

    sent_count = 0
    failed_count = 0

    with ContactFormSender(headless=headless) as sender:
        for item in items:
            company = item.get("to_company", "")
            website = item.get("website") or item.get("to_website", "")
            subject = item.get("subject", "")
            message = item.get("message") or item.get("body", "")

            success = sender.submit_contact_form(
                website=website,
                company_name=company,
                subject=subject,
                message=message,
                dry_run=dry_run,
            )

            if success:
                item["status"] = "SENT" if not dry_run else "PENDING"
                if not dry_run:
                    mark_outreach_sent(item["outreach_id"])
                sent_count += 1
            else:
                failed_count += 1

            if not dry_run:
                time.sleep(delay)

    return sent_count, failed_count


def main():
    parser = argparse.ArgumentParser(
        description="Send outreach messages from the queue",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--dry-run",  action="store_true", help="Preview messages without sending")
    parser.add_argument("--all",      action="store_true", help="Send all channels")
    parser.add_argument("--channel",  choices=["email", "linkedin", "contact"], help="Send specific channel only")
    parser.add_argument("--limit",    type=int, default=0, help="Max messages to send (0 = no limit)")
    parser.add_argument("--delay",    type=float, default=5.0, help="Seconds between sends (default: 5)")
    parser.add_argument("--visible",  action="store_true", help="Show browser window")
    parser.add_argument("--summary",  action="store_true", help="Print queue summary and exit")
    args = parser.parse_args()

    if args.visible:
        os.environ["BROWSER_HEADLESS"] = "false"

    init_db()

    items = load_queue()
    if not items:
        print("Queue is empty. Run the pipeline first: python main.py")
        return 0

    print_summary(items)

    if args.summary:
        return 0

    # Filter to PENDING only
    pending = [i for i in items if i.get("status") == "PENDING"]
    if not pending:
        print("No PENDING items in queue.")
        return 0

    # Apply channel filter
    if args.channel:
        ch_map = {"email": "email", "linkedin": "linkedin", "contact": "contact_form"}
        target_channel = ch_map.get(args.channel, args.channel)
        pending = [i for i in pending if i.get("channel") == target_channel]
        log.info("Filtered to channel=%s: %d items", target_channel, len(pending))
    elif not args.all:
        # Default: only email if --all not specified
        pending = [i for i in pending if i.get("channel") == "email"]
        log.info("Defaulting to email channel only (%d items). Use --all or --channel to change.", len(pending))

    # Apply limit
    if args.limit > 0:
        pending = pending[:args.limit]
        log.info("Limited to %d items", args.limit)

    if not pending:
        print("No items match your filter.")
        return 0

    headless = not args.visible
    dry_run = args.dry_run
    delay = args.delay

    if dry_run:
        print(f"\n{'='*60}")
        print(f"  DRY RUN — {len(pending)} messages will be previewed, NOT sent")
        print(f"{'='*60}\n")
    else:
        print(f"\n{'='*60}")
        print(f"  SENDING {len(pending)} messages (delay={delay}s between each)")
        print(f"  Press Ctrl+C to stop at any time")
        print(f"{'='*60}\n")

    total_sent = 0
    total_failed = 0

    # Group by channel
    email_items   = [i for i in pending if i.get("channel") == "email"]
    linkedin_items = [i for i in pending if i.get("channel") == "linkedin"]
    contact_items  = [i for i in pending if i.get("channel") == "contact_form"]

    try:
        if email_items:
            log.info("Sending %d emails...", len(email_items))
            s, f = send_email_items(email_items, dry_run, delay)
            total_sent += s; total_failed += f
            log.info("Email: %d sent, %d failed", s, f)

        if linkedin_items:
            log.info("Sending %d LinkedIn requests...", len(linkedin_items))
            s, f = send_linkedin_items(linkedin_items, dry_run, delay, headless)
            total_sent += s; total_failed += f
            log.info("LinkedIn: %d sent, %d failed", s, f)

        if contact_items:
            log.info("Submitting %d contact forms...", len(contact_items))
            s, f = send_contact_form_items(contact_items, dry_run, delay, headless)
            total_sent += s; total_failed += f
            log.info("Contact forms: %d sent, %d failed", s, f)

    except KeyboardInterrupt:
        log.info("Stopped by user")

    # Save updated statuses back to queue
    if not dry_run:
        save_queue(items)

    print(f"\n{'='*60}")
    print(f"  DONE — {total_sent} sent, {total_failed} failed")
    if dry_run:
        print(f"  (DRY RUN — nothing was actually sent)")
    print(f"{'='*60}\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
