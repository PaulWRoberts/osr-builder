from __future__ import annotations

from contextlib import asynccontextmanager
from html import unescape
import logging
import re
import sqlite3
from urllib.parse import quote

from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from aose.characters.access import resolve_access
from aose.characters.storage import CharacterRulesConflict, StorageLimitReached
from aose.web.sites import HOSTLESS_PATHS, registry_for, request_host, site_key, view_for
from aose.web.auth.identity import safe_uid
from aose.web.auth.usernames import username_for
from aose.web.auth.workspace import resolve_workspace

log = logging.getLogger(__name__)

# /dev/login only exists when AuthConfig.dev_login mounts it; otherwise 404.
_PUBLIC_PREFIXES = ("/login", "/logout", "/static", "/healthz", "/robots.txt", "/dev/login")

# A character's one address. A shared character is readable by any signed-in
# user with a grant; an anonymous GET is sent to sign in and back here.
_SHAREABLE = re.compile(r"^/character/[^/]+$")

# Signed-in users without a username may only reach the page that sets one.
_WELCOME = "/welcome"
# Invite links survive the detour: /welcome sends the user on afterwards.
_INVITE = re.compile(r"^/campaigns/join/[^/]+$")


# Campaign pages a public-tier user reaches only when the campaign's whole
# footprint is within their view (aose/campaigns/footprint.py).
_CAMPAIGN_PAGE = re.compile(r"^/campaigns/(?!events$|join/|receipts(?:/|$))([^/]+)")
_CAMPAIGN_JOIN = re.compile(r"^/campaigns/join/([^/]+)$")
_CAMPAIGN_RECEIPT = re.compile(r"^/campaigns/receipts/([^/]+)$")


def _campaign_of(conn, path: str) -> str | None:
    """The campaign a campaign path is about, if any."""
    import hashlib
    if (m := _CAMPAIGN_JOIN.match(path)) is not None:
        row = conn.execute("SELECT campaign_id FROM invitations WHERE token_hash = ?",
                           (hashlib.sha256(m.group(1).encode()).hexdigest(),)).fetchone()
        return row[0] if row else None
    if (m := _CAMPAIGN_RECEIPT.match(path)) is not None:
        row = conn.execute("SELECT campaign_id FROM operations WHERE id = ?",
                           (m.group(1),)).fetchone()
        return row[0] if row else None
    if (m := _CAMPAIGN_PAGE.match(path)) is not None:
        return m.group(1)
    return None


def campaign_beyond_view(database, path: str, games) -> bool:
    """Whether ``path`` is about a campaign the public view ``games`` lacks
    something of. Runs in the threadpool."""
    from aose.campaigns.footprint import campaign_lacks
    with database.connect() as conn:
        has_campaigns = conn.execute("""SELECT 1 FROM sqlite_master
            WHERE type = 'table' AND name = 'campaigns'""").fetchone()
        if not has_campaigns:
            return False
        campaign_id = _campaign_of(conn, path)
        return campaign_id is not None and campaign_lacks(conn, campaign_id, games)


def _is_public(path: str) -> bool:
    return any(path == p or path.startswith(p + "/")
               for p in _PUBLIC_PREFIXES)


