"""Response headers that must hold regardless of which proxy fronts the app.

The hosted deployment must never appear in a search index, and browsers should
get the usual safety headers. Asserting them here rather than in the
reverse-proxy config means the guarantee travels with the application to any
host.
"""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

ROBOTS_TAG = "noindex, nofollow, noarchive, nosnippet"

# Sent on every response. SAMEORIGIN (not DENY) because the campaign pages
# frame read-only sheets of our own.
SAFETY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}

# HTTPS only, and this host only: no includeSubDomains, because other services
# share the parent domain and are none of this app's business.
HSTS = "max-age=31536000"


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Stamp ``X-Robots-Tag`` and the browser safety headers onto every response.

    Registered last in ``create_app`` so it is the outermost layer and therefore
    also covers the auth middleware's redirect responses and the ``/static``
    mount.
    """

    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        response: Response = await call_next(request)
        response.headers["X-Robots-Tag"] = ROBOTS_TAG
        for name, value in SAFETY_HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = HSTS
        if request.url.path == '/campaigns' or request.url.path.startswith('/campaigns/'):
            response.headers['Cache-Control'] = 'private, no-store'
        return response
