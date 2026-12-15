"""Page negotiation for the Svelte front end.

Every page route keeps its URL and builds the same context it always did, then
hands it to :func:`page` instead of a Jinja template. ``page`` answers in one of
two shapes:

* ``X-AOSE-SPA: 1`` request (the running Svelte app) → JSON page payload
  ``{"page", "data", "session", "versions", "game"}``.
* Anything else (a browser typing the URL, a test client) → the HTML shell that
  boots the app, with the same payload embedded so the first paint needs no
  second request. Under ``AOSE_SSR=1`` (the test suite) the shell also carries
  the Svelte components rendered to HTML, so HTML assertions keep working.

POST routes are unchanged: they still mutate and 303-redirect.
:class:`SpaRedirectMiddleware` turns that redirect into ``{"redirect": url}`` for
app requests, so ``fetch`` can see the target (including any ``#modal-…``
fragment) instead of silently following it.
"""
from __future__ import annotations

import json
from html import escape
from pathlib import Path
from typing import Any

from fastapi.encoders import jsonable_encoder
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from aose.engine import dice as dice_engine
from aose.web.game_context import game_url, listed_game_id, request_game_id, request_games

SPA_HEADER = "x-aose-spa"
APP_DIR = Path(__file__).parent / "static" / "app"

_STYLESHEETS = (
    "/static/sheaf/components.css",
    "/static/sheaf/tokens.css", "/static/sheaf/chrome.css", "/static/sheaf/parts.css",
    "/static/sheaf/sheet.css", "/static/sheaf/pages.css", "/static/sheaf/ledger.css",
)

FAVICON_LINK = '<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">'

_NOT_BUILT = (
    '<main class="page"><section class="panel"><h1>Front end not built</h1>'
    "<p>The Svelte bundle is missing. From the project root run:</p>"
    "<pre>npm --prefix frontend install\nnpm --prefix frontend run build</pre>"
    "</section></main>"
)


def wants_json(request: Request) -> bool:
    return request.headers.get(SPA_HEADER) == "1"


def _session(request: Request) -> dict[str, Any]:
    from aose.web.auth.usernames import session_username

    session = request.scope.get("session") or {}
    # The plaque shows the username, never the email (stays server-side).
    uid = session.get("uid")
    # In an active campaign: the app keeps a live event stream open.
    live = False
    if uid:
        from aose.web.auth.identity import safe_uid
        from aose.web.live import in_active_campaign
        live = in_active_campaign(getattr(request.app.state, "database", None), safe_uid(uid))
    return {"uid": uid, "username": session_username(request), "live": live}


def _versions(request: Request) -> dict[str, dict[str, Any]]:
    """Hosted owner characters loaded while building this page, with the
    revision the page was built from. The app sends these back on every
    ``/character/{character_id}/…`` POST — the same optimistic-concurrency contract the
    auth middleware used to stamp into server-rendered forms."""
    owner = getattr(request.state, "characters_dir", None)
    revisions = getattr(owner, "loaded_revisions", None) or {}
    identities = getattr(owner, "loaded_identities", None) or {}
    return {character_id: {"revision": rev, "identity": identities[character_id]}
            for character_id, rev in revisions.items() if character_id in identities}


def _game_block(request: Request) -> dict[str, Any]:
    """The labels and tables of the game this page is about (the one the
    route resolved, else the default game), and ``urls``: that game's
    settings and campaigns pages, built by ``game_url`` (no ``?game=`` for the
    default game; the default game's pages when this one isn't offered)."""
    game_id = request_game_id(request)
    listed = listed_game_id(request, game_id)
    return {**request_games(request).get(game_id).game.payload(),
            "urls": {"settings": game_url(request, "/settings", listed),
                     "campaigns": game_url(request, "/campaigns", listed)}}


def build_payload(request: Request, name: str, context: dict[str, Any] | None) -> dict[str, Any]:
    data = {k: v for k, v in (context or {}).items() if k != "request"}
    url = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    return {
        "page": name,
        "url": url,
        "data": jsonable_encoder(data),
        "session": _session(request),
        "versions": _versions(request),
        "game": _game_block(request),
    }


