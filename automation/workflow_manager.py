"""
Workflow Manager — orchestrates the full pipeline end-to-end in a single run.
"""

import time
from typing import Literal
from utils.logger import get_logger

log = get_logger("workflow_manager")
Stage = Literal["discovery", "scoring", "personalization", "outreach"]


class WorkflowManager:

    def __init__(self):
        self._results: dict[str, dict] = {}

    def run_stage(self, stage: Stage, **kwargs) -> dict:
        log.info("Running stage: %s", stage)
        start = time.monotonic()
        result: dict = {}
        try:
            if stage == "discovery":
                from agents.lead_discovery_agent import LeadDiscoveryAgent
                result = LeadDiscoveryAgent().run(**kwargs)
            elif stage == "scoring":
                from agents.lead_scoring_agent import LeadScoringAgent
                result = LeadScoringAgent().run()
            elif stage == "personalization":
                from agents.personalization_agent import PersonalizationAgent
                result = PersonalizationAgent().run()
            elif stage == "outreach":
                from agents.outreach_agent import OutreachAgent
                result = OutreachAgent().run()
            else:
                raise ValueError(f"Unknown stage: {stage!r}")
        except Exception as exc:
            log.error("Stage %r failed: %s", stage, exc)
            result = {"error": str(exc)}
        log.info("Stage %r completed in %.1fs — result: %s", stage, time.monotonic() - start, result)
        self._results[stage] = result
        return result

    def rescore_all(self) -> dict:
        """Re-score all existing leads with the current threshold from config."""
        log.info("Rescoring all existing leads...")
        from agents.lead_scoring_agent import LeadScoringAgent
        result = LeadScoringAgent().rescore()
        self._results["rescore"] = result
        return result

    def run_full_pipeline(
        self,
        skip_discovery: bool = False,
        skip_scoring: bool = False,
        skip_personalization: bool = False,
        skip_outreach: bool = False,
        discovery_kwargs: dict | None = None,
    ) -> dict[str, dict]:
        log.info("=" * 50)
        log.info("GenAI Lead Agent — Full Pipeline Run")
        log.info("=" * 50)
        start = time.monotonic()
        if not skip_discovery:
            self.run_stage("discovery", **(discovery_kwargs or {}))
        if not skip_scoring:
            self.run_stage("scoring")
        if not skip_personalization:
            self.run_stage("personalization")
        if not skip_outreach:
            self.run_stage("outreach")
        log.info("=" * 50)
        log.info("Pipeline complete in %.1fs", time.monotonic() - start)
        for stage, result in self._results.items():
            log.info("  %-20s -> %s", stage, result)
        log.info("=" * 50)
        return self._results

    def get_stats(self) -> None:
        from database.db_manager import count_all
        from utils.config import HIGH_VALUE_THRESHOLD
        s = count_all()
        print("\n" + "=" * 55)
        print("  GENAI LEAD AGENT — DB STATS")
        print("=" * 55)
        print(f"  Companies in DB      : {s['companies']}")
        print(f"  Total leads          : {s['leads']}")
        print(f"    └─ NEW (unscored)  : {s['leads_new']}")
        print(f"    └─ QUALIFIED       : {s['leads_qualified']}")
        print(f"    └─ HIGH_VALUE_LEAD : {s['high_value_leads']}  (threshold: score >= {HIGH_VALUE_THRESHOLD})")
        print(f"  Outreach messages    : {s['outreach_total']}")
        print(f"    └─ PENDING         : {s['outreach_pending']}")
        print(f"    └─ SENT            : {s['outreach_sent']}")
        print("=" * 55 + "\n")
