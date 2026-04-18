"""
Scheduler — stdlib threading-based job runner. No APScheduler dependency.

Schedule:
- Lead Discovery  -> daily at DISCOVERY_CRON_HOUR (default 6 AM UTC)
- Lead Scoring    -> every SCORING_INTERVAL_MINUTES (default 60 min)
- Personalization -> every PERSONALIZATION_CHECK_MINUTES (default 15 min)
"""

import threading
import time
from datetime import datetime, timezone, timedelta

from utils.config import DISCOVERY_CRON_HOUR, SCORING_INTERVAL_MINUTES, PERSONALIZATION_CHECK_MINUTES
from utils.logger import get_logger

log = get_logger("scheduler")


def _run_discovery():
    from agents.lead_discovery_agent import LeadDiscoveryAgent
    log.info("Scheduler: triggering Lead Discovery")
    try:
        LeadDiscoveryAgent().run()
    except Exception as exc:
        log.error("Discovery job failed: %s", exc)


def _run_scoring():
    from agents.lead_scoring_agent import LeadScoringAgent
    log.info("Scheduler: triggering Lead Scoring")
    try:
        LeadScoringAgent().run()
    except Exception as exc:
        log.error("Scoring job failed: %s", exc)


def _run_personalization_and_export():
    from agents.personalization_agent import PersonalizationAgent
    from agents.outreach_agent import OutreachAgent
    log.info("Scheduler: triggering Personalization + Export")
    try:
        PersonalizationAgent().run()
        OutreachAgent().run()
    except Exception as exc:
        log.error("Personalization/Export job failed: %s", exc)


def _repeat(interval_seconds: float, func, stop_event: threading.Event):
    """Call func() every interval_seconds until stop_event is set."""
    while not stop_event.wait(interval_seconds):
        func()


def _daily_at_hour(target_hour: int, func, stop_event: threading.Event):
    """Call func() every day at target_hour UTC."""
    while not stop_event.is_set():
        now = datetime.now(timezone.utc)
        next_run = now.replace(hour=target_hour, minute=0, second=0, microsecond=0)
        if next_run <= now:
            next_run += timedelta(days=1)
        wait_secs = (next_run - now).total_seconds()
        log.info("Discovery scheduled in %.0fs (%s UTC)", wait_secs, next_run.strftime("%Y-%m-%d %H:%M"))
        if stop_event.wait(wait_secs):
            break
        func()


def start_scheduler(run_now: bool = False) -> None:
    if run_now:
        log.info("Running all jobs immediately before scheduling loop...")
        _run_discovery()
        _run_scoring()
        _run_personalization_and_export()

    stop_event = threading.Event()
    threads = [
        threading.Thread(target=_daily_at_hour, args=(DISCOVERY_CRON_HOUR, _run_discovery, stop_event), name="discovery-daily", daemon=True),
        threading.Thread(target=_repeat, args=(SCORING_INTERVAL_MINUTES * 60, _run_scoring, stop_event), name="scoring-interval", daemon=True),
        threading.Thread(target=_repeat, args=(PERSONALIZATION_CHECK_MINUTES * 60, _run_personalization_and_export, stop_event), name="personalization-interval", daemon=True),
    ]
    for t in threads:
        t.start()
        log.info("Started thread: %s", t.name)

    log.info("Scheduler running — Discovery @ %d:00 UTC daily | Scoring every %d min | Personalization every %d min",
             DISCOVERY_CRON_HOUR, SCORING_INTERVAL_MINUTES, PERSONALIZATION_CHECK_MINUTES)
    log.info("Press Ctrl+C to stop.")
    try:
        while True:
            time.sleep(60)
    except (KeyboardInterrupt, SystemExit):
        log.info("Scheduler stopping...")
        stop_event.set()
        for t in threads:
            t.join(timeout=5)
        log.info("Scheduler stopped.")
