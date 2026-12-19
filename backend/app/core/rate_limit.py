"""Lightweight thread-safe sliding-window rate limiter for auth & password endpoints."""

from collections import deque
import threading
import time
from typing import Deque, Dict

from fastapi import HTTPException, status


class SlidingWindowRateLimiter:
    """In-memory per-key sliding window limiter (pilot single-process defense).

    NOTE: For multi-worker production deployments, replace with Redis or
    reverse-proxy rate limiting (e.g., Nginx/Cloudflare).
    """

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._hits: Dict[str, Deque[float]] = {}

    def check(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many password attempts. Please wait a minute and try again.",
                    headers={"Retry-After": str(self.window_seconds)},
                )
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


password_change_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=60)
login_rate_limiter = SlidingWindowRateLimiter(max_requests=20, window_seconds=60)
