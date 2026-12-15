"""Owner routes for magical research (phase 3r): the player's own spells,
research projects paid week by week, and rewriting a lost spell book.

Every route loads the character, mutates, saves and answers 303 to the sheet,
or 400 with the refusal. In an active campaign a new or edited spell waits for
the referee (``proposed``); outside one it is approved at once. A retainer a
referee has on offer is an NPC and researches nothing.
"""
from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from aose.characters.storage import save_character
from aose.engine import custom_spells as engine
from aose.engine import research

router = APIRouter()


def _spec(request: Request, character_id: str):
    from aose.web.routes import character_offered_retainer, spec_and_game
    spec, data = spec_and_game(request, character_id)
    if character_offered_retainer(request, character_id):
        raise HTTPException(400, "A retainer on offer doesn't research spells")
    return spec, data


def _in_campaign(request: Request, character_id: str) -> bool:
    from aose.web.routes import character_in_campaign
    return character_in_campaign(request, character_id)


def _save(request: Request, character_id: str, spec) -> RedirectResponse:
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


def _flag(value: str) -> bool:
    return value.strip().lower() in ("true", "1", "on", "yes")


@router.post("/character/{character_id}/custom-spells")
async def custom_spell_write(request: Request, character_id: str,
                             class_id: str = Form(...), name: str = Form(...),
                             level: int = Form(...), description: str = Form(...),
                             range: str = Form(""), duration: str = Form(""),
                             reversible: str = Form(""), reverse_name: str = Form("")):
    spec, data = _spec(request, character_id)
    try:
        engine.write(spec, data, class_id, name=name, level=level, description=description,
                     range=range, duration=duration, reversible=_flag(reversible),
                     reverse_name=reverse_name,
                     in_campaign=_in_campaign(request, character_id))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/custom-spells/{custom_id}")
async def custom_spell_edit(request: Request, character_id: str, custom_id: str,
                            name: str = Form(...), level: int = Form(...),
                            description: str = Form(...),
                            range: str = Form(""), duration: str = Form(""),
                            reversible: str = Form(""), reverse_name: str = Form("")):
    spec, data = _spec(request, character_id)
    try:
        engine.edit(spec, data, custom_id, in_campaign=_in_campaign(request, character_id),
                    name=name, level=level, description=description, range=range,
                    duration=duration, reversible=_flag(reversible),
                    reverse_name=reverse_name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/custom-spells/{custom_id}/delete")
async def custom_spell_delete(request: Request, character_id: str, custom_id: str):
    spec, _data = _spec(request, character_id)
    try:
        engine.delete(spec, custom_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


# ── Research projects (Task 4) ───────────────────────────────────────────

@router.post("/character/{character_id}/research/start")
async def research_start(request: Request, character_id: str,
                         class_id: str = Form(...), spell_id: str = Form(...)):
    spec, data = _spec(request, character_id)
    try:
        research.start_spell(spec, data, class_id, spell_id,
                             in_campaign=_in_campaign(request, character_id))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/research/rewrite")
async def research_rewrite(request: Request, character_id: str,
                           class_id: str = Form(...), spell_ids: list[str] = Form(...),
                           book_name: str = Form(""), language: str = Form("")):
    spec, data = _spec(request, character_id)
    try:
        research.start_rewrite(spec, data, class_id, spell_ids, book_name=book_name,
                               language=language)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/research/{project_id}/pay")
async def research_pay(request: Request, character_id: str, project_id: str,
                       weeks: int = Form(1), weeks_done: int | None = Form(None),
                       book: str = Form(""), book_name: str = Form(""),
                       language: str = Form("")):
    """Pay ``weeks`` more weeks. ``weeks_done`` (the weeks the form showed as
    paid) refuses a repeated submission; the final week takes the book the
    spell is written into where the game caps its books (A74)."""
    spec, data = _spec(request, character_id)
    try:
        research.pay_weeks(spec, data, project_id, weeks,
                           in_campaign=_in_campaign(request, character_id),
                           expected_done=weeks_done, book=book, book_name=book_name,
                           language=language)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/research/{project_id}/abandon")
async def research_abandon(request: Request, character_id: str, project_id: str):
    spec, _data = _spec(request, character_id)
    try:
        research.abandon(spec, project_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/research/{project_id}/dismiss")
async def research_dismiss(request: Request, character_id: str, project_id: str):
    spec, _data = _spec(request, character_id)
    try:
        research.dismiss(spec, project_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)
