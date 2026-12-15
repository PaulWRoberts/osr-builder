"""Live campaign events: an in-process hub and the per-tab event stream.

Each open tab of a signed-in user in an active campaign keeps one Server-Sent
Events stream (``GET /campaigns/events``).  Services publish *after commit*
(``publish_after_commit``) so a rolled-back write never announces anything.
Nothing is stored: a tab that is closed misses its events, and its next
re-read shows the truth anyway.

The app runs as a single process, so a dict of asyncio queues keyed by uid
reaches every tab.  ``publish`` may be called from a worker thread (sync
routes run in the threadpool), so it hands each event to its queue's own loop.
"""
from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, Iterable

QUEUE_SIZE = 100
HEARTBEAT_S = 20.0
RETRY_MS = 5000


class Subscription:
    def __init__(self, hub: "EventHub", uid: str):
        self.hub = hub
        self.uid = uid
        self.loop = asyncio.get_running_loop()
        self.queue: asyncio.Queue = asyncio.Queue(QUEUE_SIZE)

    def offer(self, event: dict) -> None:
        def put():
            try:
                self.queue.put_nowait(event)
            except asyncio.QueueFull:   # a stuck tab loses events, never blocks others
                pass
        try:
            self.loop.call_soon_threadsafe(put)
        except RuntimeError:            # loop closed: the tab is gone
            pass

    def close(self) -> None:
        self.hub._drop(self)


class EventHub:
    def __init__(self):
        self._lock = threading.Lock()
        self._subs: dict[str, set[Subscription]] = {}

    def subscribe(self, uid: str) -> Subscription:
        sub = Subscription(self, uid)
        with self._lock:
            self._subs.setdefault(uid, set()).add(sub)
        return sub

    def _drop(self, sub: Subscription) -> None:
        with self._lock:
            subs = self._subs.get(sub.uid)
            if subs is not None:
                subs.discard(sub)
                if not subs:
                    del self._subs[sub.uid]

    def listeners(self, uid: str) -> int:
        with self._lock:
            return len(self._subs.get(uid, ()))

    def publish(self, uid: str, event: dict) -> None:
        with self._lock:
            subs = list(self._subs.get(uid, ()))
        for sub in subs:
            sub.offer(event)


def hub_of(app) -> EventHub:
    hub = getattr(app.state, "live_hub", None)
    if hub is None:
        hub = app.state.live_hub = EventHub()
    return hub


def event(text: str, *, campaign: str | None = None, characters: Iterable[str] = (),
          mine: bool = False, kind: str = "campaign") -> dict[str, Any]:
    """One event as a tab receives it.  ``text`` is written per recipient on
    the server (players only ever see disguised names); ``mine`` marks the
    actor's own echo — no toast, but their other tabs still refresh."""
    return {"kind": kind, "text": text, "campaign": campaign,
            "characters": list(characters), "mine": mine}


def publish_after_commit(database, hub: EventHub | None, deliveries: list[tuple[str, dict]]) -> None:
    """Queue ``[(uid, event), …]`` to go out once the open transaction commits."""
    if hub is None or not deliveries:
        return
    pending = list(deliveries)

    def send():
        for uid, item in pending:
            hub.publish(uid, item)
    database.after_commit(send)


# -- the stream ----------------------------------------------------------------

def in_active_campaign(database, uid: str | None) -> bool:
    if database is None or not uid:
        return False
    from aose.campaigns.repository import ensure_schema, read_snapshot
    ensure_schema(database)
    with read_snapshot(database) as conn:
        return conn.execute(
            "SELECT 1 FROM members m JOIN campaigns c ON c.id=m.campaign_id "
            "WHERE m.uid=? AND c.status='active' LIMIT 1", (uid,)).fetchone() is not None


def sse(data: dict) -> bytes:
    return f"data: {json.dumps(data, separators=(',', ':'))}\n\n".encode("utf-8")


async def stream(request, sub: Subscription, heartbeat: float = HEARTBEAT_S,
                 still_allowed=None, shows=None):
    """Yield SSE frames until the client goes away.

    ``still_allowed()`` (blocking; run in the threadpool) is asked again once
    ``heartbeat`` seconds have passed since it last was, busy stream or not,
    and the stream ends when it says no: a revoke made by another process (the
    admin script) reaches open tabs within one heartbeat. ``shows(event)``
    filters what this tab may see (another site's campaigns stay out).
    """
    from starlette.concurrency import run_in_threadpool
    loop = asyncio.get_running_loop()
    checked = loop.time()
    try:
        yield f"retry: {RETRY_MS}\n: open\n\n".encode("utf-8")
        while True:
            if await request.is_disconnected():
                break
            if still_allowed is not None and loop.time() - checked >= heartbeat:
                checked = loop.time()
                if not await run_in_threadpool(still_allowed):
                    break
            try:
                item = await asyncio.wait_for(sub.queue.get(), timeout=heartbeat)
            except asyncio.TimeoutError:
                yield b": ping\n\n"
                continue
            if shows is not None and not await run_in_threadpool(shows, item):
                continue
            yield sse(item)
    finally:
        sub.close()
