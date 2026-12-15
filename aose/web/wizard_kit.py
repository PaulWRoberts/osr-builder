"""The equipment step's kit-or-buy choice and the starting kit's draft state.

With the ``quick_equipment`` rule on (CC2 p16) and a defined kit for the
character's first class (``quick_equipment.class_kit``: the class's own kit or
a row in the pack's ``quick_equipment.yaml``, never the heuristic), the player
chooses: buy (roll 3d6 x 10 gp and shop), or roll the kit part by part. The
pack's ``default_method`` is preselected until the player chooses. With the
``buy_equipment`` rule off (DW p19 makes buying optional) the kit is the only
method; a class with no kit still buys, whatever that rule says.

Draft keys (drafts are free JSON, so an older build ignores them):

* ``draft["gear_method"]``: "kit" or "buy"; absent means the pack's
  ``default_method`` (OSE: buy). It is never part
  of ``draft["ruleset"]``, which a campaign draft must keep equal to the GM's.
* ``draft["kit"] = {"parts": {key: PartResult dump}, "applied": bool}``. A part
  key carries its scope and class or race id (``class.fighter.armour``), so a
  class change orphans only the class parts; they are pruned on the next write.
  Apply also records ``class_id`` and ``race_id``: an applied kit stays through
  a class change, and its parts are those it was rolled for.

Strict Mode is passed in (the wizard reads it live) and never stored. The
choice locks under Strict once gold or any kit part is on the draft, mirroring
the wizard's starting-gold lock. Engine and models only: this module never
imports ``aose.web.wizard``.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import HTTPException

from aose.engine import quick_equipment as qe
from aose.engine.quick_equipment import KitError, KitPart, KitPick, PartResult, QuickKit
from aose.models import RuleSet
from aose.models.kit import ChooseStep, GoldStep, ItemsStep, KitGrant, NoteStep, RollStep

# The equipment step's draft keys: a switch of method clears them all.
EQUIPMENT_KEYS = ("gold", "gold_locked", "change", "stowed_coins", "items", "containers",
                  "magic_items", "animals", "vehicles", "other_possessions", "kit",
                  "shop_receipt")

BUY_OPTION = {"id": "buy", "name": "Buy equipment", "hint": "Roll 3d6 × 10 gp and shop"}
KIT_HINT = "Roll a starting kit, part by part"


def _ruleset(draft: dict[str, Any]) -> RuleSet:
    return RuleSet(**draft.get("ruleset", {}))


# ── The choice ──────────────────────────────────────────────────────────────

def gear_offered(ruleset: RuleSet, data, class_ids: list[str]) -> bool:
    """Whether the player may choose the kit: the rule is on and the first
    class has a defined kit."""
    return bool(ruleset.quick_equipment and class_ids
                and qe.class_kit(data, class_ids[0]) is not None)


def gear_methods(ruleset: RuleSet, data, class_ids: list[str]) -> list[str]:
    """The methods offered: buying (unless the ``buy_equipment`` rule is off
    and the kit is offered), and the kit (while :func:`gear_offered`)."""
    if not gear_offered(ruleset, data, class_ids):
        return ["buy"]
    return ["buy", "kit"] if ruleset.buy_equipment else ["kit"]


def method_under(ruleset: RuleSet, draft: dict[str, Any], data,
                 class_ids: list[str]) -> Literal["kit", "buy"]:
    """The method in force under ``ruleset``: the only one offered, else the
    player's choice, else the pack's ``default_method``."""
    methods = gear_methods(ruleset, data, class_ids)
    if len(methods) == 1:
        return methods[0]
    chosen = draft.get("gear_method")
    return chosen if chosen in methods else data.quick_equipment.default_method


def gear_method(draft: dict[str, Any], data, class_ids: list[str]) -> Literal["kit", "buy"]:
    """The method in force under the draft's own rules (see :func:`method_under`)."""
    return method_under(_ruleset(draft), draft, data, class_ids)


def gear_rolled(draft: dict[str, Any]) -> bool:
    """Gold is rolled (3d6 x 10, or an applied kit's) or a kit part is stored."""
    return "gold" in draft or bool((draft.get("kit") or {}).get("parts"))


