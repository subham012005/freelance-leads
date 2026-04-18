#!/usr/bin/env python3
"""
GenAI Freelance Lead Generation Agent — Main Entry Point

Usage:
    python main.py                       # Run full pipeline once
    python main.py --schedule            # Start continuous scheduler
    python main.py --schedule --run-now  # Schedule + run immediately
    python main.py --stage discovery     # Run a single stage
    python main.py --stage scoring
    python main.py --stage personalization
    python main.py --stage outreach
    python main.py --rescore             # Re-score all leads with current threshold
    python main.py --stats               # Show DB stats
    python main.py --queue               # Print outreach queue summary
    python main.py --check-apis          # Validate all API keys and exit
    python main.py --visible-browser     # Show browser window (Tier 3 debug)
    python main.py --skip-discovery      # Skip discovery in full pipeline
    python main.py --skip-github         # Skip GitHub connector
    python main.py --skip-reddit         # Skip Reddit connector
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from database.db_manager import init_db
from utils.logger import get_logger

log = get_logger("main")


# ── API status printer ────────────────────────────────────────────────────────

def _print_api_status(api_status: dict) -> None:
    from connectors.browser_scraper import is_playwright_available
    print("\n" + "=" * 60)
    print("  TIER STATUS — API Keys & Browser")
    print("=" * 60)
    labels = {
        "github":      "GitHub",
        "anthropic":   "Anthropic (Claude)",
        "reddit":      "Reddit (PRAW)",
        "crunchbase":  "Crunchbase",
        "producthunt": "ProductHunt",
    }
    for service, info in api_status.items():
        icon = "+" if info["valid"] else "-"
        label = labels.get(service, service.title())
        tier_msg = "Tier 1 (API)" if info["valid"] else "Fallback active"
        print(f"  [{icon}] {label:<22} {tier_msg:<18}  {info['reason']}")
    pw_ok = is_playwright_available()
    pw_icon = "+" if pw_ok else "-"
    pw_tier = "Tier 3 (Browser)" if pw_ok else "NOT INSTALLED"
    pw_hint = "Ready" if pw_ok else "Run: pip install playwright && playwright install chromium"
    print(f"  [{pw_icon}] {'Playwright':<22} {pw_tier:<18}  {pw_hint}")
    print("=" * 60 + "\n")


# ── Argument parsing ──────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="GenAI Freelance Lead Generation Agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--schedule",        action="store_true", help="Start the continuous scheduler loop")
    parser.add_argument("--run-now",         action="store_true", help="With --schedule: run all jobs immediately first")
    parser.add_argument("--stage",           choices=["discovery", "scoring", "personalization", "outreach"],
                                             help="Run a single pipeline stage")
    parser.add_argument("--rescore",         action="store_true",
                                             help="Reset and re-score ALL leads with current threshold, then personalize")
    parser.add_argument("--stats",           action="store_true", help="Print database statistics and exit")
    parser.add_argument("--queue",           action="store_true", help="Print outreach queue summary and exit")
    parser.add_argument("--check-apis",      action="store_true", help="Validate all API keys and show fallback status")
    parser.add_argument("--visible-browser", action="store_true", help="Open a visible browser window for Tier 3 scraping")
    parser.add_argument("--skip-discovery",  action="store_true", help="Skip discovery in full pipeline run")
    parser.add_argument("--skip-github",     action="store_true", help="Skip GitHub scanner within discovery")
    parser.add_argument("--skip-reddit",     action="store_true", help="Skip Reddit monitor within discovery")
    return parser.parse_args()


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> int:
    args = parse_args()

    # Apply visible-browser before any imports touch config
    if args.visible_browser:
        os.environ["BROWSER_HEADLESS"] = "false"
        log.info("Browser will open visibly (--visible-browser mode)")

    # Check all API keys upfront (cached for whole run)
    from utils.api_checker import get_api_status
    api_status = get_api_status()

    # -- --check-apis ----------------------------------------------------------
    if args.check_apis:
        _print_api_status(api_status)
        return 0

    # Brief startup summary
    valid   = [k for k, v in api_status.items() if v["valid"]]
    missing = [k for k, v in api_status.items() if not v["valid"]]
    log.info("Keys valid   : %s", valid if valid else "none — all connectors using fallback")
    if missing:
        log.info("Keys missing : %s (fallback active)", missing)

    # Initialise DB
    init_db()
    log.info("Database initialised")

    # -- --stats ---------------------------------------------------------------
    if args.stats:
        _print_api_status(api_status)
        from automation.workflow_manager import WorkflowManager
        WorkflowManager().get_stats()
        return 0

    # -- --queue ---------------------------------------------------------------
    if args.queue:
        from agents.outreach_agent import OutreachAgent
        OutreachAgent().print_queue_summary()
        return 0

    # -- --rescore -------------------------------------------------------------
    if args.rescore:
        from automation.workflow_manager import WorkflowManager
        manager = WorkflowManager()
        log.info("Rescoring all leads then running personalization + outreach...")
        result = manager.rescore_all()
        log.info("Rescore result: %s", result)
        # Run personalization on newly promoted HIGH_VALUE_LEADs
        manager.run_stage("personalization")
        manager.run_stage("outreach")
        manager.get_stats()
        from agents.outreach_agent import OutreachAgent
        OutreachAgent().print_queue_summary()
        return 0

    # -- --schedule ------------------------------------------------------------
    if args.schedule:
        from automation.scheduler import start_scheduler
        start_scheduler(run_now=args.run_now)
        return 0

    # -- single stage ----------------------------------------------------------
    if args.stage:
        from automation.workflow_manager import WorkflowManager
        manager = WorkflowManager()
        if args.stage == "discovery":
            manager.run_stage("discovery",
                              run_github=not args.skip_github,
                              run_reddit=not args.skip_reddit)
        else:
            manager.run_stage(args.stage)
        manager.get_stats()
        return 0

    # -- full pipeline (default) -----------------------------------------------
    log.info("Running full pipeline (one-shot)")
    _print_api_status(api_status)

    from automation.workflow_manager import WorkflowManager
    manager = WorkflowManager()
    manager.run_full_pipeline(
        skip_discovery=args.skip_discovery,
        discovery_kwargs={
            "run_github": not args.skip_github,
            "run_reddit": not args.skip_reddit,
        },
    )
    manager.get_stats()

    from agents.outreach_agent import OutreachAgent
    OutreachAgent().print_queue_summary()
    return 0


if __name__ == "__main__":
    sys.exit(main())
