"""
API Key Validator — checks whether configured API keys are present and actually work
before committing to an API tier. Results are cached for the session.

Usage:
    from utils.api_checker import is_valid, get_api_status

    if is_valid("github"):
        # use GitHub API tier — key is present and working

    status = get_api_status()
    # Returns: {"github": {"valid": True, "reason": "Token accepted"}, ...}
"""

import json
import urllib.request
import urllib.error
from utils.logger import get_logger

log = get_logger("api_checker")

# Simple dict cache so we don't re-check keys on every connector call
_cache: dict[str, bool] = {}
_status_cache: dict[str, dict] = {}


def is_valid(service: str) -> bool:
    """
    Return True if the API key for `service` is present AND works.
    Result is cached after the first check per process run.

    Supported: 'github', 'reddit', 'crunchbase', 'anthropic', 'producthunt'
    """
    if service in _cache:
        return _cache[service]

    checker = _CHECKERS.get(service)
    if checker is None:
        _cache[service] = False
        return False

    try:
        valid, reason = checker()
    except Exception as exc:
        valid, reason = False, str(exc)

    _cache[service] = valid
    _status_cache[service] = {"valid": valid, "reason": reason}
    log.info("[api_checker] %-14s %s — %s", service, "OK" if valid else "MISSING/INVALID", reason)
    return valid


def get_api_status() -> dict:
    """
    Check all known API keys and return a status dict.
    Caches results — subsequent calls are instant.

    Returns:
        {
            "github":      {"valid": True,  "reason": "Token accepted"},
            "anthropic":   {"valid": False, "reason": "ANTHROPIC_API_KEY not set"},
            ...
        }
    """
    for service in _CHECKERS:
        if service not in _status_cache:
            is_valid(service)   # populates _status_cache as a side effect
    return dict(_status_cache)


# ── Individual checkers ───────────────────────────────────────────────────────
# Each returns (bool, reason_string)

def _check_github() -> tuple[bool, str]:
    from utils.config import GITHUB_TOKEN
    if not GITHUB_TOKEN:
        return False, "GITHUB_TOKEN not set"
    req = urllib.request.Request(
        "https://api.github.com/user",
        headers={
            "Authorization": f"Bearer {GITHUB_TOKEN}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "GenAI-LeadAgent/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return (True, "Token accepted") if resp.status == 200 else (False, f"HTTP {resp.status}")
    except urllib.error.HTTPError as e:
        return False, "Token invalid (401)" if e.code == 401 else f"HTTP {e.code}"
    except Exception as exc:
        return False, f"Network error: {exc}"


def _check_reddit() -> tuple[bool, str]:
    from utils.config import REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET
    if not REDDIT_CLIENT_ID or not REDDIT_CLIENT_SECRET:
        return False, "REDDIT_CLIENT_ID / SECRET not set"
    try:
        import praw
        reddit = praw.Reddit(
            client_id=REDDIT_CLIENT_ID,
            client_secret=REDDIT_CLIENT_SECRET,
            user_agent="GenAI-LeadAgent/1.0 api_check",
        )
        list(reddit.subreddit("test").hot(limit=1))
        return True, "PRAW authenticated OK"
    except ImportError:
        return False, "praw not installed  →  pip install praw"
    except Exception as exc:
        return False, f"PRAW error: {exc}"


def _check_crunchbase() -> tuple[bool, str]:
    from utils.config import CRUNCHBASE_API_KEY
    if not CRUNCHBASE_API_KEY:
        return False, "CRUNCHBASE_API_KEY not set"
    url = (
        "https://api.crunchbase.com/api/v4/entities/organizations/anthropic"
        f"?user_key={CRUNCHBASE_API_KEY}&field_ids=identifier"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "GenAI-LeadAgent/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return (True, "Key accepted") if resp.status == 200 else (False, f"HTTP {resp.status}")
    except urllib.error.HTTPError as e:
        return False, "Key invalid (401)" if e.code == 401 else f"HTTP {e.code}"
    except Exception as exc:
        return False, f"Network error: {exc}"


def _check_anthropic() -> tuple[bool, str]:
    from utils.config import ANTHROPIC_API_KEY
    if not ANTHROPIC_API_KEY:
        return False, "ANTHROPIC_API_KEY not set"
    payload = json.dumps({
        "model": "claude-haiku-4-5-20251001",
        "max_tokens": 5,
        "messages": [{"role": "user", "content": "hi"}],
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=payload,
        headers={
            "x-api-key": ANTHROPIC_API_KEY,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
            "User-Agent": "GenAI-LeadAgent/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return (True, "Key accepted") if resp.status == 200 else (False, f"HTTP {resp.status}")
    except urllib.error.HTTPError as e:
        return False, "Key invalid (401)" if e.code == 401 else f"HTTP {e.code}"
    except Exception as exc:
        return False, f"Network error: {exc}"


def _check_producthunt() -> tuple[bool, str]:
    import os
    token = os.getenv("PRODUCTHUNT_TOKEN", "")
    if not token:
        return False, "PRODUCTHUNT_TOKEN not set"
    payload = json.dumps({"query": "{posts(first:1){edges{node{id}}}}"}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.producthunt.com/v2/api/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "GenAI-LeadAgent/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if "errors" in data:
                return False, f"GraphQL error: {data['errors'][0].get('message', 'unknown')}"
            return True, "Token accepted"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as exc:
        return False, f"Network error: {exc}"


_CHECKERS: dict = {
    "github":      _check_github,
    "anthropic":   _check_anthropic,
    "reddit":      _check_reddit,
    "crunchbase":  _check_crunchbase,
    "producthunt": _check_producthunt,
}