def gear_view(draft: dict[str, Any], data, class_ids: list[str], *, strict: bool) -> dict | None:
    """The choice for the equipment step's payload; None when it isn't offered."""
    ruleset = _ruleset(draft)
    if not gear_offered(ruleset, data, class_ids):
        return None
    kit = data.quick_equipment
    methods = gear_methods(ruleset, data, class_ids)
    chosen = "gear_method" in draft
    rolled = gear_rolled(draft)
    options = [dict(BUY_OPTION),
               {"id": "kit", "name": kit.name, "page": kit.page, "hint": KIT_HINT}]
    return {
        "method": gear_method(draft, data, class_ids),
        "chosen": chosen,
        # Strict asks for an explicit choice only between two methods, and
        # only where buying would otherwise be assumed: a pack that
        # preselects the kit (DW p19) has made the standard choice already.
        "must_choose": (strict and len(methods) > 1 and kit.default_method == "buy"
                        and not chosen and not rolled),
        "locked": strict and rolled,
        # Buying equipment is in play (DW p19: the optional rule). Off, the
        # kit is the only way to gear up and there is no shop at creation.
        "buying": ruleset.buy_equipment,
        # Only the methods offered: with one, the control shows its label alone.
        "options": [o for o in options if o["id"] in methods],
    }


def set_gear_method(draft: dict[str, Any], data, class_ids: list[str], method: str,
                    *, strict: bool) -> None:
    """Store the player's choice. A change of method clears the equipment step."""
    if not gear_offered(_ruleset(draft), data, class_ids):
        raise HTTPException(400, "Quick equipment isn't offered for this character.")
    if method not in ("kit", "buy"):
        raise HTTPException(400, "Choose quick equipment or buying.")
    if method not in gear_methods(_ruleset(draft), data, class_ids):
        raise HTTPException(400, "Buying equipment isn't used for this character.")
    if method != gear_method(draft, data, class_ids):
        if strict and gear_rolled(draft):
            raise HTTPException(400, "The choice of starting equipment is locked in Strict Mode "
                                     "once you have rolled gold or started the kit.")
        for key in EQUIPMENT_KEYS:
            draft.pop(key, None)
    draft["gear_method"] = method


# ── The kit's draft state ───────────────────────────────────────────────────

def draft_parts(draft: dict[str, Any], data, class_ids: list[str]) -> list[KitPart]:
    """The kit's parts for the draft's first class and its race; once applied,
    for the class and race it was applied with (a class change keeps the gear)."""
    kit = draft.get("kit") or {}
    if kit.get("applied") and "class_id" in kit:
        return qe.kit_parts(data, kit["class_id"], kit.get("race_id"))
    return qe.kit_parts(data, class_ids[0] if class_ids else None, draft.get("race_id"))


def kit_applied(draft: dict[str, Any]) -> bool:
    return bool((draft.get("kit") or {}).get("applied"))


def _stored(draft: dict[str, Any], key: str) -> PartResult | None:
    raw = ((draft.get("kit") or {}).get("parts") or {}).get(key)
    return PartResult.model_validate(raw) if raw is not None else None


def _prune(draft: dict[str, Any], parts: list[KitPart]) -> dict[str, Any]:
    """The draft's kit, with stored parts not in ``parts`` dropped."""
    kit = draft.setdefault("kit", {})
    keys = {p.key for p in parts}
    kit["parts"] = {k: v for k, v in (kit.get("parts") or {}).items() if k in keys}
    kit.setdefault("applied", False)
    return kit


def _store(draft: dict[str, Any], parts: list[KitPart], key: str, result: PartResult) -> None:
    _prune(draft, parts)["parts"][key] = result.model_dump()


def _find(parts: list[KitPart], key: str) -> KitPart:
    part = next((p for p in parts if p.key == key), None)
    if part is None:
        raise HTTPException(400, "No such part of the kit.")
    return part


def _refuse_applied(draft: dict[str, Any]) -> None:
    if kit_applied(draft):
        raise HTTPException(400, "The kit is already applied.")


def _grant_label(grant: KitGrant, data) -> str:
    """An item's name, its material and its count ("Torch ×1d6", "Iron spike ×12").
    A count of whole bundles is shown in bundles where the name already gives
    the bundle: "Iron Spikes (12)" for 12 spikes, "Torches (3) ×2" for 6 (OSE's
    "Iron Spike" names no bundle, so 12 of them stay "Iron Spike ×12")."""
    item = data.items.get(grant.item_id)
    label = item.name if item is not None else grant.item_id
    if grant.material:
        material = data.materials.get(grant.material)
        label += f" ({material.name if material is not None else grant.material})"
    n = grant.n
    bundle = getattr(item, "bundle_count", 1) or 1
    if isinstance(n, int) and bundle > 1 and n % bundle == 0 and str(bundle) in label:
        n //= bundle
    if isinstance(n, str) or n > 1:
        label += f" ×{n}"
    return label


