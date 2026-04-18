"""
Lead Qualification Agent — scores leads using weighted signal model.

Score >= HIGH_VALUE_THRESHOLD -> HIGH_VALUE_LEAD
Score <  HIGH_VALUE_THRESHOLD -> QUALIFIED

Supports rescore() to re-evaluate all existing leads when threshold changes.
"""

from typing import Optional

from database.db_manager import (
    get_unscored_leads, get_all_scored_leads,
    update_lead_score, reset_all_scores,
    get_signals_for_company, get_company_by_id,
)
from database.models import Lead, Company, Signal
from utils.config import SCORING_WEIGHTS, HIGH_VALUE_THRESHOLD
from utils.logger import get_logger

log = get_logger("lead_scoring_agent")


class LeadScoringAgent:

    def _compute_score(self, lead: Lead, company: Optional[Company], signals: list[Signal]) -> int:
        score = 0
        seen_types: set[str] = set()
        for signal in signals:
            if signal.signal_type in seen_types:
                continue
            seen_types.add(signal.signal_type)
            weight = SCORING_WEIGHTS.get(signal.signal_type, signal.weight or 0)
            score += weight
            log.debug("Lead %d | Signal %s -> +%d (total: %d)", lead.id, signal.signal_type, weight, score)
        if company and company.company_type and company.company_type.upper() in ("SAAS", "SAAS COMPANY"):
            bonus = SCORING_WEIGHTS.get("SAAS_COMPANY", 20)
            score += bonus
        if company and company.team_size and company.team_size < 50:
            bonus = SCORING_WEIGHTS.get("SMALL_TEAM", 10)
            score += bonus
        return score

    def score_lead(self, lead: Lead) -> tuple[int, str]:
        company = get_company_by_id(lead.company_id)
        signals = get_signals_for_company(lead.company_id)
        score = self._compute_score(lead, company, signals)
        status = "HIGH_VALUE_LEAD" if score >= HIGH_VALUE_THRESHOLD else "QUALIFIED"
        return score, status

    def _score_batch(self, leads: list[Lead]) -> dict[str, int]:
        """Score a list of leads and return counts."""
        counts = {"total": len(leads), "high_value": 0, "qualified": 0, "scored": 0}
        for lead in leads:
            try:
                score, status = self.score_lead(lead)
                update_lead_score(lead.id, score, threshold=HIGH_VALUE_THRESHOLD)
                counts["scored"] += 1
                if status == "HIGH_VALUE_LEAD":
                    counts["high_value"] += 1
                    log.info("+ HIGH_VALUE_LEAD: lead_id=%d score=%d", lead.id, score)
                else:
                    counts["qualified"] += 1
                    log.debug("  QUALIFIED:      lead_id=%d score=%d", lead.id, score)
            except Exception as exc:
                log.error("Failed to score lead %d: %s", lead.id, exc)
        return counts

    def run(self) -> dict[str, int]:
        """Score all NEW (unscored) leads."""
        log.info("=" * 60)
        log.info("Lead Scoring Agent — scoring NEW leads (threshold=%d)", HIGH_VALUE_THRESHOLD)
        log.info("=" * 60)
        leads = get_unscored_leads()
        log.info("Found %d unscored leads", len(leads))
        counts = self._score_batch(leads)
        log.info("=" * 60)
        log.info("Scoring complete — %d scored | %d HIGH_VALUE | %d qualified",
                 counts["scored"], counts["high_value"], counts["qualified"])
        log.info("=" * 60)
        return counts

    def rescore(self) -> dict[str, int]:
        """
        Reset and re-score ALL existing leads with the current threshold.
        Use after changing HIGH_VALUE_THRESHOLD in config.py.
        """
        log.info("=" * 60)
        log.info("Lead Scoring Agent — RESCORE ALL (threshold=%d)", HIGH_VALUE_THRESHOLD)
        log.info("=" * 60)

        # Reset qualified/unoutreached leads back to NEW
        reset_count = reset_all_scores()
        log.info("Reset %d leads to NEW for re-scoring", reset_count)

        # Now score them all
        leads = get_unscored_leads()
        log.info("Scoring %d leads with threshold=%d", len(leads), HIGH_VALUE_THRESHOLD)
        counts = self._score_batch(leads)

        log.info("=" * 60)
        log.info("Rescore complete — %d scored | %d HIGH_VALUE | %d qualified",
                 counts["scored"], counts["high_value"], counts["qualified"])
        log.info("=" * 60)
        return counts
