"""Per-client request limits for the hosted site (in memory, one process).

The hosted app runs as a single uvicorn process behind Caddy, so a counter in
memory is enough: no shared store to run. A limit is a number of requests in a
sliding window; a key that goes over waits until its oldest counted request
leaves the window. Restarting the app forgets every count, which is fine for
what this is for: keeping one client (a script, a stuck tab, a curious
visitor) from swamping the site or the database, not billing.

Buckets (see :data:`DEFAULT_RULES`):

- ``signin``: ``POST /login/session``, per client IP. Each one costs a Google
  token check and may seed a workspace.
- ``write``: every other POST, per signed-in user (per IP before sign-in).
- ``read``: every other request, per client IP. ``/static`` is not counted.

``AOSE_RATE_LIMIT=0`` turns limits off (tests do, apart from their own).
"""
from __future__ import annotations

import math
import os
import threading
import time
from collections import deque

# bucket -> [(requests, window seconds), ...]; every window must hold.
DEFAULT_RULES: dict[str, list[tuple[int, float]]] = {
    "signin": [(10, 60.0), (40, 3600.0)],
    "write": [(120, 60.0), (3000, 3600.0)],
    "read": [(600, 60.0)],
}

# The largest request body the hosted app accepts (a character import is a
# few hundred kilobytes at most).
MAX_BODY_BYTES = 2 * 1024 * 1024


class RateLimiter:
    """Sliding-window counters keyed by ``(bucket, key)``."""

    def __init__(self, rules=None, clock=time.monotonic):
        self.rules = {b: sorted(r, key=lambda w: w[1]) for b, r in (rules or DEFAULT_RULES).items()}
        self._clock = clock
        self._hits: dict[tuple[str, str], deque] = {}
        self._lock = threading.Lock()
        self._calls = 0

    def hit(self, bucket: str, key: str) -> float | None:
        """Count one request; ``None`` if allowed, else seconds to wait.

        A refused request is not counted, so a client that waits as told gets
        back in."""
        rules = self.rules.get(bucket)
        if not rules:
            return None
        longest = rules[-1][1]
        now = self._clock()
        with self._lock:
            self._calls += 1
            if self._calls % 1000 == 0:
                self._sweep(now)
            times = self._hits.setdefault((bucket, key), deque())
            while times and now - times[0] >= longest:
                times.popleft()
            wait = 0.0
            for limit, window in rules:
                inside = [t for t in times if now - t < window] if window < longest else times
                if len(inside) >= limit:
                    wait = max(wait, window - (now - inside[-limit]))
            if wait > 0:
                return wait
            times.append(now)
            return None

    def _sweep(self, now: float) -> None:
        for key in list(self._hits):
            longest = self.rules[key[0]][-1][1]
            times = self._hits[key]
            while times and now - times[0] >= longest:
                times.popleft()
            if not times:
                del self._hits[key]


def limiter_from_env() -> RateLimiter | None:
    """The hosted app's limiter, or ``None`` when ``AOSE_RATE_LIMIT=0``."""
    if os.environ.get("AOSE_RATE_LIMIT", "1").lower() in ("0", "false", "no", "off"):
        return None
    return RateLimiter()


def retry_after(seconds: float) -> str:
    return str(max(1, math.ceil(seconds)))