def _row_label(part: KitPart, row: int, data) -> str:
    """A table row: its text, else its grants (shields left out where the step
    ignores them). Grants are shown as the part's race receives them, so a row
    with a substitute for it ("shortbow for Small characters") names its
    grants rather than its printed text."""
    entry = part.tables[part.step.table].rows[row - 1]
    grants = [qe.resolve_grant(g, part.race) for g in entry.grants]
    swapped = any(g.item_id != r.item_id for g, r in zip(entry.grants, grants))
    if entry.text and not swapped:
        return entry.text
    skip_shields = isinstance(part.step, RollStep) and part.step.ignore_shields
    return ", ".join(_grant_label(g, data) for g in grants
                     if not (skip_shields and g.shield is not None))


def _hint(part: KitPart, data) -> str:
    """What a part rolls or offers: "1d4+2", "1d12 ×2", "3d6 gp", "pick 1 from …"."""
    step = part.step
    if isinstance(step, ItemsStep):
        return ", ".join(_grant_label(qe.resolve_grant(g, part.race), data) for g in step.items)
    if isinstance(step, GoldStep):
        return f"{step.dice} gp"
    if isinstance(step, RollStep):
        die = step.die or part.tables[step.table].dice()
        if step.modifier:
            die += f"{step.modifier:+d}"
        return die + (f" ×{step.rolls}" if step.rolls > 1 else "")
    if isinstance(step, ChooseStep):
        name = part.tables[step.table].name or qe.part_name(part)
        return f"{'up to' if step.up_to else 'pick'} {step.picks} from {name}"
    if isinstance(step, NoteStep):
        return step.die or part.tables[step.table].dice()
    return ""


def _part_view(part: KitPart, result: PartResult | None, data, *, strict: bool,
               applied: bool) -> dict:
    step = part.step
    table_id = getattr(step, "table", None)
    table = part.tables.get(table_id) if table_id is not None else None
    needs = qe.needs_roll(part)
    choose = isinstance(step, ChooseStep)
    # A part that needs no roll shows what it gives (fixed counts, no dice).
    shown = result if result is not None or needs else qe.roll_part(part, data)
    picks = result.picks if result is not None else []
    rolled = bool(picks) if choose else (result is not None or not needs)
    # Strict locks a rolled part; a choose part locks pick by pick instead, so
    # a player may still roll or choose its remaining picks.
    locked = applied or (strict and needs and result is not None and not choose)
    can_roll = needs and not locked and (not choose or len(picks) < step.picks)

    def pick_view(pick: KitPick) -> dict:
        return {"label": _row_label(part, pick.row, data), "rolled": pick.rolled,
                "locked": applied or (strict and pick.rolled)}

    return {
        "key": part.key,
        "name": qe.part_name(part),
        "page": step.page or (table.page if table is not None else None),
        "kind": step.step,
        "hint": _hint(part, data),
        "rolled": rolled,
        "done": qe.part_complete(part, result),
        "locked": locked,
        "can_roll": can_roll,
        "lines": [_grant_label(g, data) for g in shown.grants] if shown is not None else [],
        "gold": shown.gold if shown is not None else 0,
        "number": shown.number if shown is not None else None,
        "text": shown.text if shown is not None else "",
        "picks": [pick_view(p) for p in picks],   # table rows: roll and choose parts only
        "max_picks": step.picks if choose else None,
        "up_to": step.up_to if choose else False,
        "options": ([{"row": i, "label": _row_label(part, i, data)}
                     for i in range(1, len(table.rows) + 1)] if choose else []),
    }


def kit_view(draft: dict[str, Any], data, parts: list[KitPart], *, strict: bool) -> dict:
    """The kit panel's payload: the pack's kit and each part's state."""
    kit = data.quick_equipment
    applied = kit_applied(draft)
    views = [_part_view(p, _stored(draft, p.key), data, strict=strict, applied=applied)
             for p in parts]
    return {
        "name": kit.name,
        "page": kit.page,
        "applied": applied,
        "ready": not applied and all(v["done"] for v in views),
        "parts": views,
    }


