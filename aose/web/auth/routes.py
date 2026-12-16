from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from aose.web.auth.identity import normalise_email, safe_uid
from aose.web.auth.verify import TokenError
from aose.web.auth.usernames import (
    UsernameAlreadySet, UsernameError, claim_username, session_username, username_for,
)
from aose.web.auth.workspace import current_uid, seed_user_workspace
from aose.characters.access import resolve_access
from aose.characters.database import HostedCharacters
from aose.web.sites import registry_for, request_host, site_game, view_for
from aose.web.spa import page
from aose.web.templating import make_templates

router = APIRouter()

# The browser only ever sees "sign-in failed" — deliberately, since the reason
# is often something the user can't act on. The server log is where the actual
# cause has to be legible, or a misconfigured deployment looks like a bad password.
log = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = make_templates(str(TEMPLATES_DIR))
# The plaque names the signed-in user by username; email is never displayed.
templates.env.globals["session_username"] = session_username


def _public_product(request: Request) -> dict | None:
    """The public site's title and notices, for the sign-in page a stranger
    sees when the public tier is on, or on a public site (the public view's
    game profile). Never on a full-only site."""
    cfg = request.app.state.auth_config
    if getattr(request.state, "full_only", False):
        return None
    if not (cfg.public_tier or getattr(request.state, "site_public", False)):
        return None
    public = request.app.state.games.public_registry()
    if public is None:
        return None
    site = site_game(request.app.state.sites or {}, request_host(request.headers))
    game = public.get(site if site and public.is_loaded(site) else public.default_id).game
    return {"title": game.payload()["title"], "subtitle": game.subtitle,
            "notices": list(game.notices)}


@router.get("/login", response_class=HTMLResponse)
async def login_form(request: Request):
    cfg = request.app.state.auth_config
    return templates.TemplateResponse(
        request,
        "auth/login.html",
        {
            "firebase_api_key": cfg.firebase_api_key,
            "firebase_auth_domain": cfg.firebase_auth_domain,
            "firebase_project_id": cfg.firebase_project_id,
            "use_emulator": cfg.use_emulator,
            "emulator_host": cfg.emulator_host,
            "dev_login": cfg.dev_login,
            "product": _public_product(request),
            # Anyone with a Google account gets in here: AOSE_PUBLIC_OPEN is
            # on and this host is not full-only (full grants alone).
            "open_signup": cfg.public_open and not getattr(request.state, "full_only", False),
        },
    )


@router.post("/login/session")
async def login_session(request: Request):
    verifier = request.app.state.auth_verifier
    body = await request.json()
    id_token = body.get("idToken", "")
    try:
        user = verifier.verify(id_token)
    except TokenError as exc:
        log.warning("sign-in rejected: token verification failed: %s", exc)
        return JSONResponse({"error": "invalid token"}, status_code=401)
    if not user.email_verified:
        log.warning("sign-in rejected: email not verified for uid %s", user.uid)
        return JSONResponse({"error": "not invited"}, status_code=403)
    cfg = request.app.state.auth_config
    access = resolve_access(request.app.state.database, user.email, user.uid,
                            admin_emails=cfg.admin_emails, signing_in=True,
                            open_public=cfg.public_open)
    public_view = None
    if access is not None:
        public_view = view_for(access.tier, site_public=getattr(request.state, "site_public", False),
                               full_only=getattr(request.state, "full_only", False),
                               public_tier_on=cfg.public_tier)
        if public_view is None:
            log.warning("sign-in rejected: %s has public-tier access, which this site "
                        "doesn't serve", normalise_email(user.email))
            return JSONResponse({"error": "not invited"}, status_code=403)
    if access is None:
        log.warning("sign-in rejected: %s has no access grant", normalise_email(user.email))
        return JSONResponse({"error": "not invited"}, status_code=403)
    request.session["uid"] = user.uid
    request.session["email"] = normalise_email(user.email)
    # Eagerly seed the per-user workspace so it exists before the first page
    # load: only with the games this user may reach on this site.
    games = registry_for(request.app.state.games, access.packs,
                         getattr(request.state, "site_game", None),
                         public=public_view)
    if games is not None:
        uid = safe_uid(user.uid)
        seed_user_workspace(cfg.users_root / uid,
                            HostedCharacters(request.app.state.database, uid, games),
                            getattr(request.app.state, "examples_dir", None))
    return JSONResponse({"ok": True})


@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


def _next_path(value) -> str:
    """Only a local path: one leading ``/``, never ``//`` or a backslash."""
    value = value if isinstance(value, str) else ""
    if value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return "/"


def _welcome(request: Request, *, username: str = "", error: str = "", next_path: str = "/",
             status_code: int = 200):
    return page(request, "welcome", {"username": username, "error": error, "next": next_path},
                status_code=status_code)


@router.get("/welcome")
async def welcome(request: Request):
    next_path = _next_path(request.query_params.get("next"))
    if username_for(request.app.state.database, current_uid(request)) is not None:
        return RedirectResponse(url=next_path, status_code=303)
    return _welcome(request, next_path=next_path)


@router.post("/welcome")
async def claim_welcome(request: Request):
    form = await request.form()
    next_path = _next_path(form.get("next"))
    typed = str(form.get("username", ""))
    try:
        claim_username(request.app.state.database, current_uid(request), typed)
    except UsernameAlreadySet:
        return RedirectResponse(url=next_path, status_code=303)
    except UsernameError as exc:
        return _welcome(request, username=typed.strip(), error=str(exc), next_path=next_path,
                        status_code=400)
    return RedirectResponse(url=next_path, status_code=303)
