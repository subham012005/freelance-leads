"""
Outreach Agent — formats and exports outreach messages to data/outreach_queue.json.
Does NOT send messages automatically — all messages require human review first.
"""

import json
from pathlib import Path

from database.db_manager import get_pending_outreach, get_company_by_id, get_lead_by_id
from database.models import OutreachQueue, Company
from utils.logger import get_logger

log = get_logger("outreach_agent")
_QUEUE_FILE = Path(__file__).resolve().parents[1] / "data" / "outreach_queue.json"
_QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)


def _format_email(item: OutreachQueue, company: Company) -> dict:
    return {"channel": "email", "to_company": company.name if company else "Unknown",
            "to_website": company.website if company else "", "subject": item.subject, "body": item.message_body,
            "instructions": "Find contact email via Hunter.io or company website. Review before sending."}


def _format_linkedin(item: OutreachQueue, company: Company) -> dict:
    body = item.message_body or ""
    return {"channel": "linkedin", "to_company": company.name if company else "Unknown",
            "linkedin_url": company.linkedin_url if company else "",
            "connection_note": body[:280] + "..." if len(body) > 280 else body,
            "full_message": body, "instructions": "Find founder/CTO on LinkedIn. Send connection request with note."}


def _format_contact_form(item: OutreachQueue, company: Company) -> dict:
    site = company.website if company else "company website"
    return {"channel": "contact_form", "to_company": company.name if company else "Unknown",
            "website": company.website if company else "", "subject": item.subject, "message": item.message_body,
            "instructions": f"Visit {site}/contact and submit via contact form."}


_FORMATTERS = {"email": _format_email, "linkedin": _format_linkedin, "contact_form": _format_contact_form}


class OutreachAgent:

    def _load_existing_queue(self) -> list[dict]:
        if _QUEUE_FILE.exists():
            try:
                return json.loads(_QUEUE_FILE.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, IOError):
                return []
        return []

    def _save_queue(self, items: list[dict]) -> None:
        _QUEUE_FILE.write_text(json.dumps(items, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        log.info("Saved %d items to %s", len(items), _QUEUE_FILE)

    def export_queue(self) -> dict[str, int]:
        log.info("=" * 60)
        log.info("Outreach Agent — exporting queue")
        log.info("=" * 60)
        pending_items = get_pending_outreach()
        log.info("Found %d PENDING outreach items", len(pending_items))
        existing_queue = self._load_existing_queue()
        existing_ids = {item.get("outreach_id") for item in existing_queue}
        new_entries = []
        channel_counts: dict[str, int] = {}
        for item in pending_items:
            if item.id in existing_ids:
                continue
            lead = get_lead_by_id(item.lead_id)
            company = get_company_by_id(lead.company_id) if lead else None
            formatter = _FORMATTERS.get(item.channel)
            if not formatter:
                continue
            entry = {"outreach_id": item.id, "lead_id": item.lead_id,
                     "company_id": company.id if company else None,
                     "generated_at": item.generated_at, "status": item.status,
                     **formatter(item, company)}
            new_entries.append(entry)
            channel_counts[item.channel] = channel_counts.get(item.channel, 0) + 1
            log.info("Queued: id=%d channel=%s company=%s", item.id, item.channel, company.name if company else "?")
        self._save_queue(existing_queue + new_entries)
        log.info("=" * 60)
        log.info("Export complete — %d new items | channels: %s", len(new_entries), channel_counts)
        log.info("=" * 60)
        return {"total_pending": len(pending_items), "exported": len(new_entries), "by_channel": channel_counts}

    def run(self) -> dict[str, int]:
        return self.export_queue()

    def print_queue_summary(self) -> None:
        if not _QUEUE_FILE.exists():
            print("No outreach queue file found.")
            return
        items = json.loads(_QUEUE_FILE.read_text(encoding="utf-8"))
        print(f"\n{'='*60}")
        print(f"OUTREACH QUEUE — {len(items)} items")
        print(f"{'='*60}")
        by_company: dict[str, list[dict]] = {}
        for item in items:
            by_company.setdefault(item.get("to_company", "Unknown"), []).append(item)
        for company, entries in by_company.items():
            print(f"\n  {company}")
            print(f"   Channels : {', '.join(e['channel'] for e in entries)}")
            print(f"   Subject  : {entries[0].get('subject', '')}")
            print(f"   Status   : {entries[0].get('status', 'PENDING')}")
        print(f"\n{'='*60}\n")