# ── Rolling, picking and noting ─────────────────────────────────────────────

def kit_roll(draft: dict[str, Any], data, parts: list[KitPart], key: str, *, strict: bool,
             ruleset: RuleSet) -> None:
    """Roll a part (a choose part rolls one more pick). Free to re-roll before
    Apply, except under Strict."""
    part = _find(parts, key)
    _refuse_applied(draft)
    if not qe.needs_roll(part):
        raise HTTPException(400, f"{qe.part_name(part)} needs no roll.")
    prior = _stored(draft, key)
    if (strict and prior is not None and qe.needs_roll(part)
            and not isinstance(part.step, ChooseStep)):
        raise HTTPException(400, f"{qe.part_name(part)} is already rolled and locked in Strict Mode.")
    try:
        result = qe.roll_part(part, data, ruleset=ruleset, prior=prior)
    except KitError as e:
        raise HTTPException(400, str(e))
    _store(draft, parts, key, result)


def kit_choose(draft: dict[str, Any], parts: list[KitPart], key: str, row: int) -> None:
    """The player's own pick of a row on a choose part."""
    part = _find(parts, key)
    _refuse_applied(draft)
    try:
        result = qe.choose_row(part, _stored(draft, key), row)
    except KitError as e:
        raise HTTPException(400, str(e))
    _store(draft, parts, key, result)


def kit_unpick(draft: dict[str, Any], parts: list[KitPart], key: str, index: int, *,
               strict: bool, data=None) -> None:
    """Drop one pick of a choose part. Under Strict a rolled pick stays.
    ``data`` names the pick in that refusal (else the row's text or its number)."""
    part = _find(parts, key)
    _refuse_applied(draft)
    if not isinstance(part.step, ChooseStep):
        raise HTTPException(400, f"{qe.part_name(part)} is not a choice.")
    prior = _stored(draft, key)
    if strict and prior is not None and 0 <= index < len(prior.picks) and prior.picks[index].rolled:
        row = prior.picks[index].row
        label = (_row_label(part, row, data) if data is not None
                 else part.tables[part.step.table].rows[row - 1].text or f"Row {row}")
        raise HTTPException(400, f"{label} was rolled and is locked in Strict Mode.")
    try:
        result = qe.drop_pick(part, prior, index)
    except KitError as e:
        raise HTTPException(400, str(e))
    _store(draft, parts, key, result)


def kit_note(draft: dict[str, Any], parts: list[KitPart], key: str, text: str) -> None:
    """The player's text for a rolled note part (a trinket)."""
    part = _find(parts, key)
    _refuse_applied(draft)
    if not isinstance(part.step, NoteStep):
        raise HTTPException(400, f"{qe.part_name(part)} takes no note.")
    try:
        result = qe.set_note(part, _stored(draft, key), text)
    except KitError as e:
        raise HTTPException(400, str(e))
    _store(draft, parts, key, result)


def kit_assemble(draft: dict[str, Any], data, parts: list[KitPart]) -> QuickKit:
    """The kit from its parts: each part's stored result, a part that needs no
    roll rolled now, an "up to" pick with nothing picked empty. A part with
    none of these (or a choice still short of its picks) refuses."""
    results: list[PartResult] = []
    missing: list[str] = []
    for part in parts:
        stored = _stored(draft, part.key)
        if stored is not None and qe.part_complete(part, stored):
            results.append(stored)
        elif stored is None and not qe.needs_roll(part):
            results.append(qe.roll_part(part, data))
        elif stored is None and isinstance(part.step, ChooseStep) and part.step.up_to:
            results.append(PartResult())
        else:
            missing.append(qe.part_name(part))
    if missing:
        raise HTTPException(400, f"Roll every part of the kit first: {', '.join(missing)}.")
    return qe.assemble(results, data)


def mark_applied(draft: dict[str, Any], parts: list[KitPart], class_ids: list[str]) -> None:
    """The kit is on the character: prune orphaned parts, record the class and
    race it was rolled for, and lock it."""
    kit = _prune(draft, parts)
    kit["applied"] = True
    kit["class_id"] = class_ids[0] if class_ids else None
    kit["race_id"] = draft.get("race_id")
