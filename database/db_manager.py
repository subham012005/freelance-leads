"""
Database connection manager and CRUD helpers.
Uses stdlib sqlite3 — no external dependencies.
"""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from database.models import SCHEMA_SQL, Company, Lead, Signal, OutreachQueue

# ── Setup ────────────────────────────────────────────────────────────────────

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "leads.db"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def _db():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create all tables if they don't exist."""
    with _db() as conn:
        conn.executescript(SCHEMA_SQL)


# ── Row → dataclass helpers ──────────────────────────────────────────────────

def _row_to_company(row) -> Company:
    return Company(**dict(row))

def _row_to_lead(row) -> Lead:
    return Lead(**dict(row))

def _row_to_signal(row) -> Signal:
    return Signal(**dict(row))

def _row_to_outreach(row) -> OutreachQueue:
    return OutreachQueue(**dict(row))


# ── Company helpers ──────────────────────────────────────────────────────────

def upsert_company(
    name: str,
    website: Optional[str] = None,
    linkedin_url: Optional[str] = None,
    github_org: Optional[str] = None,
    country: Optional[str] = None,
    industry: Optional[str] = None,
    team_size: Optional[int] = None,
    company_type: Optional[str] = None,
    description: Optional[str] = None,
) -> Company:
    with _db() as conn:
        row = conn.execute("SELECT * FROM companies WHERE name = ?", (name,)).fetchone()
        now = _now()
        if not row:
            cur = conn.execute(
                """INSERT INTO companies
                   (name, website, linkedin_url, github_org, country, industry,
                    team_size, company_type, description, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (name, website, linkedin_url, github_org, country, industry,
                 team_size, company_type, description, now, now),
            )
            company_id = cur.lastrowid
        else:
            company_id = row["id"]
            updates = {"updated_at": now}
            if website is not None: updates["website"] = website
            if linkedin_url is not None: updates["linkedin_url"] = linkedin_url
            if github_org is not None: updates["github_org"] = github_org
            if country is not None: updates["country"] = country
            if industry is not None: updates["industry"] = industry
            if team_size is not None: updates["team_size"] = team_size
            if company_type is not None: updates["company_type"] = company_type
            if description is not None: updates["description"] = description
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE companies SET {set_clause} WHERE id = ?",
                (*updates.values(), company_id),
            )
        row = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
        return _row_to_company(row)


def get_company_by_name(name: str) -> Optional[Company]:
    with _db() as conn:
        row = conn.execute("SELECT * FROM companies WHERE name = ?", (name,)).fetchone()
        return _row_to_company(row) if row else None


def get_company_by_id(company_id: int) -> Optional[Company]:
    with _db() as conn:
        row = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
        return _row_to_company(row) if row else None


# ── Lead helpers ─────────────────────────────────────────────────────────────

def create_lead(company_id: int, source: str, notes: str = "") -> Lead:
    with _db() as conn:
        row = conn.execute(
            "SELECT * FROM leads WHERE company_id = ? AND source = ?",
            (company_id, source),
        ).fetchone()
        if row:
            return _row_to_lead(row)
        now = _now()
        cur = conn.execute(
            """INSERT INTO leads (company_id, source, notes, score, status, discovered_at)
               VALUES (?,?,?,0,'NEW',?)""",
            (company_id, source, notes, now),
        )
        row = conn.execute("SELECT * FROM leads WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _row_to_lead(row)


def get_unscored_leads() -> list[Lead]:
    """Return all leads with status NEW (not yet scored)."""
    with _db() as conn:
        rows = conn.execute("SELECT * FROM leads WHERE status = 'NEW'").fetchall()
        return [_row_to_lead(r) for r in rows]


def get_all_scored_leads() -> list[Lead]:
    """Return all leads that have already been scored (QUALIFIED or HIGH_VALUE_LEAD)."""
    with _db() as conn:
        rows = conn.execute(
            "SELECT * FROM leads WHERE status IN ('QUALIFIED', 'HIGH_VALUE_LEAD')"
        ).fetchall()
        return [_row_to_lead(r) for r in rows]


def reset_all_scores() -> int:
    """
    Reset all QUALIFIED leads back to NEW so they get re-scored.
    HIGH_VALUE_LEADs that already have outreach are left untouched.
    Returns the number of leads reset.
    """
    with _db() as conn:
        # Only reset QUALIFIED — don't touch leads that already have outreach
        cur = conn.execute(
            """UPDATE leads SET status='NEW', score=0, scored_at=NULL
               WHERE status = 'QUALIFIED'"""
        )
        reset_count = cur.rowcount
        # Also reset HIGH_VALUE_LEADs that don't have outreach yet
        cur2 = conn.execute(
            """UPDATE leads SET status='NEW', score=0, scored_at=NULL
               WHERE status = 'HIGH_VALUE_LEAD'
               AND NOT EXISTS (
                   SELECT 1 FROM outreach_queue oq WHERE oq.lead_id = leads.id
               )"""
        )
        reset_count += cur2.rowcount
    return reset_count


def update_lead_score(lead_id: int, score: int, threshold: int = 30) -> None:
    """Update a lead's score. Uses threshold param so config changes take effect."""
    status = "HIGH_VALUE_LEAD" if score >= threshold else "QUALIFIED"
    now = _now()
    with _db() as conn:
        conn.execute(
            "UPDATE leads SET score=?, status=?, scored_at=? WHERE id=?",
            (score, status, now, lead_id),
        )


def get_high_value_leads_without_outreach() -> list[Lead]:
    with _db() as conn:
        rows = conn.execute(
            """SELECT l.* FROM leads l
               WHERE l.status = 'HIGH_VALUE_LEAD'
               AND NOT EXISTS (
                   SELECT 1 FROM outreach_queue oq WHERE oq.lead_id = l.id
               )"""
        ).fetchall()
        return [_row_to_lead(r) for r in rows]


def get_lead_by_id(lead_id: int) -> Optional[Lead]:
    with _db() as conn:
        row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
        return _row_to_lead(row) if row else None


# ── Signal helpers ────────────────────────────────────────────────────────────

def add_signal(company_id: int, signal_type: str, signal_data: dict, weight: int) -> Signal:
    now = _now()
    with _db() as conn:
        cur = conn.execute(
            """INSERT INTO signals (company_id, signal_type, signal_data, weight, detected_at)
               VALUES (?,?,?,?,?)""",
            (company_id, signal_type, json.dumps(signal_data), weight, now),
        )
        row = conn.execute("SELECT * FROM signals WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _row_to_signal(row)


def get_signals_for_company(company_id: int) -> list[Signal]:
    with _db() as conn:
        rows = conn.execute("SELECT * FROM signals WHERE company_id = ?", (company_id,)).fetchall()
        return [_row_to_signal(r) for r in rows]


# ── Outreach helpers ─────────────────────────────────────────────────────────

def add_outreach(lead_id: int, channel: str, subject: str, message_body: str) -> OutreachQueue:
    now = _now()
    with _db() as conn:
        cur = conn.execute(
            """INSERT INTO outreach_queue (lead_id, channel, subject, message_body, status, generated_at)
               VALUES (?,?,?,?,'PENDING',?)""",
            (lead_id, channel, subject, message_body, now),
        )
        row = conn.execute("SELECT * FROM outreach_queue WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _row_to_outreach(row)


def get_pending_outreach() -> list[OutreachQueue]:
    with _db() as conn:
        rows = conn.execute("SELECT * FROM outreach_queue WHERE status = 'PENDING'").fetchall()
        return [_row_to_outreach(r) for r in rows]


def mark_outreach_sent(outreach_id: int) -> None:
    now = _now()
    with _db() as conn:
        conn.execute(
            "UPDATE outreach_queue SET status='SENT', sent_at=? WHERE id=?",
            (now, outreach_id),
        )


def count_all() -> dict:
    with _db() as conn:
        n_companies  = conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
        n_leads      = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
        n_new        = conn.execute("SELECT COUNT(*) FROM leads WHERE status='NEW'").fetchone()[0]
        n_qualified  = conn.execute("SELECT COUNT(*) FROM leads WHERE status='QUALIFIED'").fetchone()[0]
        n_hv         = conn.execute("SELECT COUNT(*) FROM leads WHERE status='HIGH_VALUE_LEAD'").fetchone()[0]
        n_outreach   = conn.execute("SELECT COUNT(*) FROM outreach_queue").fetchone()[0]
        n_pending    = conn.execute("SELECT COUNT(*) FROM outreach_queue WHERE status='PENDING'").fetchone()[0]
        n_sent       = conn.execute("SELECT COUNT(*) FROM outreach_queue WHERE status='SENT'").fetchone()[0]
    return {
        "companies":        n_companies,
        "leads":            n_leads,
        "leads_new":        n_new,
        "leads_qualified":  n_qualified,
        "high_value_leads": n_hv,
        "outreach_total":   n_outreach,
        "outreach_pending": n_pending,
        "outreach_sent":    n_sent,
    }
