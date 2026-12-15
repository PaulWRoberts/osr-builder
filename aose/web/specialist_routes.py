"""Hired specialist routes (PB p120-121; ``aose/engine/specialists.py``).

Every route loads the character, mutates, saves and answers 303 to the sheet.
Under Strict Mode the owner may hire, pay and dismiss, but only at the book
wage: a negotiated wage is the referee's, set from the campaign character page.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from aose.characters.storage import save_character
from aose.engine import specialists as engine
from aose.engine.specialists import SpecialistError

router = APIRouter()


def _spec(request: Request, character_id: str):
    """The character with its own game's pack (``spec_and_game``): routes
    reach game data only through the character's game."""
    from aose.web.routes import spec_and_game
    return spec_and_game(request, character_id)


def _strict(request: Request, character_id: str) -> bool:
    from aose.web.routes import character_strict
    return character_strict(request, character_id)


def _save(request: Request, character_id: str, spec) -> RedirectResponse:
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


def _int(form, name: str, *, default=None, blank_none=False):
    raw = form.get(name)
    text = "" if raw is None else str(raw).strip()
    if text == "":
        return None if blank_none else default
    try:
        return int(text)
    except ValueError:
        raise HTTPException(400, f"{name.replace('_', ' ').capitalize()} must be a whole number.")


def _wage(request, character_id, form, current: int | None):
    """The posted negotiated wage (blank = the book's). Under Strict Mode the
    owner may only re-post the wage already set."""
    if "wage_gp" not in form:
        return current, False
    wage = _int(form, "wage_gp", blank_none=True)
    if wage != current and _strict(request, character_id):
        raise HTTPException(400, "Strict Mode: only the referee sets a negotiated wage.")
    return wage, True


def _project_floor(spec, data, project_id: str, remaining: int) -> None:
    """A stronghold being built keeps the engineers it needs."""
    from aose.engine.strongholds import StrongholdError, project_hires_may_fall_to
    try:
        project_hires_may_fall_to(spec, data, project_id, remaining)
    except StrongholdError as e:
        raise HTTPException(400, str(e))


@router.post("/character/{character_id}/specialists/hire")
async def specialist_hire(request: Request, character_id: str):
    form = await request.form()
    spec, data = _spec(request, character_id)
    wage, _ = _wage(request, character_id, form, None)
    try:
        engine.hire(spec, data, str(form.get("specialist_id", "")),
                    count=_int(form, "count", default=1), name=str(form.get("name", "")),
                    wage_gp=wage, speciality=str(form.get("speciality", "")),
                    works_under=str(form.get("works_under", "")).strip() or None,
                    project=str(form.get("project", "")).strip() or None)
    except SpecialistError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/specialists/{iid}/update")
async def specialist_update(request: Request, character_id: str, iid: str):
    form = await request.form()
    spec, data = _spec(request, character_id)
    try:
        hire = engine.get(spec, iid)
    except SpecialistError as e:
        raise HTTPException(400, str(e))
    changes: dict = {}
    for key in ("name", "speciality", "notes"):
        if key in form:
            changes[key] = str(form.get(key))
    if "works_under" in form:
        changes["works_under"] = str(form.get("works_under")).strip() or None
    if "count" in form:
        changes["count"] = _int(form, "count", default=hire.count)
    if (changes.get("count", hire.count) > hire.count and hire.wage_gp is not None
            and _strict(request, character_id)):
        raise HTTPException(400, "Strict Mode: the negotiated wage covers these hires only; "
                                 "hire more at the book wage.")
    if hire.project is not None and changes.get("count", hire.count) < hire.count:
        _project_floor(spec, data, hire.project,
                       engine.engineers_for(spec, data, hire.project) - (hire.count - changes["count"]))
    wage, posted = _wage(request, character_id, form, hire.wage_gp)
    if posted:
        changes["wage_gp"] = wage
    try:
        engine.update(spec, data, iid, **changes)
    except SpecialistError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/specialists/{iid}/dismiss")
async def specialist_dismiss(request: Request, character_id: str, iid: str):
    form = await request.form()
    spec, data = _spec(request, character_id)
    count = _int(form, "count", blank_none=True)
    try:
        hire = engine.get(spec, iid)
        if hire.project is not None:
            gone = hire.count if count is None else min(count, hire.count)
            _project_floor(spec, data, hire.project, engine.engineers_for(spec, data, hire.project) - gone)
        engine.dismiss(spec, data, iid, count)
    except SpecialistError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/specialists/pay-month")
async def specialist_pay_month(request: Request, character_id: str):
    form = await request.form()
    spec, data = _spec(request, character_id)
    ids = [str(i) for i in form.getlist("instance_id")] if "instance_id" in form else None
    if "subset" in form and ids is None:
        raise HTTPException(400, "Tick at least one hire to pay.")
    try:
        engine.pay_month(spec, data, ids)
    except SpecialistError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/specialists/{iid}/pay-service")
async def specialist_pay_service(request: Request, character_id: str, iid: str):
    form = await request.form()
    spec, data = _spec(request, character_id)
    gp = _int(form, "gp", blank_none=True)
    if gp is None:
        raise HTTPException(400, "Say how much to pay.")
    if _strict(request, character_id):
        try:
            hire = engine.get(spec, iid)
        except SpecialistError as e:
            raise HTTPException(400, str(e))
        kind, floor = engine.type_of(hire, data), engine.wage_of(hire, data)
        if kind and kind.wage.minimum and floor and gp < floor:
            raise HTTPException(400, f"Strict Mode: a {kind.name.lower()} costs at least {floor:,}gp.")
    try:
        engine.pay_service(spec, data, iid, gp, str(form.get("label", "")))
    except SpecialistError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)
