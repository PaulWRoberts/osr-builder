"""Response headers that must hold regardless of which proxy fronts the app.

The hosted deployment is invite-only and must never appear in a search index.
Asserting that here rather than in the reverse-proxy config means the guarantee
travels with the application to any host.
"""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

ROBOTS_TAG = "noindex, nofollow, noarchive, nosnippet"


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Stamp ``X-Robots-Tag`` onto every response.

    Registered last in ``create_app`` so it is the outermost layer and therefore
    also covers the auth middleware's redirect responses and the ``/static``
    mount.
    """

    async def dispatch(self, request: Request, call_next):  # type: ignore[override]
        response: Response = await call_next(request)
        response.headers["X-Robots-Tag"] = ROBOTS_TAG
        if request.url.path == '/campaigns' or request.url.path.startswith('/campaigns/'):
            response.headers['Cache-Control'] = 'private, no-store'
        return response
