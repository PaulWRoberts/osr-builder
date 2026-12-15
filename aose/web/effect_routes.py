"""Active effects on the live sheet: spells, conditions and custom buffs
(``aose/engine/effects.py``).

- ``POST …/effects/add``: a spell's effect (``spell_id``, ``reversed``,
  ``effect``, ``class_id`` for the caster level), a catalogued condition
  (``condition_id``) or a custom one (``name``, ``target``, ``value``,
  ``amount`` + ``unit``).
- ``POST …/effects/remove`` (``effect_id``).
- ``POST …/effects/advance`` (``amount`` + ``unit``): game time passes and
  timed effects run down. The turn clock calls the engine's ``advance``.

Each answers 303 to the sheet, for the PC or one of their retainers.
"""
from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from aose.characters.storage import save_character
from aose.engine import death, effects
from aose.engine.features import race_level

router = APIRouter()

_RET = "/character/{character_id}/retainer/{retainer_id}"


def _amount_rounds(amount: str, unit: str) -> int | None:
    if not (amount or "").strip():
        return None
    try:
        n = int(amount)
    except ValueError:
        raise HTTPException(400, "The duration must be a whole number.")
    if not 1 <= n <= 9999:
        raise HTTPException(400, "The duration must be between 1 and 9999.")
    try:
        return effects.to_rounds(n, unit)
    except effects.EffectError as e:
        raise HTTPException(400, str(e))


def _caster_level(who, class_id: str) -> int:
    entry = next((e for e in who.classes if e.class_id == class_id), None) if class_id else None
    return entry.level if entry is not None else race_level(who)


@router.post("/character/{character_id}/effects/add")
@router.post(_RET + "/effects/add")
async def effects_add(request: Request, character_id: str, retainer_id: str | None = None,
                      spell_id: str = Form(""), reversed: str = Form("false"),
                      effect: str = Form("-1"), class_id: str = Form(""),
                      condition_id: str = Form(""), name: str = Form(""),
                      target: str = Form(""), value: str = Form("0"),
                      amount: str = Form(""), unit: str = Form("rounds")):
    from aose.engine.custom_spells import with_custom_spells
    from aose.web.routes import _caster, spec_and_game
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    if death.is_dead(who, data):
        raise HTTPException(400, "A dead character has no effects.")
    try:
        effect_n, value_n = int(effect or -1), int(value or 0)
    except ValueError:
        raise HTTPException(400, "Bonuses are whole numbers.")
    try:
        if spell_id:
            effects.apply_spell(who, with_custom_spells(data, who), spell_id,
                                level=_caster_level(who, class_id),
                                reversed=reversed.lower() in ("true", "1", "on", "yes"),
                                effect=effect_n)
        elif condition_id:
            effects.apply_condition(who, data, condition_id,
                                    rounds=_amount_rounds(amount, unit))
        else:
            effects.apply_custom(who, name, target=target or None, value=value_n,
                                 rounds=_amount_rounds(amount, unit))
    except effects.EffectError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/effects/remove")
@router.post(_RET + "/effects/remove")
async def effects_remove(request: Request, character_id: str, retainer_id: str | None = None,
                         effect_id: str = Form(...)):
    from aose.web.routes import _caster, spec_and_game
    spec, _data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    try:
        effects.remove_effect(who, effect_id)
    except effects.EffectError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/effects/advance")
@router.post(_RET + "/effects/advance")
async def effects_advance(request: Request, character_id: str, retainer_id: str | None = None,
                          amount: str = Form("1"), unit: str = Form("turns")):
    """Game time passes for this character (or retainer): every timed effect
    runs down and those that run out end."""
    from aose.engine import dice
    from aose.web.routes import _caster, spec_and_game
    spec, _data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    rounds = _amount_rounds(amount, unit)
    if rounds is None:
        raise HTTPException(400, "How much time passes?")
    ended = effects.advance(who, rounds)
    if ended:
        dice.notice("Ended: " + ", ".join(ended) + ".")
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)
