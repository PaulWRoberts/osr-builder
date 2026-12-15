"""Per-session CSRF token for hosted (signed-in) forms.

One token per signed-in session, bound to the user id. Hosted page payloads
carry it as ``csrf``; every hosted POST that changes a user's own state sends it
back as a ``csrf`` form field. Local (auth-off) mode has no session or user, so
it has no token and no check.
"""
from __future__ import annotations

import secrets

from fastapi import HTTPException, Request

from aose.web.auth.workspace import current_uid

_EXPIRED = 'This form has expired. Refresh the page and try again.'


def csrf_token(request: Request) -> str:
    uid = current_uid(request)
    if request.session.get('campaign_csrf_uid') != uid or not request.session.get('campaign_csrf'):
        request.session['campaign_csrf_uid'] = uid
        request.session['campaign_csrf'] = secrets.token_urlsafe(32)
    return request.session['campaign_csrf']


def csrf_or_none(request: Request) -> str | None:
    """The token when signed in, else None (local mode)."""
    return None if current_uid(request) is None else csrf_token(request)


def check_csrf(request: Request, form) -> None:
    """403 unless the posted ``csrf`` matches this signed-in session's token."""
    expected = request.session.get('campaign_csrf', '')
    supplied = str(form.get('csrf', ''))
    if (request.session.get('campaign_csrf_uid') != current_uid(request)
            or not expected or not secrets.compare_digest(supplied, expected)):
        raise HTTPException(403, _EXPIRED)


def check_csrf_if_hosted(request: Request, form) -> None:
    """The hosted check; a no-op in local (auth-off) mode."""
    if current_uid(request) is not None:
        check_csrf(request, form)
