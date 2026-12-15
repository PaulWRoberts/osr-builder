"""Operational endpoints: container health probe and crawler policy.

Both routes must answer before any session exists, so they are listed in
``_PUBLIC_PREFIXES`` in :mod:`aose.web.auth.middleware`. Neither touches game
data, per-user storage, or templates.
"""

from fastapi import APIRouter
from fastapi.responses import JSONResponse, PlainTextResponse

router = APIRouter()

ROBOTS_TXT = "User-agent: *\nDisallow: /\n"


@router.get("/healthz")
async def healthz() -> JSONResponse:
    """Liveness probe for the container HEALTHCHECK and any reverse proxy."""
    return JSONResponse({"status": "ok"})


@router.get("/robots.txt", response_class=PlainTextResponse)
async def robots_txt() -> PlainTextResponse:
    """Disallow all crawling. The deployment is invite-only and unlisted."""
    return PlainTextResponse(ROBOTS_TXT)
