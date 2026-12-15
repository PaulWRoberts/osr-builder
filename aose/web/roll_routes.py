"""On-sheet dice: ``POST /character/{id}/roll``.

The sheet's big figures roll when pressed: an ability score (an ability
check), a save, a skill, a weapon's attack and its damage, and the dice box
rolls any mix of dice; a turning table's cell turns the undead. The server rolls (``aose/engine/checks.py``) from the
same sheet it shows, so the figures can't disagree, and answers 303 back to
the sheet: the dice tumble and the readout is toasted (``dice.py`` tray).

In an active campaign the player picks who sees the roll
(``aose/campaigns/rolls.py``): themselves, everyone, or the referee alone.
A roll for the referee alone is made outside the tray, so the roller sees
no dice and no result, only a notice that it went to the referee.

A retainer rolls the same way from its own sheet (the ``…/retainer/{rid}``
twin), with a loyalty check besides (``aose/engine/morale.py``);
an animal or bonded companion rolls its attack, damage, saves and morale
from its card (``…/animal/{aid}/roll``).
"""
from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from aose.characters.storage import save_character
from aose.engine import ammo as ammo_rules
from aose.engine import checks, dice
from aose.engine import morale as morale_rules
from aose.engine import turning as turning_engine
from aose.sheet.rolls import KINDS, attack_row, sheet_roll
from aose.sheet.view import build_sheet
from aose.web.auth.workspace import current_uid

router = APIRouter()

# A retainer also checks its loyalty. It makes no morale checks in combat:
# a loyalty check in extreme peril stands in for them (PB p117, p242).
# (Turning stays the character's own: its limit state lives on the sheet.)
RETAINER_KINDS = tuple(k for k in KINDS if k != "turn") + ("loyalty",)
ANIMAL_KINDS = ("attack", "damage", "save", "morale", "dice")
VISIBILITIES = ("self", "public", "referee")


def _deliver(request, character_id: str, subject: str, visibility: str, make, after=None,
             shared=None):
    """Roll with ``make()`` as ``visibility`` asks and log it in the
    character's active campaign as ``subject``; then ``after(result,
    visibility)`` if given; 303 to the sheet. ``shared(result, campaign)``
    runs first for a roll that went to the campaign (not the roller's own),
    so whatever it changes is there when the table hears of the roll."""
    if visibility not in VISIBILITIES:
        raise HTTPException(400, "Unknown roll visibility.")
    uid = current_uid(request)
    campaign = None
    if visibility != "self" and uid is not None:
        from aose.campaigns.rolls import RollLogService
        campaign = RollLogService(request.app.state.database).campaign_for(uid, character_id)
    if campaign is None:
        visibility = "self"          # outside a campaign every roll is the roller's own
    try:
        if visibility == "referee":
            with dice.unrecorded():
                result = make()
        else:
            result = make()
    except checks.CheckError as e:
        raise HTTPException(400, str(e))
    if result.extra.get("never"):    # a morale of 2 or 12: nothing rolled
        dice.notice(f"{result.label}: {result.outcome}.")
        return RedirectResponse(f"/character/{character_id}", status_code=303)
    if campaign is not None and shared is not None:
        shared(result, campaign)
    if campaign is not None:
        from aose.campaigns.rolls import RollLogService
        RollLogService(request.app.state.database).record(
            uid, character_id, subject, visibility, result)
    if after is not None:
        after(result, visibility)
    if visibility == "referee":
        dice.notice(f"{result.label}: rolled for the referee's eyes only.")
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/roll")
@router.post("/character/{character_id}/retainer/{retainer_id}/roll")
async def post_roll(request: Request, character_id: str, retainer_id: str | None = None,
                    kind: str = Form(...),
                    key: str = Form(""), modifier: int = Form(0), expr: str = Form(""),
                    visibility: str = Form("self"), weapon: str = Form("")):
    from aose.web.routes import character_strict, spec_and_game
    if kind not in (RETAINER_KINDS if retainer_id else KINDS):
        raise HTTPException(400, "Unknown roll.")
    spec, data = spec_and_game(request, character_id)
    strict = character_strict(request, character_id)
    # Attack rolls spend the loaded ammo (Strict Mode always; otherwise unless
    # the character keeps the permissive way, CharacterSpec.ammo_untracked).
    tracked = kind == "attack" and (strict or not spec.ammo_untracked)
    spent = []
    subject = spec.name
    if retainer_id is None:
        world = spec
        sheet = build_sheet(spec, data, strict=strict)
    else:
        from aose.engine.death import is_dead
        retainer = next((r for r in spec.retainers if r.id == retainer_id), None)
        if retainer is None:
            raise HTTPException(404, "No such retainer")
        if is_dead(retainer.spec, data):
            raise HTTPException(400, f"{retainer.spec.name} is dead.")
        name = retainer.spec.name
        subject = f"{name} ({spec.name}'s retainer)"
        world = retainer.spec
        sheet = None if kind == "loyalty" else build_sheet(
            retainer.spec, data, reveal=True, strict=strict, retainer=True)

    def make():
        if kind == "loyalty":
            return morale_rules.loyalty_check(
                retainer.loyalty, modifier, label=f"{name}: loyalty check")
        ammo = None
        if tracked:
            index, _, use = key.partition(":")
            try:
                ammo = ammo_rules.fire(world, attack_row(sheet, index, weapon), data,
                                       thrown=use == "thrown")
            except ammo_rules.OutOfAmmo as e:
                raise checks.CheckError(str(e)) from None
            spent.append(ammo is not None)
        return sheet_roll(kind, key, sheet, data, modifier, expr, weapon, ammo=ammo)

    def save_spent(result, visibility):
        if any(spent):
            save_character(character_id, spec, request.state.characters_dir)

    def record_turning(result, visibility):
        # Limits on turning the undead (PB p135): the encounter's attempts.
        # A roll for the referee alone is unknown to the roller, unless T or D.
        class_id, _, column = key.partition(":")
        known = visibility != "referee" or result.extra.get("automatic", False)
        turning = turning_engine.record_attempt(
            spec, class_id, column, result.success if known else None)
        if turning != spec.turning:
            spec.turning = turning
            save_character(character_id, spec, request.state.characters_dir)

    def initiative_to_encounter(result, campaign):
        # The referee's running encounter takes the roll as this PC's
        # initiative (or the party's, under group initiative).
        from aose.campaigns.encounters import EncounterService
        from aose.campaigns.service import CampaignError
        try:
            EncounterService(request.app.state.database, data).sheet_initiative(
                campaign["id"], character_id, result.total,
                side=not sheet.individual_initiative, name=spec.name)
        except CampaignError:
            pass                     # the roll stands; the encounter is the referee's to set

    return _deliver(request, character_id, subject, visibility, make,
                    after=record_turning if kind == "turn" else save_spent,
                    shared=initiative_to_encounter if kind == "initiative" and retainer_id is None
                    else None)


