# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

GenAI Freelance Lead Generation Agent — an autonomous multi-agent pipeline that discovers US/UK companies needing generative AI services, scores them by weighted signals, generates personalized outreach messages, and queues them for human review before any sending occurs.

## Commands

### Setup
```bash
python -m venv venv
venv\Scripts\activate      # Windows
pip install beautifulsoup4 python-dotenv lxml

# Optional: Playwright (Tier 3 browser fallback — auto-installs on first use)
pip install playwright && playwright install chromium

# Optional: Reddit authenticated API
pip install praw
```

### Running
```bash
python main.py                        # Full pipeline once
python main.py --schedule             # 24/7 continuous scheduler
python main.py --schedule --run-now   # Schedule + run immediately
python main.py --stage discovery      # Single stage (discovery/scoring/personalization/outreach)
python main.py --check-apis           # Validate all API keys and show tier status
python main.py --stats                # Print DB summary
python main.py --queue                # Show outreach queue
python main.py --rescore              # Re-score all leads with current weights
python main.py --visible-browser      # Show browser window (debug Tier 3)

# Message sending (separate, manual step — requires .env sending credentials)
python send_outreach.py --dry-run
python send_outreach.py --channel email
python send_outreach.py --all --limit 10
```

### No formal test suite. Validate via:
```bash
python main.py --stats        # Check DB state
python main.py --check-apis   # Verify connector tiers
```

## Architecture

### 4-Stage Pipeline

```
Discovery → Scoring → Personalization → Outreach Export
```

Orchestrated by `automation/workflow_manager.py`, scheduled via `automation/scheduler.py` (pure threading, no APScheduler).

### 3-Tier Connector Fallback

Every connector (`connectors/`) implements the same pattern without requiring any API keys:

| Tier | Mechanism | Notes |
|------|-----------|-------|
| 1 | API key (optional) | Fastest, most data |
| 2 | Free urllib/RSS scraping | Always available |
| 3 | Playwright browser | Handles bot detection, JS-heavy sites |

`connectors/browser_scraper.py` auto-installs Playwright on first Tier 3 need.

### Agent Responsibilities

- **`agents/lead_discovery_agent.py`** — Runs all 5 connectors, upserts companies/leads/signals to DB
- **`agents/lead_scoring_agent.py`** — Computes `score = sum(signal weights) + company bonuses`; promotes leads to `QUALIFIED` or `HIGH_VALUE_LEAD` (threshold ≥30)
- **`agents/personalization_agent.py`** — For `HIGH_VALUE_LEAD`s: fetches website text, calls Claude API (falls back to hand-crafted templates), creates 3 outreach entries (email, LinkedIn, contact_form)
- **`agents/outreach_agent.py`** — Exports pending outreach to `data/outreach_queue.json`; does NOT auto-send

### Database (SQLite, no ORM)

`database/db_manager.py` uses stdlib `sqlite3` directly. Four tables defined in `database/models.py`:

- `companies` — unique organizations (name is UNIQUE key)
- `leads` — company + source + score + status
- `signals` — atomic scoring inputs with weights
- `outreach_queue` — generated messages pending human review

### Configuration (`utils/config.py`)

All scoring weights, thresholds, rate limits, Claude model, and prompt templates are centralized here. Key values:

- Signal weights: `FUNDING=40, AI_JOB=30, LLM_REPO=15, SAAS_COMPANY=20, SMALL_TEAM=10, PRODUCT_LAUNCH=10, REDDIT_MENTION=5`
- `HIGH_VALUE_THRESHOLD = 30`
- Claude model and personalization prompts are defined as formatted string templates

### Environment Variables (`.env`)

Three sections in `.env` (see `.env.example`):

1. **Discovery API keys** (all optional): `ANTHROPIC_API_KEY`, `GITHUB_TOKEN`, `REDDIT_CLIENT_ID/SECRET`, `CRUNCHBASE_API_KEY`, `PRODUCTHUNT_TOKEN`, `ADZUNA_APP_ID/KEY`
2. **Sending credentials**: `EMAIL_PROVIDER`, `EMAIL_ADDRESS`, `EMAIL_PASSWORD`, `LINKEDIN_EMAIL`, `LINKEDIN_PASSWORD`, `YOUR_NAME`, `YOUR_TITLE`
3. **Behavior**: `BROWSER_HEADLESS=true` (set `false` for debugging), `DISCOVERY_HOUR=6`

### Key Utilities

- **`utils/rate_limiter.py`** — Thread-safe token bucket; `with_retry()` for exponential backoff (2^n seconds, max 4 attempts)
- **`utils/api_checker.py`** — Validates all API keys upfront, caches result for session; called by `main.py` before pipeline starts
- **`utils/logger.py`** — Rotating file handler (`logs/system.log`, 10 MB / 5 backups) + console at INFO+

### Message Sending (`send_outreach.py`)

Intentionally separate from the pipeline. Requires `SMTP`/LinkedIn credentials in `.env`. Implementations:
- `sender/email_sender.py` — SMTP (Gmail App Password, Outlook, Yahoo, Zoho, custom)
- `sender/linkedin_sender.py` — Browser-based login + connection requests via Playwright
- `sender/contact_form_sender.py` — Auto-submits contact forms via Playwright

### Design Constraints

- **Human-in-the-loop**: Outreach is never sent automatically — always exported to `data/outreach_queue.json` first
- **Stateless agents**: All state in SQLite; agents are safe to re-run
- **No heavy dependencies**: Core requires only `beautifulsoup4`, `python-dotenv`, `lxml`; `playwright` and `praw` are optional