def _script_json(payload: dict[str, Any]) -> str:
    """JSON safe to inline in a <script> element (no ``</script>``, no form tags
    for the hosted-revision rewriter to match)."""
    return (json.dumps(payload)
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def render_shell(payload: dict[str, Any]) -> str:
    from aose.web import ssr

    head = body = ""
    if ssr.enabled():
        head, body = ssr.render(payload)
    elif not (APP_DIR / "app.js").exists():
        body = _NOT_BUILT
    links = "".join(f'<link rel="stylesheet" href="{href}">' for href in _STYLESHEETS)
    if (APP_DIR / "app.css").exists():
        links += '<link rel="stylesheet" href="/static/app/app.css">'
    game = payload.get("game", {})
    site_title = escape(str(game.get("title") or f"{game.get('short_name') or 'OSE'} Character Builder"))
    title = "" if "<title" in head else f"<title>{site_title}</title>"
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="UTF-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
        f"{FAVICON_LINK}\n{title}{links}{head}\n</head>\n<body>\n"
        f'<div id="app">{body}</div>\n'
        f'<script id="aose-initial" type="application/json">{_script_json(payload)}</script>\n'
        '<script type="module" src="/static/app/app.js"></script>\n'
        "</body>\n</html>\n"
    )


def _for_view(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
    """A public view's payload without the keys that name a private source
    (the RuleSet fields of a supplement panel, such as one source's cults):
    they are pinned off there, and the page mustn't name the book."""
    games = getattr(request.state, "games", None)
    if games is None or not getattr(games, "is_public_view", False):
        return payload
    private = {s for g in games.loaded_ids if games.full.is_loaded(g)
               for s in games.full.get(g).sources if s not in games.get(g).sources}
    if not private:
        return payload

    def strip(node):
        if isinstance(node, dict):
            return {k: strip(v) for k, v in node.items()
                    if not (isinstance(k, str) and any(p in k for p in private))}
        if isinstance(node, list):
            return [strip(v) for v in node]
        return node
    return strip(payload)


def _no_store(response: Response) -> Response:
    # One URL answers with HTML or JSON depending on the header. Without Vary
    # and no-store, Back can resurrect a JSON body as the document.
    response.headers["Vary"] = "X-AOSE-SPA"
    response.headers.setdefault("Cache-Control", "no-store")
    return response


def page(request: Request, name: str, context: dict[str, Any] | None = None,
         status_code: int = 200) -> Response:
    """Render page ``name`` (a key in the Svelte page registry) from ``context``."""
    payload = _for_view(request, build_payload(request, name, context))
    if wants_json(request):
        return _no_store(JSONResponse(payload, status_code=status_code))
    return _no_store(HTMLResponse(render_shell(payload), status_code=status_code))


class SpaRedirectMiddleware(BaseHTTPMiddleware):
    """For app requests, replace a 3xx with ``200 {"redirect": location}``.

    Registered outside the session and auth middleware so it also catches the
    auth gate's redirect to ``/login`` and keeps any session ``Set-Cookie``.
    """

    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        if not wants_json(request):
            return await call_next(request)
        # Every physical die the engine rolls for this request lands in the
        # tray; the app replays them as 3D dice before showing the result.
        # (The list is shared with call_next's task through the copied context.)
        with dice_engine.tray() as rolled:
            response = await call_next(request)
        if not (300 <= response.status_code < 400):
            return response
        location = response.headers.get("location")
        if location is None:
            return response
        body: dict[str, Any] = {"redirect": location}
        if rolled:
            body["dice"] = list(rolled)
        if rolled.rolls:
            # the same rolls in words, toasted once the dice settle
            body["rolled"] = dice_engine.describe(rolled.rolls)
        if rolled.notice:
            body["notice"] = rolled.notice
        converted = JSONResponse(body)
        for key, value in response.raw_headers:
            if key.lower() == b"set-cookie":
                converted.raw_headers.append((key, value))
        return _no_store(converted)
