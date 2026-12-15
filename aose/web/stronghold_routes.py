"""Stronghold planner routes (PB p123-127; ``aose/engine/strongholds.py``).

Every route follows the sheet pattern: load the character, mutate, save, 303
back to the sheet. Under Strict Mode the owner may still plan freely, but only
the referee waives engineers, records a stronghold as built, or removes a
built one (from the campaign character page).
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from aose.characters.storage import save_character
from aose.engine import strongholds as engine
from aose.engine.strongholds import StrongholdError

router = APIRouter()

# Form fields each kind of line takes (the rest of a posted form is ignored).
_LINE_FIELDS = {
    "structure": {"structure_id": str, "count": int},
    "run": {"structure_id": str, "length_ft": int, "height_ft": int},
    "delving": {"sections": int},
    "tower": {"diameter_ft": int, "height_ft": int, "bastion": bool, "count": int},
    "interior": {"feature_id": str, "count": int, "secret": bool},
    "other": {"label": str, "cost_gp": int},
}


def _spec(request: Request, character_id: str):
    """The character with its own game's pack (``spec_and_game``): routes
    reach game data only through the character's game."""
    from aose.web.routes import spec_and_game
    return spec_and_game(request, character_id)


def _strict(request: Request, character_id: str) -> bool:
    from aose.web.routes import character_strict
    return character_strict(request, character_id)


def _refuse_strict(request: Request, character_id: str, what: str) -> None:
    if _strict(request, character_id):
        raise HTTPException(400, f"Strict Mode: only the referee can {what}.")


def _save(request: Request, character_id: str, spec) -> RedirectResponse:
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


def _bool(value) -> bool:
    return str(value).strip().lower() in ("1", "true", "on", "yes")


def _line_fields(kind: str, form, *, partial: bool) -> dict:
    """The typed fields of a posted line form. A blank number is left out, so
    an add lets the model refuse a missing size and an update keeps the old
    value. Checkboxes are False when absent on an add, unchanged on an update."""
    fields = _LINE_FIELDS.get(kind)
    if fields is None:
        raise HTTPException(400, "Choose what kind of line to add.")
    out: dict = {"kind": kind}
    for name, typ in fields.items():
        raw = form.get(name)
        if typ is bool:
            if raw is not None or not partial:
                out[name] = _bool(raw) if raw is not None else False
            continue
        text = "" if raw is None else str(raw).strip()
        if text == "":
            continue
        if typ is int:
            try:
                out[name] = int(text)
            except ValueError:
                raise HTTPException(400, f"{name.replace('_', ' ').capitalize()} must be a whole number.")
        else:
            out[name] = text
    return out


@router.post("/character/{character_id}/stronghold/new")
async def stronghold_new(request: Request, character_id: str):
    form = await request.form()
    spec, data = _spec(request, character_id)
    try:
        engine.new_plan(spec, str(form.get("name", "")), str(form.get("site", "wilderness")))
    except StrongholdError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/stronghold/{sid}/settings")
async def stronghold_settings(request: Request, character_id: str, sid: str):
    """Name, site, site note, interior approach, in favour, engineers waived,
    notes. Checkboxes are read from a ``fields`` list so an unticked box
    clears; only the fields named are changed."""
    form = await request.form()
    spec, data = _spec(request, character_id)
    try:
        st = engine.get(spec, sid)
    except StrongholdError as e:
        raise HTTPException(400, str(e))
    named = set(form.getlist("fields")) or {k for k in form.keys()}
    changes: dict = {}
    for key in ("name", "site", "site_note", "interior", "notes"):
        if key in named and key in form:
            changes[key] = str(form.get(key))
    for key in ("in_favour", "engineers_waived"):
        if key in named:
            changes[key] = _bool(form.get(key, ""))
    if "engineers_waived" in changes and changes["engineers_waived"] != st.engineers_waived:
        _refuse_strict(request, character_id, "waive the engineers")
    try:
        engine.update_settings(spec, sid, **changes)
    except StrongholdError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/stronghold/{sid}/line/add")
async def stronghold_line_add(request: Request, character_id: str, sid: str):
    form = await request.form()
    spec, data = _spec(request, character_id)
    fields = _line_fields(str(form.get("kind", "")), form, partial=False)
    try:
        engine.add_line(spec, sid, fields, data)
    except StrongholdError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/stronghold/{sid}/line/{line_id}/update")
async def stronghold_line_update(request: Request, character_id: str, sid: str, line_id: str):
    form = await request.form()
    spec, data = _spec(request, character_id)
    try:
        st = engine.get(spec, sid)
        line = next((l for l in st.lines if l.line_id == line_id), None)
        if line is None:
            raise StrongholdError("No such line in this plan.")
        fields = _line_fields(line.kind, form, partial=True)
        fields.pop("kind", None)
        engine.update_line(spec, sid, line_id, fields, data)
    except StrongholdError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/stronghold/{sid}/line/{line_id}/remove")
