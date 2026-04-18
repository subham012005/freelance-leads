# GenAI Freelance Lead Generation Agent — System Plan

## Overview

A fully autonomous multi-agent system that discovers US/UK companies in need of generative AI services, qualifies them, personalizes outreach, and queues messages for review before sending.

---

## System Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                     Automation Layer                        │
│              scheduler.py + workflow_manager.py             │
└────────────────┬────────────────────────────────────────────┘
                 │
    ┌────────────▼─────────────┐
    │    Lead Discovery Agent   │◄── GitHub, Job Boards,
    │  lead_discovery_agent.py  │    ProductHunt, Reddit,
    └────────────┬─────────────┘    Funding APIs
                 │ discovered leads
    ┌────────────▼─────────────┐
    │  Lead Qualification Agent │
    │  lead_scoring_agent.py    │◄── Weighted scoring model
    └────────────┬─────────────┘
                 │ HIGH_VALUE_LEAD
    ┌────────────▼─────────────┐
    │  Personalization Agent    │◄── Company website,
    │  personalization_agent.py │    Claude API
    └────────────┬─────────────┘
                 │ personalized message
    ┌────────────▼─────────────┐
    │     Outreach Agent        │
    │    outreach_agent.py      │──► /data/outreach_queue.json
    └──────────────────────────┘

              All agents ──► SQLite DB (leads.db)
              All agents ──► Logger (system.log)
```

---

## Agent Responsibilities

### 1. Lead Discovery Agent
- Monitors GitHub for repos using LLM keywords (LLM, RAG, OpenAI API, GPT)
- Scrapes job boards (LinkedIn, Indeed) for AI engineer postings
- Monitors ProductHunt for new AI-adjacent launches
- Monitors Reddit (r/startups, r/entrepreneur) for AI discussion signals
- Monitors Google News RSS for funding announcements
- Stores raw leads and signals to SQLite

### 2. Lead Qualification Agent
- Pulls unscored leads from DB
- Applies weighted scoring:
  - Recent funding (Series A/B/Seed) → +40
  - AI/ML job posting → +30
  - SaaS company type → +20
  - Team size < 50 → +10
  - GitHub LLM activity → +15
  - ProductHunt launch → +10
  - Reddit signal → +5
- Leads with score ≥ 60 → HIGH_VALUE_LEAD
- Updates lead record in DB

### 3. Personalization Agent
- Fetches company website for context
- Uses Claude API to generate a personalized outreach message
- Message explains: what they're building, how GenAI can accelerate it, specific value prop
- Stores message in DB linked to lead

### 4. Outreach Agent
- Formats final messages for email, LinkedIn, contact form
- Saves to data/outreach_queue.json (does NOT auto-send)
- Tracks outreach status per lead

---

## Tech Stack

| Layer | Technology |
|---|---|
| Language | Python 3.10+ |
| Database | SQLite (stdlib sqlite3) |
| AI/LLM | Anthropic Claude API (urllib) |
| Scraping | urllib + BeautifulSoup4 |
| Scheduling | stdlib threading |
| Rate Limiting | Custom token bucket (utils/rate_limiter.py) |
| Logging | Python logging — rotating file handler |
| Config | python-dotenv + utils/config.py |
| Data format | JSON + SQLite |

---

## Folder Structure

```
Freelance Agent/
├── agents/
│   ├── lead_discovery_agent.py
│   ├── lead_scoring_agent.py
│   ├── personalization_agent.py
│   └── outreach_agent.py
├── connectors/
│   ├── github_scanner.py
│   ├── funding_monitor.py
│   ├── job_board_scraper.py
│   ├── producthunt_monitor.py
│   └── reddit_monitor.py
├── database/
│   ├── db_manager.py
│   └── models.py
├── utils/
│   ├── logger.py
│   ├── config.py
│   └── rate_limiter.py
├── automation/
│   ├── scheduler.py
│   └── workflow_manager.py
├── project_docs/
│   ├── system_plan.md
│   └── feature_tracker.csv
├── data/               ← created at runtime
│   ├── leads.db
│   └── outreach_queue.json
├── logs/               ← created at runtime
│   └── system.log
├── main.py
├── requirements.txt
└── .env.example
```

---

## Database Schema

### Table: companies
```sql
CREATE TABLE IF NOT EXISTS companies (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT    NOT NULL UNIQUE,
    website      TEXT,
    linkedin_url TEXT,
    github_org   TEXT,
    country      TEXT,
    industry     TEXT,
    team_size    INTEGER,
    company_type TEXT,
    description  TEXT,
    created_at   TEXT DEFAULT (datetime('now')),
    updated_at   TEXT DEFAULT (datetime('now'))
);
```

### Table: leads
```sql
CREATE TABLE IF NOT EXISTS leads (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id    INTEGER NOT NULL REFERENCES companies(id),
    score         INTEGER DEFAULT 0,
    status        TEXT    DEFAULT 'NEW',
    source        TEXT,
    discovered_at TEXT    DEFAULT (datetime('now')),
    scored_at     TEXT,
    notes         TEXT
);
```

### Table: signals
```sql
CREATE TABLE IF NOT EXISTS signals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id  INTEGER NOT NULL REFERENCES companies(id),
    signal_type TEXT,
    signal_data TEXT,
    weight      INTEGER DEFAULT 0,
    detected_at TEXT    DEFAULT (datetime('now'))
);
```

### Table: outreach_queue
```sql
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
```

---

## API Integrations

| API | Purpose | Auth |
|---|---|---|
| GitHub REST API | Scan repos for LLM keywords | Personal Access Token (env) |
| Anthropic Claude API | Personalization message generation | API Key (env) |
| Reddit public JSON | Monitor subreddits | None (PRAW optional) |
| Google News RSS | Funding announcements | None (free) |
| ProductHunt GraphQL | Product launches | Token optional |
| Crunchbase API | Funding data | API Key optional |

---

## Automation Flow

```
Daily @ 6:00 AM UTC
└─► Lead Discovery Agent runs all connectors
    └─► Stores raw leads + signals in DB

Every 60 minutes
└─► Lead Scoring Agent scores NEW leads
    └─► Marks HIGH_VALUE_LEAD (score >= 60)

Every 15 minutes
└─► Personalization Agent checks for unprocessed HIGH_VALUE_LEADs
    └─► Generates message via Claude API
        └─► Outreach Agent formats + saves to outreach_queue.json
```

---

## Rate Limiting

| Source | Limit |
|---|---|
| GitHub API | 30 req/min |
| Job boards | 20 req/min |
| Reddit API | 60 req/min |
| ProductHunt | 10 req/min |
| Claude API | 10 req/min |

All connectors use the token bucket RateLimiter with exponential backoff retry.

---

## Scalability Considerations

1. **Connector modularity** — each connector is independently runnable and testable
2. **DB-first design** — all state persisted to SQLite; agents are stateless between runs
3. **Queue-based outreach** — decouples message generation from delivery
4. **Config-driven** — all thresholds and weights in config.py, no magic numbers
5. **Extensible scoring** — add new signal types by adding a key to SCORING_WEIGHTS
6. **Zero external dependencies for core** — stdlib only for DB, HTTP, scheduling
7. **Upgrade path** — swap sqlite3 for PostgreSQL by changing db_manager.py connection only
