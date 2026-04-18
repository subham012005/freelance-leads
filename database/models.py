"""
Database schema definitions for the GenAI Freelance Lead Generation Agent.
Pure Python dataclasses — no ORM dependency.
Schema creation SQL lives in db_manager.py.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS companies (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL UNIQUE,
    website     TEXT,
    linkedin_url TEXT,
    github_org  TEXT,
    country     TEXT,
    industry    TEXT,
    team_size   INTEGER,
    company_type TEXT,
    description TEXT,
    created_at  TEXT    DEFAULT (datetime('now')),
    updated_at  TEXT    DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS leads (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id   INTEGER NOT NULL REFERENCES companies(id),
    score        INTEGER DEFAULT 0,
    status       TEXT    DEFAULT 'NEW',
    source       TEXT,
    discovered_at TEXT   DEFAULT (datetime('now')),
    scored_at    TEXT,
    notes        TEXT
);

CREATE TABLE IF NOT EXISTS signals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id  INTEGER NOT NULL REFERENCES companies(id),
    signal_type TEXT,
    signal_data TEXT,
    weight      INTEGER DEFAULT 0,
    detected_at TEXT    DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS outreach_queue (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id      INTEGER NOT NULL REFERENCES leads(id),
    channel      TEXT,
    subject      TEXT,
    message_body TEXT,
    status       TEXT    DEFAULT 'PENDING',
    generated_at TEXT    DEFAULT (datetime('now')),
    sent_at      TEXT
);
"""


@dataclass
class Company:
    id: Optional[int] = None
    name: str = ""
    website: Optional[str] = None
    linkedin_url: Optional[str] = None
    github_org: Optional[str] = None
    country: Optional[str] = None
    industry: Optional[str] = None
    team_size: Optional[int] = None
    company_type: Optional[str] = None
    description: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    def __repr__(self):
        return f"<Company id={self.id} name={self.name!r} country={self.country}>"


@dataclass
class Lead:
    id: Optional[int] = None
    company_id: int = 0
    score: int = 0
    status: str = "NEW"
    source: Optional[str] = None
    discovered_at: Optional[str] = None
    scored_at: Optional[str] = None
    notes: Optional[str] = None

    def __repr__(self):
        return f"<Lead id={self.id} company_id={self.company_id} score={self.score} status={self.status!r}>"


@dataclass
class Signal:
    id: Optional[int] = None
    company_id: int = 0
    signal_type: Optional[str] = None
    signal_data: Optional[str] = None
    weight: int = 0
    detected_at: Optional[str] = None

    def __repr__(self):
        return f"<Signal id={self.id} type={self.signal_type!r} weight={self.weight}>"


@dataclass
class OutreachQueue:
    id: Optional[int] = None
    lead_id: int = 0
    channel: Optional[str] = None
    subject: Optional[str] = None
    message_body: Optional[str] = None
    status: str = "PENDING"
    generated_at: Optional[str] = None
    sent_at: Optional[str] = None

    def __repr__(self):
        return f"<OutreachQueue id={self.id} lead_id={self.lead_id} channel={self.channel!r} status={self.status!r}>"