async def stronghold_line_remove(request: Request, character_id: str, sid: str, line_id: str):
    spec, data = _spec(request, character_id)
    try:
        engine.remove_line(spec, sid, line_id)
    except StrongholdError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/stronghold/{sid}/record")
async def stronghold_record(request: Request, character_id: str, sid: str):
    """Mark a plan as built without paying (a stronghold built at the table,
    or granted). Referee-only under Strict Mode."""
    _refuse_strict(request, character_id, "record a stronghold as built")
    spec, data = _spec(request, character_id)
    try:
        engine.record_built(spec, sid)
    except StrongholdError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


@router.post("/character/{character_id}/stronghold/{sid}/remove")
async def stronghold_remove(request: Request, character_id: str, sid: str):
    """Delete a plan, or a built stronghold's record (referee-only under
    Strict Mode once built)."""
    spec, data = _spec(request, character_id)
    try:
        st = engine.get(spec, sid)
    except StrongholdError as e:
        raise HTTPException(400, str(e))
    if st.status != "plan":
        _refuse_strict(request, character_id, "remove a stronghold that is approved or built")
    try:
        engine.remove_stronghold(spec, sid)
    except StrongholdError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


# ── Construction (spec 2026-12-10-stronghold-construction) ──────────────────
# Begin and Buy pay the price (Strict Mode: once the referee has approved);
# Advance pays a month of the engineers. Re-timing the delivery, waiving the
# engineers and abandoning are the referee's under Strict Mode.

def _act(request: Request, character_id: str, sid: str, fn) -> RedirectResponse:
    spec, data = _spec(request, character_id)
    try:
        fn(spec, data)
    except StrongholdError as e:
        raise HTTPException(400, str(e))
    return _save(request, character_id, spec)


def _months(form) -> int:
    raw = str(form.get("delivery_months", "") or "0").strip()
    try:
        return int(raw)
    except ValueError:
        raise HTTPException(400, "Delivery months must be a whole number.")


@router.post("/character/{character_id}/stronghold/{sid}/begin")
async def stronghold_begin(request: Request, character_id: str, sid: str):
    form = await request.form()
    strict = _strict(request, character_id)
    hire = _bool(form.get("hire_engineers", ""))
    months = _months(form)
    return _act(request, character_id, sid, lambda spec, data: engine.begin(
        spec, sid, data, strict=strict, hire_engineers=hire, delivery_months=months))


@router.post("/character/{character_id}/stronghold/{sid}/buy")
async def stronghold_buy(request: Request, character_id: str, sid: str):
    strict = _strict(request, character_id)
    return _act(request, character_id, sid, lambda spec, data: engine.buy(spec, sid, data, strict=strict))


@router.post("/character/{character_id}/stronghold/{sid}/advance")
async def stronghold_advance(request: Request, character_id: str, sid: str):
    form = await request.form()
    expect = str(form.get("at", "")).strip() or None
    return _act(request, character_id, sid, lambda spec, data: engine.advance_month(spec, sid, data, expect))


@router.post("/character/{character_id}/stronghold/{sid}/withdraw")
async def stronghold_withdraw(request: Request, character_id: str, sid: str):
    """Outside Strict Mode the owner may lift an approval left from a
    campaign (under Strict Mode only the referee withdraws it)."""
    _refuse_strict(request, character_id, "withdraw an approval")
    return _act(request, character_id, sid, lambda spec, data: engine.withdraw_approval(spec, sid))


@router.post("/character/{character_id}/stronghold/{sid}/delivery")
async def stronghold_delivery(request: Request, character_id: str, sid: str):
    form = await request.form()
    _refuse_strict(request, character_id, "re-time the delivery")
    months = _months(form)
    return _act(request, character_id, sid, lambda spec, data: engine.set_delivery(spec, sid, months))


@router.post("/character/{character_id}/stronghold/{sid}/waiver")
async def stronghold_waiver(request: Request, character_id: str, sid: str):
    form = await request.form()
    _refuse_strict(request, character_id, "waive the engineers")
    waived = _bool(form.get("waived", ""))
    return _act(request, character_id, sid, lambda spec, data: engine.set_waiver(spec, sid, waived, data))


@router.post("/character/{character_id}/stronghold/{sid}/abandon")
async def stronghold_abandon(request: Request, character_id: str, sid: str):
    _refuse_strict(request, character_id, "abandon building")
    return _act(request, character_id, sid, lambda spec, data: engine.abandon(spec, sid, data))
