"""API-key auth, per-client rate limiting, and JSON error responses."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from goldapi import config
from goldapi.config import log


class APIError(Exception):
    def __init__(self, status_code: int, message: str, headers: Optional[dict] = None):
        self.status_code = status_code
        self.message = message
        self.headers = headers or {}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(APIError)
    async def _api_error(request: Request, exc: APIError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"status": "error", "message": exc.message},
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.exception("unhandled error on %s", request.url.path)
        return JSONResponse(status_code=500, content={"status": "error", "message": "Internal server error"})


class RateLimiter:
    """Sliding window per client, in memory (per process)."""

    def __init__(self):
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()
        self._calls = 0

    def check(self, client: str) -> None:
        now = time.monotonic()
        window = config.RATE_LIMIT_WINDOW_SECONDS
        with self._lock:
            self._calls += 1
            if self._calls % 1000 == 0:  # drop idle clients so memory doesn't grow forever
                for k in [k for k, q in self._hits.items() if not q or now - q[-1] >= window]:
                    del self._hits[k]
            q = self._hits[client]
            while q and now - q[0] >= window:
                q.popleft()
            if len(q) >= config.RATE_LIMIT_REQUESTS:
                retry = int(window - (now - q[0])) + 1
                raise APIError(429, "Rate limit exceeded", {"Retry-After": str(retry)})
            q.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def guard(request: Request) -> None:
    """FastAPI dependency: API-key check (when API_KEYS is set) + rate limit."""
    key = request.headers.get("x-api-key") or request.query_params.get("api_key")
    if config.API_KEYS:
        if not key or key not in config.API_KEYS:
            raise APIError(401, "Missing or invalid API key (send X-API-Key header)")
        client = f"key:{key}"
    else:
        client = f"ip:{request.client.host if request.client else 'unknown'}"
    limiter.check(client)
