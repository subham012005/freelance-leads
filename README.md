# 🚀 GenAI Freelance Lead Generation Agent

An **autonomous multi-agent system** that discovers companies needing **Generative AI services**, scores them, generates **personalized outreach**, and prepares messages for **human review**.

> ⚡ Designed to work **even without API keys** using a powerful fallback scraping system.

---

## 🌟 Features

* 🔍 Multi-source lead discovery (GitHub, Jobs, Funding, Reddit, ProductHunt)
* 📊 Intelligent lead scoring system
* ✉️ AI-powered personalized outreach generation
* 🔁 Fully automated pipeline (optional 24/7 scheduler)
* 🧠 Works **without APIs** using smart fallback system
* 🧾 Human-reviewed outreach queue (no auto-spam)

---

## ⚙️ How It Works

```mermaid
flowchart LR
A[Discovery] --> B[Scoring]
B --> C[Personalization]
C --> D[Outreach Queue]
```

### Pipeline Stages

1. **Discovery**

   * Scans multiple platforms for companies showing AI interest

2. **Scoring**

   * Assigns scores based on signals like funding, hiring, product launches

3. **Personalization**

   * Generates tailored outreach messages using AI or templates

4. **Outreach**

   * Stores messages in queue for manual sending

---

## ⚡ Quick Start

```bash
# Navigate to project
cd "Freelance Agent"

# Activate virtual environment
venv\Scripts\activate

# Install dependencies
pip install beautifulsoup4 python-dotenv lxml

# Optional (for browser scraping)
pip install playwright
playwright install chromium

# Run system
python main.py --stats
python main.py
```

---

## 🧠 3-Tier Fallback System

The system ensures **maximum reliability** even without APIs:

```
Tier 1 — API (fast, structured)
↓
Tier 2 — Basic scraping (urllib)
↓
Tier 3 — Browser automation (Playwright)
```

| Connector   | Tier 1     | Tier 2     | Tier 3  |
| ----------- | ---------- | ---------- | ------- |
| GitHub      | API Token  | Public API | Browser |
| Jobs        | Adzuna API | RSS/HTML   | Browser |
| Funding     | Crunchbase | News RSS   | Browser |
| Reddit      | PRAW       | JSON API   | Browser |
| ProductHunt | GraphQL    | HTML       | Browser |

---

## 🖥️ CLI Usage

```bash
python main.py                 # Run full pipeline
python main.py --schedule      # Continuous mode
python main.py --stats         # DB stats
python main.py --queue         # View outreach queue

# Stage-specific runs
python main.py --stage discovery
python main.py --stage scoring
python main.py --stage personalization
python main.py --stage outreach
```

---

## 📊 Lead Scoring Model

| Signal             | Points |
| ------------------ | ------ |
| Funding round      | +40    |
| AI/ML job post     | +30    |
| SaaS company       | +20    |
| Small team         | +10    |
| GitHub LLM repo    | +15    |
| ProductHunt launch | +10    |
| Reddit mention     | +5     |

> ✅ Score ≥ 60 → **High Value Lead**

---

## 🔐 Environment Configuration

Create a `.env` file:

```env
ANTHROPIC_API_KEY=
GITHUB_TOKEN=
REDDIT_CLIENT_ID=
REDDIT_CLIENT_SECRET=
CRUNCHBASE_API_KEY=
PRODUCTHUNT_TOKEN=
ADZUNA_APP_ID=
ADZUNA_APP_KEY=

BROWSER_HEADLESS=true
DISCOVERY_HOUR=6
```

> 💡 All keys are optional — system still works without them.

---

## 🧪 Debugging (Browser Mode)

To see browser automation live:

```env
BROWSER_HEADLESS=false
```

---

## 📁 Project Structure

```
Freelance Agent/
├── main.py
├── agents/
├── connectors/
├── utils/
├── database/
├── automation/
├── data/
├── logs/
```

* **agents/** → Core pipeline logic
* **connectors/** → Data sources + fallback system
* **utils/** → Config, logging, rate limiting
* **database/** → SQLite models and manager
* **automation/** → Scheduler and workflows

---

## 📦 Output Files

| File                       | Purpose                |
| -------------------------- | ---------------------- |
| `data/leads.db`            | Lead database          |
| `data/outreach_queue.json` | Messages ready to send |
| `logs/system.log`          | System logs            |

---

## 🧠 Why This Project?

Most lead generation tools:

* ❌ Depend heavily on APIs
* ❌ Break when APIs fail
* ❌ Require paid subscriptions

This system:

* ✅ Works without APIs
* ✅ Uses real browser scraping when needed
* ✅ Fully automates lead discovery → outreach pipeline

---

## ⚠️ Important Notes

* This tool **does NOT send messages automatically**
* All outreach is **reviewed manually**
* Respect platform terms when scraping

---

## 🛠️ Future Improvements

* CRM integration
* Auto-email sending (opt-in)
* Lead deduplication enhancements
* Better AI personalization models
* Dashboard UI

---

## 🤝 Contributing

Pull requests and improvements are welcome!

---

## 📜 License

MIT License

---

## 💡 Author

Built for **GenAI Freelance Automation & Lead Intelligence**

---

> 🚀 Turn raw internet signals into high-value freelance opportunities automatically.