def _animal_roll(kind: str, key: str, card, data, ac_system: str, modifier: int,
                 expr: str) -> checks.CheckResult:
    """A roll from an animal's card (``companions_view.AnimalCard``): an
    attack (``key`` its index in ``attack_rolls``) at the card's THAC0 or
    attack bonus, that attack's damage, a save (``key`` the save) or morale."""
    name = card.name
    if kind == "dice":
        return checks.free_roll(expr)
    if kind == "morale":
        return morale_rules.morale_check(card.morale, modifier, label=f"{name}: morale")
    if kind == "save":
        if key not in card.saves:
            raise checks.CheckError("Unknown saving throw.")
        label = next((s.label for s in data.game.saves if s.key == key), key)
        return checks.saving_throw(f"{name}: save vs {label}", card.saves[key],
                                   data.game.rolls, modifier)
    try:
        if int(key) < 0:
            raise IndexError
        attack = card.attack_rolls[int(key)]
    except (ValueError, IndexError):
        raise checks.CheckError("That attack is not on its stat block.") from None
    if kind == "damage":
        return checks.damage_roll(f"{name}: {attack['name']} damage", attack["damage"], modifier)
    return checks.attack_roll(f"{name}: {attack['name']} attack", ac_system, card.thac0,
                              card.thac0, card.attack_bonus, data.game.rolls, modifier)


@router.post("/character/{character_id}/animal/{animal_id}/roll")
async def animal_roll(request: Request, character_id: str, animal_id: str,
                      kind: str = Form(...), key: str = Form(""), modifier: int = Form(0),
                      expr: str = Form(""), visibility: str = Form("self")):
    from aose.sheet.companions_view import companions_block
    from aose.web.routes import spec_and_game
    if kind not in ANIMAL_KINDS:
        raise HTTPException(400, "Unknown roll.")
    spec, data = spec_and_game(request, character_id)
    block = companions_block(spec, data)
    card = next((a for a in (block.animals if block else []) if a.instance_id == animal_id), None)
    if card is None:
        raise HTTPException(404, "No such animal")
    if card.hp_current <= 0 and kind != "dice":
        raise HTTPException(400, f"{card.name} is down.")
    subject = f"{card.name} ({spec.name}'s {card.bond_noun or 'animal'})"
    return _deliver(request, character_id, subject, visibility, lambda: _animal_roll(
        kind, key, card, data, spec.ruleset.ac_system, modifier, expr))


@router.post("/character/{character_id}/turning/reset")
async def post_turning_reset(request: Request, character_id: str):
    """New encounter: under Limits on turning the undead (PB p135) every class
    may turn again. Allowed with the rule off too, to clear a stale state."""
    from aose.web.routes import spec_and_game
    spec, _data = spec_and_game(request, character_id)
    if spec.turning is not None:
        spec.turning = None
        save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)
