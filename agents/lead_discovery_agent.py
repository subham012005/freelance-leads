"""
Lead Discovery Agent — orchestrates all connectors and persists discovered leads.
"""

from database.db_manager import init_db, upsert_company, create_lead, add_signal, get_company_by_name
from connectors.funding_monitor import scan_funding, FundingSignal
from connectors.github_scanner import scan_github, GitHubSignal, get_org_details
from connectors.job_board_scraper import scan_job_boards, JobSignal
from connectors.producthunt_monitor import scan_producthunt, ProductSignal
from connectors.reddit_monitor import scan_reddit, RedditSignal
from utils.config import SCORING_WEIGHTS
from utils.logger import get_logger

log = get_logger("lead_discovery_agent")


class LeadDiscoveryAgent:

    def __init__(self):
        init_db()

    def _process_funding(self, signals: list[FundingSignal]) -> int:
        count = 0
        for sig in signals:
            if not sig.company_name or len(sig.company_name) < 2:
                continue
            company = upsert_company(name=sig.company_name, country=sig.country, description=sig.description, website=sig.source_url)
            if not company.id:
                company = get_company_by_name(sig.company_name)
            create_lead(company.id, source="funding")
            add_signal(company_id=company.id, signal_type="FUNDING",
                signal_data={"amount": sig.amount, "round_type": sig.round_type, "description": sig.description, "url": sig.source_url},
                weight=SCORING_WEIGHTS["FUNDING"])
            count += 1
            log.info("Discovered funding lead: %s [%s | %s]", sig.company_name, sig.round_type, sig.amount)
        return count

    def _process_github(self, signals: list[GitHubSignal]) -> int:
        count = 0
        for sig in signals:
            if not sig.org_name:
                continue
            org_details = get_org_details(sig.org_name) or {}
            location = org_details.get("location") or ""
            country = "UK" if any(uk in location.upper() for uk in ["UK", "UNITED KINGDOM", "ENGLAND", "LONDON", "BRITAIN"]) else "US"
            company = upsert_company(name=sig.org_name, github_org=sig.org_name,
                website=org_details.get("blog") or None, country=country,
                description=org_details.get("description") or sig.description)
            if not company.id:
                company = get_company_by_name(sig.org_name)
            create_lead(company.id, source="github")
            add_signal(company_id=company.id, signal_type="LLM_REPO",
                signal_data={"repo": sig.repo_name, "repo_url": sig.repo_url, "stars": sig.stars,
                             "matched_keyword": sig.matched_keyword, "language": sig.language, "topics": sig.topics},
                weight=SCORING_WEIGHTS["LLM_REPO"])
            count += 1
            log.info("Discovered GitHub lead: %s/%s [*%d]", sig.org_name, sig.repo_name, sig.stars)
        return count

    def _process_jobs(self, signals: list[JobSignal]) -> int:
        count = 0
        for sig in signals:
            if not sig.company_name:
                continue
            company = upsert_company(name=sig.company_name, country=sig.country)
            if not company.id:
                company = get_company_by_name(sig.company_name)
            create_lead(company.id, source="job_board")
            add_signal(company_id=company.id, signal_type="AI_JOB",
                signal_data={"job_title": sig.job_title, "location": sig.location, "source": sig.source, "url": sig.job_url},
                weight=SCORING_WEIGHTS["AI_JOB"])
            count += 1
            log.info("Discovered job lead: %s — %s (%s)", sig.company_name, sig.job_title, sig.location)
        return count

    def _process_producthunt(self, signals: list[ProductSignal]) -> int:
        count = 0
        for sig in signals:
            if not sig.product_name:
                continue
            company = upsert_company(name=sig.product_name, website=sig.website, description=sig.tagline, country="US")
            if not company.id:
                company = get_company_by_name(sig.product_name)
            create_lead(company.id, source="producthunt")
            add_signal(company_id=company.id, signal_type="PRODUCT_LAUNCH",
                signal_data={"tagline": sig.tagline, "votes": sig.votes, "topics": sig.topics, "url": sig.url, "maker": sig.maker_name},
                weight=SCORING_WEIGHTS["PRODUCT_LAUNCH"])
            count += 1
            log.info("Discovered PH lead: %s — %d votes", sig.product_name, sig.votes)
        return count

    def _process_reddit(self, signals: list[RedditSignal]) -> int:
        count = 0
        for sig in signals:
            company_name = sig.company_name or f"Reddit:{sig.author}"
            if len(company_name) < 2:
                continue
            company = upsert_company(name=company_name, country="US")
            if not company.id:
                company = get_company_by_name(company_name)
            create_lead(company.id, source="reddit")
            add_signal(company_id=company.id, signal_type="REDDIT_MENTION",
                signal_data={"subreddit": sig.subreddit, "post_title": sig.post_title, "url": sig.post_url,
                             "upvotes": sig.upvotes, "matched_keyword": sig.matched_keyword},
                weight=SCORING_WEIGHTS["REDDIT_MENTION"])
            count += 1
            log.info("Discovered Reddit lead: %s — r/%s", company_name, sig.subreddit)
        return count

    def run(
        self,
        run_funding: bool = True,
        run_github: bool = True,
        run_jobs: bool = True,
        run_producthunt: bool = True,
        run_reddit: bool = True,
    ) -> dict[str, int]:
        log.info("=" * 60)
        log.info("Lead Discovery Agent starting")
        log.info("=" * 60)
        results: dict[str, int] = {}
        if run_funding:
            log.info("--- Running Funding Monitor ---")
            results["funding"] = self._process_funding(scan_funding())
        if run_github:
            log.info("--- Running GitHub Scanner ---")
            results["github"] = self._process_github(scan_github())
        if run_jobs:
            log.info("--- Running Job Board Scraper ---")
            results["job_board"] = self._process_jobs(scan_job_boards())
        if run_producthunt:
            log.info("--- Running ProductHunt Monitor ---")
            results["producthunt"] = self._process_producthunt(scan_producthunt())
        if run_reddit:
            log.info("--- Running Reddit Monitor ---")
            results["reddit"] = self._process_reddit(scan_reddit())
        total = sum(results.values())
        log.info("=" * 60)
        log.info("Lead Discovery complete — %d total leads: %s", total, results)
        log.info("=" * 60)
        return results