@asynccontextmanager
async def _mutation(database):
    # Acquire the write lock away from the event loop: a second request must
    # never block the first request while it is awaiting its body or renderer.
    with database.connect() as conn:
        await run_in_threadpool(conn.execute, "BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.rollback()
            raise
        else:
            conn.commit()


_CHARACTER_PATH = re.compile(r"^/character/([^/]+)(?:/|$)")
_FORM = re.compile(r"<form\b[^>]*>", re.IGNORECASE)
_ACTION = re.compile(r"\baction\s*=\s*([\"'])(.*?)\1", re.IGNORECASE)
_POST = re.compile(r"\bmethod\s*=\s*([\"'])post\1", re.IGNORECASE)


async def _owner_response(request, call_next):
    owner = request.state.characters_dir
    match = _CHARACTER_PATH.match(request.url.path)
    if request.method == "POST" and match:
        try:
            row = owner.row(match[1])
        except FileNotFoundError:
            return JSONResponse({"detail": "Character not found"}, status_code=404)
        # Cache bytes first so downstream Form parameters can still read them.
        await request.body()
        form = await request.form()
        try:
            expected = int(form.get("revision", ""))
        except (ValueError, TypeError):
            expected = None
        if expected != row["revision"] or form.get("character_identity") != row["id"]:
            return JSONResponse({"detail": "This character changed elsewhere — showing it as it is now. Try again if you still want to."}, status_code=409)

    response = await call_next(request)
    # A route may choose its own private caching (portraits, whose URLs carry a
    # fingerprint); anything else signed in is never stored.
    if not response.headers.get("cache-control", "").startswith("private"):
        response.headers["Cache-Control"] = "private, no-store"
    if "text/html" not in response.headers.get("content-type", ""):
        return response
    # Templates can share arbitrary owner forms. Add versions at one boundary
    # so sheet drawers and future forms cannot omit one. Use the revision read
    # with the displayed spec, even if another writer commits before rendering.
    body = b"".join([chunk async for chunk in response.body_iterator])
    versions = {}

    def versioned_form(found):
        opening = found.group(0)
        if not _POST.search(opening):
            return opening
        action = _ACTION.search(opening)
        target = _CHARACTER_PATH.match(unescape(action[2])) if action else None
        if not target:
            return opening
        character_id = target[1]
        if character_id not in versions:
            try:
                if character_id in owner.loaded_revisions:
                    versions[character_id] = (owner.loaded_identities[character_id],
                                              owner.loaded_revisions[character_id])
                else:
                    row = owner.row(character_id)
                    versions[character_id] = (row["id"], row["revision"])
            except FileNotFoundError:
                return opening
        identity, revision = versions[character_id]
        return (opening + f'<input type="hidden" name="revision" value="{revision}">'
                + f'<input type="hidden" name="character_identity" value="{identity}">')

    rendered = _FORM.sub(versioned_form, body.decode("utf-8")).encode("utf-8")
    headers = dict(response.headers)
    headers.pop("content-length", None)
    return Response(rendered, status_code=response.status_code, headers=headers, background=response.background)


FORBIDDEN_MESSAGE = ("Your account doesn't have access to this site. "
                     "Ask the site's owner if you think it should.")


def forbidden(request: Request) -> Response:
    """The 403 for a signed-in user whose grant doesn't cover this site's game:
    JSON for the app's own data requests, a plain page otherwise."""
    from aose.web.spa import wants_json
    if wants_json(request):
        return JSONResponse({"detail": FORBIDDEN_MESSAGE}, status_code=403,
                            headers={"Cache-Control": "private, no-store"})
    body = ("<!doctype html><meta charset=utf-8><title>No access</title>"
            "<body style='font-family:serif;max-width:32rem;margin:4rem auto'>"
            f"<h1>No access</h1><p>{FORBIDDEN_MESSAGE}</p><p><a href='/logout'>Sign out</a></p>")
    return Response(body, status_code=403, media_type="text/html",
                    headers={"Cache-Control": "private, no-store"})


def not_in_view(request: Request, exc) -> Response:
    """The 403 for content the user's public view lacks (a character or a
    campaign): JSON for the app's own data requests, a plain page otherwise."""
    from aose.web.spa import wants_json
    headers = {"Cache-Control": "private, no-store"}
    if wants_json(request):
        return JSONResponse({"detail": str(exc)}, status_code=403, headers=headers)
    body = ("<!doctype html><meta charset=utf-8><title>Not available</title>"
            "<body style='font-family:serif;max-width:32rem;margin:4rem auto'>"
            f"<h1>Not available</h1><p>{exc}</p><p><a href='/'>Your characters</a></p>")
    return Response(body, status_code=403, media_type="text/html", headers=headers)


TOO_MANY_MESSAGE = "Too many requests. Please wait a moment and try again."


def _over_limit(request: Request, limiter, path: str) -> Response | None:
    """A 413 or 429 when this request is too big or over its client's limit
    (aose/web/ratelimit.py), else ``None``."""
    from aose.web.ratelimit import MAX_BODY_BYTES, retry_after
    if request.method == "POST":
        try:
            size = int(request.headers.get("content-length") or 0)
        except ValueError:
            size = 0
        if size > MAX_BODY_BYTES:
            return Response("Request too large.", status_code=413, media_type="text/plain")
    if path == "/static" or path.startswith("/static/"):
        return None
    ip = request.client.host if request.client else "unknown"
    if request.method == "POST" and path == "/login/session":
        bucket, key = "signin", ip
    elif request.method == "POST":
        uid = request.session.get("uid") if "session" in request.scope else None
        bucket, key = "write", (f"uid:{uid}" if uid else f"ip:{ip}")
    else:
        bucket, key = "read", ip
    wait = limiter.hit(bucket, key)
    if wait is None:
        return None
    log.warning("rate limit: %s over the %s limit; asked to wait %.0fs", key, bucket, wait)
    headers = {"Retry-After": retry_after(wait), "Cache-Control": "no-store"}
    from aose.web.spa import wants_json
    if wants_json(request) or path == "/login/session":
        return JSONResponse({"detail": TOO_MANY_MESSAGE}, status_code=429, headers=headers)
    return Response(TOO_MANY_MESSAGE, status_code=429, media_type="text/plain", headers=headers)


class WorkspaceAuthMiddleware(BaseHTTPMiddleware):
    """Resolve the per-request workspace and gate unauthenticated requests.

    Auth off: set ``request.state`` dirs from globals and pass through.
    Auth on: require a session ``uid`` for non-public paths (else redirect to
    ``/login``) and a username (else redirect to ``/welcome``), then resolve
    the per-user workspace.
    """

    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        config = getattr(request.app.state, "auth_config", None)
        path = request.url.path
        is_public = _is_public(path)

        limiter = getattr(request.app.state, "rate_limiter", None) if config is not None else None
        if limiter is not None:
            refused = _over_limit(request, limiter, path)
            if refused is not None:
                return refused

        # The host picks the game (AOSE_SITES); an unknown host is no site.
        sites = getattr(request.app.state, "sites", None) or {}
        if sites and path not in HOSTLESS_PATHS:
            key = site_key(sites, request_host(request.headers))
            if key is None:
                return Response("Not found", status_code=404, media_type="text/plain")
            request.state.site_game = sites[key]
            public_sites = getattr(request.app.state, "public_sites", frozenset())
            request.state.site_public = key in public_sites
            request.state.full_only = bool(public_sites) and key not in public_sites

        if config is not None and is_public and request.method == "POST" and path == "/login/session":
            # First login seeds hosted characters; use the same nonblocking
            # write boundary as authenticated routes.
            try:
                async with _mutation(request.app.state.database) as conn:
                    response = await call_next(request)
                    if response.status_code >= 400:
                        conn.rollback()
                    return response
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                    raise
                return JSONResponse({"detail": "Storage is busy. Please try again."}, status_code=503)
        if config is not None and not is_public:
            uid = request.session.get("uid") if "session" in request.scope else None
            if not uid:
                target = "/login"
                if request.method == "GET" and _SHAREABLE.match(path):
                    # A shared character needs sign-in; come back after it.
                    target += "?next=" + quote(path, safe="/")
                return RedirectResponse(url=target, status_code=303)
            # Access is looked up on every request, never cached in the cookie,
            # so a revoke takes effect on the next page load.
            access = await run_in_threadpool(
                resolve_access, request.app.state.database, request.session.get("email", ""),
                uid, admin_emails=config.admin_emails, open_public=config.public_open)
            site_public = getattr(request.state, "site_public", False)
            if access is None or (access.tier == "public" and not config.public_tier
                                  and not site_public):
                request.session.clear()
                return RedirectResponse(url="/login", status_code=303)
            request.state.access = access
            public_view = view_for(access.tier, site_public=site_public,
                                   full_only=getattr(request.state, "full_only", False),
                                   public_tier_on=config.public_tier)
            games = None if public_view is None else registry_for(
                request.app.state.games, access.packs,
                getattr(request.state, "site_game", None), public=public_view)
            if games is None:
                return forbidden(request)
            request.state.games = games
            if games.is_public_view and path.startswith("/campaigns/") and await run_in_threadpool(
                    campaign_beyond_view, request.app.state.database, path, games):
                from aose.characters.storage import NotInView
                return not_in_view(request, NotInView())
            if (path != _WELCOME
                    and await run_in_threadpool(username_for, request.app.state.database,
                                                safe_uid(uid)) is None):
                target = _WELCOME
                if request.method == "GET" and (_INVITE.match(path)
                                                or _SHAREABLE.match(path)):
                    target += "?next=" + quote(path, safe="/")
                return RedirectResponse(url=target, status_code=303)
        elif config is None and getattr(request.state, "site_game", None) is not None:
            request.state.games = registry_for(request.app.state.games, None,
                                               request.state.site_game)

        if not (config is not None and is_public):
            # Skip workspace resolution for public auth routes (login/logout) —
            # they have no uid yet and don't need per-user storage dirs.
            ws = resolve_workspace(request)
            request.state.characters_dir = ws.characters_dir
            request.state.drafts_dir = ws.drafts_dir
            request.state.settings_path = ws.settings_path

        if config is not None and not is_public:
            try:
                if request.method == "POST":
                    async with _mutation(request.app.state.database) as conn:
                        response = await _owner_response(request, call_next)
                        if response.status_code >= 400:
                            conn.rollback()
                        return response
                return await _owner_response(request, call_next)
            except CharacterRulesConflict as exc:
                return JSONResponse({"detail": str(exc)}, status_code=409,
                                    headers={"Cache-Control": "private, no-store"})
            except StorageLimitReached as exc:
                return JSONResponse({"detail": str(exc)}, status_code=403,
                                    headers={"Cache-Control": "private, no-store"})
            except ValueError as exc:
                from aose.campaigns.content import CampaignContentError
                if not isinstance(exc, CampaignContentError):
                    raise
                return JSONResponse({"detail": str(exc)}, status_code=403,
                                    headers={"Cache-Control": "private, no-store"})
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                    raise
                return JSONResponse({"detail": "Storage is busy. Please try again."}, status_code=503)
        return await call_next(request)
