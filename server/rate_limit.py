import math
import os
import threading
import time
from collections import deque
from typing import Callable

from fastapi import HTTPException, Request, status

DEFAULT_LLM_MAX_REQUESTS = 20
DEFAULT_LLM_WINDOW_SECONDS = 60
DEFAULT_AUTH_MAX_REQUESTS = 15
DEFAULT_AUTH_WINDOW_SECONDS = 60
MAX_TRACKED_KEYS = 10000


def _get_bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def _get_positive_int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(1, value)


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(
        self,
        *,
        max_requests_env: str,
        window_seconds_env: str,
        default_max_requests: int,
        default_window_seconds: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_requests_env = max_requests_env
        self._window_seconds_env = window_seconds_env
        self._default_max_requests = default_max_requests
        self._default_window_seconds = default_window_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check(self, key: str) -> tuple[bool, int]:
        if not _get_bool_env("RATE_LIMIT_ENABLED", True):
            return True, 0

        max_requests = _get_positive_int_env(
            self._max_requests_env,
            self._default_max_requests,
        )
        window_seconds = _get_positive_int_env(
            self._window_seconds_env,
            self._default_window_seconds,
        )
        now = self._clock()
        cutoff = now - window_seconds

        with self._lock:
            if len(self._buckets) >= MAX_TRACKED_KEYS and key not in self._buckets:
                self._prune_expired_locked(cutoff)

            timestamps = self._buckets.setdefault(key, deque())
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= max_requests:
                retry_after = max(1, math.ceil(timestamps[0] + window_seconds - now))
                return False, retry_after

            timestamps.append(now)
            return True, 0

    def _prune_expired_locked(self, cutoff: float) -> None:
        stale_keys = [
            bucket_key
            for bucket_key, timestamps in self._buckets.items()
            if not timestamps or timestamps[-1] <= cutoff
        ]
        for bucket_key in stale_keys:
            del self._buckets[bucket_key]

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


llm_rate_limiter = SlidingWindowRateLimiter(
    max_requests_env="LLM_RATE_LIMIT_MAX_REQUESTS",
    window_seconds_env="LLM_RATE_LIMIT_WINDOW_SECONDS",
    default_max_requests=DEFAULT_LLM_MAX_REQUESTS,
    default_window_seconds=DEFAULT_LLM_WINDOW_SECONDS,
)

auth_rate_limiter = SlidingWindowRateLimiter(
    max_requests_env="AUTH_RATE_LIMIT_MAX_REQUESTS",
    window_seconds_env="AUTH_RATE_LIMIT_WINDOW_SECONDS",
    default_max_requests=DEFAULT_AUTH_MAX_REQUESTS,
    default_window_seconds=DEFAULT_AUTH_WINDOW_SECONDS,
)


def reset_rate_limiters() -> None:
    llm_rate_limiter.reset()
    auth_rate_limiter.reset()


def enforce_auth_rate_limit(request: Request) -> None:
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        client_ip = forwarded_for.split(",")[0].strip()
    elif request.client is not None and request.client.host:
        client_ip = request.client.host
    else:
        client_ip = "unknown"

    allowed, retry_after = auth_rate_limiter.check(f"ip:{client_ip}")
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Too many authentication attempts. "
                f"Please wait {retry_after} seconds and try again."
            ),
            headers={"Retry-After": str(retry_after)},
        )
