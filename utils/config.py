"""
Centralized configuration loaded from environment variables / .env file.
All scoring weights, thresholds, and prompts live here.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

_env_path = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(_env_path)

# ── API Keys ──────────────────────────────────────────────────────────────────

ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
GITHUB_TOKEN: str = os.getenv("GITHUB_TOKEN", "")
REDDIT_CLIENT_ID: str = os.getenv("REDDIT_CLIENT_ID", "")
REDDIT_CLIENT_SECRET: str = os.getenv("REDDIT_CLIENT_SECRET", "")
REDDIT_USER_AGENT: str = os.getenv("REDDIT_USER_AGENT", "genai-lead-agent/1.0")
CRUNCHBASE_API_KEY: str = os.getenv("CRUNCHBASE_API_KEY", "")
HUNTER_API_KEY: str = os.getenv("HUNTER_API_KEY", "")
ADZUNA_APP_ID: str = os.getenv("ADZUNA_APP_ID", "")
ADZUNA_APP_KEY: str = os.getenv("ADZUNA_APP_KEY", "")

# ── Browser Settings ──────────────────────────────────────────────────────────

# Set BROWSER_HEADLESS=false in .env to watch the browser operate (debugging)
BROWSER_HEADLESS: bool = os.getenv("BROWSER_HEADLESS", "true").lower() != "false"

# ── Lead Scoring Weights ──────────────────────────────────────────────────────

SCORING_WEIGHTS: dict[str, int] = {
    "FUNDING": 40,       # Recent funding round  → HIGH alone
    "AI_JOB": 30,        # AI/ML job posting     → HIGH alone
    "LLM_REPO": 15,      # GitHub LLM repo
    "SAAS_COMPANY": 20,  # Company type is SaaS
    "SMALL_TEAM": 10,    # Team size < 50
    "PRODUCT_LAUNCH": 10,# ProductHunt launch
    "REDDIT_MENTION": 5, # Reddit signal
}

# Lowered from 60 → 30 so single strong signals (funding, AI job) qualify
# A lead with FUNDING(40) alone = HIGH_VALUE  ✓
# A lead with AI_JOB(30) alone = HIGH_VALUE   ✓
# A lead with only REDDIT(5) = QUALIFIED only ✓
HIGH_VALUE_THRESHOLD: int = 30

# ── LLM Keywords ─────────────────────────────────────────────────────────────

LLM_KEYWORDS: list[str] = [
    "LLM", "RAG", "OpenAI API", "prompt engineering", "AI chatbot",
    "automation using GPT", "langchain", "vector database", "embeddings",
    "fine-tuning", "Claude API", "GPT-4", "generative AI",
]

# ── Target Markets ────────────────────────────────────────────────────────────

TARGET_COUNTRIES: list[str] = ["US", "UK"]

TARGET_SUBREDDITS: list[str] = [
    "startups", "entrepreneur", "SaaS", "artificial", "MachineLearning",
]

TARGET_JOB_TITLES: list[str] = [
    "AI Engineer", "ML Engineer", "Machine Learning Engineer",
    "LLM Engineer", "Prompt Engineer", "AI Product Manager", "NLP Engineer",
]

# ── Rate Limits (requests per minute) ────────────────────────────────────────

RATE_LIMITS: dict[str, int] = {
    "github": 30,
    "job_board": 20,
    "reddit": 60,
    "producthunt": 10,
    "claude": 10,
    "default": 15,
}

# ── Scheduler Settings ────────────────────────────────────────────────────────

DISCOVERY_CRON_HOUR: int = int(os.getenv("DISCOVERY_HOUR", "6"))
SCORING_INTERVAL_MINUTES: int = 60
PERSONALIZATION_CHECK_MINUTES: int = 15

# ── Claude Model ──────────────────────────────────────────────────────────────

CLAUDE_MODEL: str = "claude-sonnet-4-20250514"
CLAUDE_MAX_TOKENS: int = 1000

# ── Prompts ───────────────────────────────────────────────────────────────────

PERSONALIZATION_PROMPT: str = """You are a senior generative AI consultant writing a personalized cold outreach message.

Company: {company_name}
Website: {website}
Description: {description}
Industry: {industry}
Country: {country}
Recent signals: {signals}

Write a SHORT, personalized outreach message (150-200 words) that:
1. Opens with a specific, genuine observation about their product or company
2. Identifies one concrete way generative AI could accelerate their work
3. Proposes a brief 20-minute call to explore the idea
4. Sounds like it's from a human consultant, not a bot

Do NOT use generic phrases like "I noticed you're doing amazing things."
Be specific, be brief, be human.

Return ONLY the message body, no subject line, no sign-off name."""

OUTREACH_SUBJECT_PROMPT: str = """Write a concise, specific email subject line (max 8 words) for an outreach email to {company_name} about how generative AI can help their {industry} product. Avoid clickbait. Return ONLY the subject line."""
