"""In-process sliding-window rate limits. The web container runs one process, so one table.

Login is per client IP (Caddy sets X-Forwarded-For; uvicorn trusts it, and only Caddy can reach
web). Campus Wi-Fi puts many people behind one NAT address, so the IP limit is generous: it stops
floods, not people. Tool use is per user.
"""

import math
import time
from collections import deque
from typing import Annotated

from fastapi import Depends, Request

from app.auth.deps import current_user
from app.models import User


class RateLimited(Exception):
    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after
        minutes = max(1, math.ceil(retry_after / 60))
        self.message = f"Too many requests. Try again in {minutes} minute{'s' * (minutes > 1)}."


class Limiter:
    def __init__(self, limit: int, window_s: int) -> None:
        self.limit, self.window_s = limit, window_s
        self._hits: dict[str, deque[float]] = {}
        self._calls = 0

    def hit(self, key: str) -> None:
        now = time.monotonic()
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self.window_s:
            hits.popleft()
        if len(hits) >= self.limit:
            raise RateLimited(math.ceil(hits[0] + self.window_s - now))
        hits.append(now)
        self._calls += 1
        if self._calls % 1000 == 0:  # forget idle keys so the table can't grow without bound
            self._hits = {k: v for k, v in self._hits.items() if v and v[-1] > now - self.window_s}

    def reset(self) -> None:
        self._hits.clear()


LOGIN = Limiter(200, 600)  # per IP: OAuth start + callback
JOBS = Limiter(120, 3600)  # per user: new jobs
ESTIMATES = Limiter(60, 3600)  # per user: compress size estimates (each runs Ghostscript)
ALL = (LOGIN, JOBS, ESTIMATES)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


async def login_limit(request: Request) -> None:
    LOGIN.hit(_client_ip(request))


async def job_limit(user: Annotated[User, Depends(current_user)]) -> None:
    JOBS.hit(str(user.id))


async def estimate_limit(user: Annotated[User, Depends(current_user)]) -> None:
    ESTIMATES.hit(str(user.id))
