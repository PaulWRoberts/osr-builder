"""Character portraits: serving the library and choosing one.

``GET /portraits/{game}/{file}`` serves a portrait image of a game this
request may reach (its registry: the site's game and the user's packs, or the
public view for a public-tier user), and only a file its pack's manifest
names. ``POST /character/{id}/portrait`` stores a pick.

The library and which portrait a character shows: ``aose/engine/portraits.py``.
"""
from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from aose.characters.storage import save_character
from aose.data.loader import GameData
from aose.engine.portraits import character_portrait, chosen_portrait, portrait_choices
from aose.models import CharacterSpec, Portrait
from aose.data.games import UnknownGameError
from aose.web.game_context import game_data

router = APIRouter()

# A file's URL carries its fingerprint, so a browser may keep it for good.
CACHE_FOREVER = "private, max-age=31536000, immutable"


def portrait_view(data: GameData, portrait: Portrait | None) -> dict | None:
    """``{id, url, thumb, race, label}`` for the page, or ``None``."""
    if portrait is None:
        return None
    base = f"/portraits/{data.game.id}"
    races = list(dict.fromkeys(data.races[r].name for r in portrait.races if r in data.races))
    return {"id": portrait.id,
            "url": f"{base}/{portrait.sheet_file}?v={portrait.version}",
            "thumb": f"{base}/{portrait.thumb_file}?v={portrait.version}",
            "race": " / ".join(races),
            "label": portrait.label}


def portrait_list(data: GameData, race_id: str) -> list[dict]:
    """The picker's choices: the race's own first (``own``), then the rest."""
    return [{**portrait_view(data, p), "own": own} for p, own in portrait_choices(data, race_id)]


def sheet_portrait_context(spec: CharacterSpec, data: GameData) -> dict:
    """What the sheet page needs: the portrait shown and the picker's list."""
    return {"portrait": portrait_view(data, character_portrait(spec, data)),
            "portraits": portrait_list(data, spec.race_id)}


def draft_portrait_context(data: GameData, race_id: str, picked: str | None) -> dict:
    """What the wizard's identity step needs: the list and the current pick
    (the race's default until the player picks)."""
    shown = chosen_portrait(data, race_id, picked)
    return {"portraits": portrait_list(data, race_id),
            "portrait_selected": shown.id if shown else None}


@router.get("/portraits/{game_id}/{filename}")
async def portrait_file(request: Request, game_id: str, filename: str):
    try:
        data = game_data(request, game_id)
    except UnknownGameError:
        raise HTTPException(404, "No such portrait.") from None
    names = {name for p in data.portraits.values() for name in (p.sheet_file, p.thumb_file)}
    if filename not in names or data.portrait_dir is None:
        raise HTTPException(404, "No such portrait.")
    return FileResponse(data.portrait_dir / filename, media_type="image/webp",
                        headers={"Cache-Control": CACHE_FOREVER})


@router.post("/character/{character_id}/portrait")
async def portrait_set(request: Request, character_id: str, portrait: str = Form("")):
    from aose.web.routes import spec_and_game

    spec, data = spec_and_game(request, character_id)
    if portrait not in data.portraits:
        raise HTTPException(400, "That portrait isn't in this game's library.")
    spec.portrait = portrait
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)
