"""
Token bucket rate limiter with exponential backoff for all HTTP connectors.
Usage:
    limiter = RateLimiter(requests_per_minute=30)
    limiter.wait()   # blocks until a token is available
    limiter.reset()  # manual reset (testing)
"""

import time
import threading
from utils.logger import get_logger

log = get_logger("rate_limiter")


class RateLimiter:
    """Thread-safe token bucket rate limiter."""

    def __init__(self, requests_per_minute: int = 30, name: str = "default"):
        self._rpm = requests_per_minute
        self._name = name
        self._tokens = float(requests_per_minute)
        self._max_tokens = float(requests_per_minute)
        self._refill_rate = requests_per_minute / 60.0
        self._last_refill = time.monotonic()
        self._lock = threading.Lock()

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_refill
        self._tokens = min(self._max_tokens, self._tokens + elapsed * self._refill_rate)
        self._last_refill = now

    def wait(self) -> None:
        """Block until a token is available, then consume it."""
        while True:
            with self._lock:
                self._refill()
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return
                deficit = 1.0 - self._tokens
                sleep_time = deficit / self._refill_rate
            log.debug("[%s] Rate limit hit — sleeping %.2fs", self._name, sleep_time)
            time.sleep(sleep_time)

    def reset(self) -> None:
        with self._lock:
            self._tokens = self._max_tokens
            self._last_refill = time.monotonic()


def with_retry(func, *args, max_attempts: int = 4, base_delay: float = 2.0, **kwargs):
    """
    Call func(*args, **kwargs) with exponential backoff on exception.
    Raises the last exception if all attempts fail.
    """
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return func(*args, **kwargs)
        except Exception as exc:
            last_exc = exc
            if attempt == max_attempts:
                break
            delay = base_delay * (2 ** (attempt - 1))
            log.warning("Attempt %d/%d failed: %s — retrying in %.1fs", attempt, max_attempts, exc, delay)
            time.sleep(delay)
    raise last_exc
