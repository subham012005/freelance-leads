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
    │  personalization_agent.py │    Claude API, LinkedIn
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
- Scrapes job boards (LinkedIn, Indeed, Greenhouse) for AI engineer postings
- Monitors ProductHunt for new AI-adjacent launches
- Monitors Reddit (r/startups, r/entrepreneur) for AI discussion signals
- Monitors Crunchbase/news RSS for funding announcements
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
- Fetches company website, GitHub, and any founder posts
- Uses Claude API to generate a personalized outreach message
- Message explains: what they're building, how GenAI can accelerate it, specific value prop
- Stores message in DB linked to lead

### 4. Outreach Agent
- Formats final messages for email, LinkedIn, contact form
- Saves to /data/outreach_queue.json (does NOT auto-send)
- Tracks outreach status per lead

---

## Tech Stack

| Layer | Technology |
|---|---|
| Language | Python 3.11+ |
| Database | SQLite (via SQLAlchemy) |
| AI/LLM | Anthropic Claude API |
| Scraping | httpx + BeautifulSoup4 |
| Scheduling | APScheduler |
| Rate Limiting | Custom token bucket |
| Logging | Python logging (rotating file handler) |
| Config | python-dotenv + config.py |
| Data format | JSON + CSV |

---

## Folder Structure

```
/ai_freelance_agent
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
├── data/
│   ├── leads.db
│   └── outreach_queue.json
├── logs/
│   └── system.log
├── requirements.txt
└── main.py
```

---

## Database Schema

### Table: companies
```sql
CREATE TABLE companies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    website TEXT,
    linkedin_url TEXT,
    github_org TEXT,
    country TEXT CHECK(country IN ('US', 'UK')),
    industry TEXT,
    team_size INTEGER,
    company_type TEXT,  -- SaaS, Agency, Startup, Enterprise
    description TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

### Table: leads
```sql
CREATE TABLE leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER REFERENCES companies(id),
    score INTEGER DEFAULT 0,
    status TEXT DEFAULT 'NEW',  -- NEW, QUALIFIED, HIGH_VALUE_LEAD, CONTACTED, REJECTED
    source TEXT,  -- github, job_board, producthunt, reddit, funding
    discovered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    scored_at TIMESTAMP,
    notes TEXT
);
```

### Table: signals
```sql
CREATE TABLE signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER REFERENCES companies(id),
    signal_type TEXT,  -- FUNDING, AI_JOB, LLM_REPO, PRODUCT_LAUNCH, REDDIT_MENTION
    signal_data TEXT,  -- JSON blob with raw signal details
    weight INTEGER,
    detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

### Table: outreach_queue
```sql
CREATE TABLE outreach_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER REFERENCES leads(id),
    channel TEXT,  -- email, linkedin, contact_form
    subject TEXT,
    message_body TEXT,
    status TEXT DEFAULT 'PENDING',  -- PENDING, SENT, SKIPPED
    generated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    sent_at TIMESTAMP
);
```

---

## API Integrations

| API | Purpose | Auth |
|---|---|---|
| GitHub REST API | Scan repos for LLM keywords | Personal Access Token |
| Anthropic Claude API | Personalization message generation | API Key |
| Reddit API (PRAW) | Monitor subreddits | OAuth2 |
| Crunchbase API | Funding announcements | API Key |
| Hunter.io (optional) | Email finding | API Key |

Free/scraping sources:
- LinkedIn job listings (scrape public pages)
- ProductHunt (public feed RSS)
- Indeed (public job listings)
- Google News RSS for funding announcements

---

## Automation Flow

```
Daily @ 6:00 AM UTC
└─► Lead Discovery Agent runs all connectors
    └─► Stores raw leads in DB

Hourly
└─► Lead Scoring Agent scores NEW leads
    └─► HIGH_VALUE_LEAD leads trigger Personalization

On new HIGH_VALUE_LEAD event
└─► Personalization Agent researches company
    └─► Generates message via Claude API
        └─► Outreach Agent formats + saves to queue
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

All connectors use token bucket rate limiter with exponential backoff on 429/503 responses.

---

## Scalability Considerations

1. **Connector modularity**: Each connector is independently runnable and testable
2. **DB-first design**: All state persisted to SQLite; agents are stateless
3. **Queue-based outreach**: Decouples generation from delivery
4. **Config-driven**: All thresholds/weights in config.py, no hardcoding
5. **Extensible scoring**: Scoring weights in a dict; add new signals without refactoring
6. **Upgrade path**: SQLite → PostgreSQL by swapping SQLAlchemy engine URL
7. **Claude prompt versioning**: Prompts stored as versioned strings in config
