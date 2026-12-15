"""Owner switches for read-only sharing.

A shared character is read at its own address, ``/character/<id>`` — see
``character_sheet`` in ``routes.py``. These routes only flip the flag. They are
ordinary owner POSTs: the middleware has already checked the character is the
caller's (and its revision) before either runs.

The router is registered only when auth is on — see ``create_app``.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from aose.characters import shares
from aose.web.auth.workspace import current_uid

router = APIRouter()

# One message for unshared, deleted and nonexistent alike: distinguishing them
# would let a signed-in user probing ids confirm a guess.
GONE_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><title>Link unavailable</title></head>
<body style="font-family:Georgia,serif;margin:4rem auto;max-width:32rem;text-align:center">
<h1>This link is no longer available</h1>
<p>The character may have been un-shared or deleted.</p>
</body></html>
"""


def gone() -> HTMLResponse:
    return HTMLResponse(GONE_HTML, status_code=404,
                        headers={"Cache-Control": "private, no-store"})


def _set(request: Request, character_id: str, shared: bool) -> RedirectResponse:
    try:
        shares.set_shared(request.app.state.database, current_uid(request), character_id, shared)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"Character '{character_id}' not found")
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/share/enable")
async def share_enable(request: Request, character_id: str):
    """Make this character readable at ``/character/<id>`` by anyone signed in to the site."""
    return _set(request, character_id, True)


@router.post("/character/{character_id}/share/disable")
async def share_disable(request: Request, character_id: str):
    """Stop sharing. The same address works again if sharing is re-enabled."""
    return _set(request, character_id, False)
