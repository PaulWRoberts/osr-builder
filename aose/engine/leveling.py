"""Leveling-up engine: per-class XP grants, per-class advancement state, and the
level-up mutation that bumps a class and rolls fresh hit points.

XP is tracked separately per class (``ClassEntry.xp``).  When XP is awarded, the
total is split evenly between the classes (integer division) and each class's
*prime-requisite XP adjustment* is applied to its share before it lands on that
class's count — faithful to the AOSE Advanced Multiple Classes rule.  This also
wires the prime-requisite adjustment in for single-class characters, which the
builder previously ignored.

Under the Training optional rule (``RuleSet.training``, PB p91) a player
character whose XP reaches a class's next level must train before that class
can advance, and gains no XP at all until it has (see
:mod:`aose.engine.training`).

Level-up rules (max-HP-at-L1, re-roll 1s & 2s at L1) intentionally do NOT apply
at higher levels — those toggles are L1-only by name.
"""
from __future__ import annotations

import itertools
import math
import random
from typing import Optional

from pydantic import BaseModel

from aose.data.loader import GameData
from aose.engine.ability_mods import (
    ability_floor, adjustable_abilities, prime_requisite_xp_multiplier)
from aose.engine.dice import roll_hp
from aose.engine.features import all_modifiers, character_hp_best_of
from aose.engine.high_level import class_max_level, level_row
from aose.engine.innate import innate_abilities, level_counters_renewed
from aose.engine.sources import separate_race
from aose.models import CharacterSpec, ClassEntry
from aose.models.omit import OmitWhen


def prime_req_bonus_pct(cls, abilities: dict) -> int:
    """The class's prime-requisite XP *bonus* as a whole-percent integer.

    Multi-prime classes carry explicit ``xp_bonus_tiers`` (the per-class
    +5%/+10% rule, which varies — see ``XpBonusTier``): the bonus is the highest
    ``bonus_pct`` whose tier is satisfied, or 0 if none match (no low-score
    penalty for tiered classes — AOSE states only bonuses for them).

    Classes without tiers (single-prime, and any with no prime requisite) fall
    back to the standard single-ability XP table on the lowest prime score,
    which is the path that also carries the low-score penalty. Returns the
    bonus relative to 100% (e.g. +5 for the +5% band, −10 for the −10% band).
    """
    if not cls.prime_requisites:
        return 0
    if cls.xp_bonus_tiers:
        best = 0
        for tier in cls.xp_bonus_tiers:
            if any(all(abilities[ab] >= mn for ab, mn in req.items())
                   for req in tier.any_of):
                best = max(best, tier.bonus_pct)
        return best
    score = min(abilities[ab] for ab in cls.prime_requisites)
    return round((prime_requisite_xp_multiplier(score) - 1.0) * 100)


def best_prime_req_bonus_pct(cls, abilities: dict, rules) -> int:
    """The best prime-requisite XP bonus ``cls`` can reach from ``abilities``
    (post-racial) through the creation wizard's ability adjustments
    (``GameProfile.adjustment``, OSE PB p18): lower the lowerable scores 2
    for 1, none below the floor or the class's own requirement, and raise the
    prime requisites up to the cap. The wizard asks for a class before the
    adjustments, so this tells the player what the class could be."""
    if not cls.prime_requisites:
        return 0
    adj = adjustable_abilities([cls], rules)
    points = 0
    for ability in adj["lowerable"]:
        room = abilities[ability] - ability_floor(ability, [cls], rules.floor)
        points += max(0, room) // 2
    primes = sorted(adj["raisable"])
    best = prime_req_bonus_pct(cls, abilities)
    if not points:
        return best
    room = [range(0, max(0, min(points, rules.raise_cap - abilities[a])) + 1) for a in primes]
    for raises in itertools.product(*room):
        if sum(raises) > points:
            continue
        raised = dict(abilities)
        for ability, amount in zip(primes, raises):
            raised[ability] += amount
        best = max(best, prime_req_bonus_pct(cls, raised))
    return best


def xp_adjustment_pct(spec: CharacterSpec, data: GameData, cls) -> int:
    """The class's whole XP adjustment, in percent: the prime-requisite bonus
    plus every unconditional ``xp_bonus`` add modifier (a human's Spirited,
    +10%, DW p45: "in addition to" the prime bonus)."""
    extra = sum(m.value for m in all_modifiers(spec, data)
                if m.target == "xp_bonus" and m.op == "add" and m.condition is None)
    return prime_req_bonus_pct(cls, spec.abilities) + extra


def _xp_multiplier(spec: CharacterSpec, data: GameData, cls) -> float:
    """The class's XP multiplier (1.0 = no adjustment)."""
    return 1.0 + xp_adjustment_pct(spec, data, cls) / 100.0


def training_applies(spec: CharacterSpec) -> bool:
    """The Training rule binds this character: it is on (retainers are hired
    with it off: they never train) and the character has classes."""
    return spec.ruleset.training and spec.monster is None


def training_weeks_total(entry: ClassEntry) -> int:
    """Weeks the class's training takes: alone doubles the base time."""
    t = entry.training
    return 0 if t is None else (t.weeks if t.mentor else t.weeks * 2)


def training_complete(entry: ClassEntry) -> bool:
    return entry.training is not None and entry.training.weeks_done >= training_weeks_total(entry)


def _next_threshold(spec: CharacterSpec, data: GameData, entry: ClassEntry) -> int | None:
    """XP the class needs for its next level, or None at its (effective) max."""
    cls = data.classes[entry.class_id]
    nxt = entry.level + 1
    row = level_row(cls, nxt) if nxt <= _effective_max_level(spec, data, entry) else None
    return row.xp_required if row is not None else None


def awaiting_training(spec: CharacterSpec, data: GameData, entry: ClassEntry) -> bool:
    """The class has the XP for its next level but may not take it until it
    has trained (it may already be training)."""
    if not training_applies(spec):
        return False
    threshold = _next_threshold(spec, data, entry)
    return threshold is not None and entry.xp >= threshold


def xp_frozen(spec: CharacterSpec, data: GameData) -> bool:
    """Under the Training rule a character with any class awaiting training
    (or in it) gains no further XP until that class has levelled up."""
    return any(awaiting_training(spec, data, e) for e in spec.classes)


def grant_xp(spec: CharacterSpec, data: GameData, amount: int) -> None:
    """Award (or remove) XP, mutating ``spec`` in place.

    The amount is split evenly across the character's classes (integer
    division).  For awards (positive amount) each class's share is scaled by
    that class's prime-requisite multiplier before being added.  Removals
    (negative amount, a GM clawback) are split evenly without the multiplier.
    Each class's XP is clamped at zero — leveling down is not modelled.
    A monster (a normal-human retainer) banks the whole amount, unscaled.
    """
    if spec.monster is not None:
        spec.monster.xp = max(0, spec.monster.xp + amount)
        return
    training = training_applies(spec) and amount > 0
    if training and xp_frozen(spec, data):
        return      # the whole award is lost (PB p91)
    n = len(spec.classes)
    share = amount // n
    for entry in spec.classes:
        if share >= 0:
            mult = _xp_multiplier(spec, data, data.classes[entry.class_id])
            delta = math.floor(share * mult + 1e-9)
        else:
            delta = share
        new_xp = max(0, entry.xp + delta)
        if training:
            # XP beyond the next level's threshold is lost: the class must
            # train there before it can earn more.
            threshold = _next_threshold(spec, data, entry)
            if threshold is not None:
                new_xp = min(new_xp, max(threshold, entry.xp))
        entry.xp = new_xp


def _xp_level(spec: CharacterSpec, data: GameData, entry: ClassEntry, xp: int) -> int:
    """The highest level the class can reach whose XP threshold ``xp`` meets
    (past 14th under High-level play, by ``high_level.level_row``)."""
    cls = data.classes[entry.class_id]
    level = 1
    for lvl in range(2, _effective_max_level(spec, data, entry) + 1):
        row = level_row(cls, lvl)
        if row is None or row.xp_required > xp:
            break
        level = lvl
    return level


def xp_level(spec: CharacterSpec, data: GameData, entry: ClassEntry, xp: int) -> int:
    """The level ``xp`` qualifies ``entry``'s class for (an award's breakdown)."""
    return _xp_level(spec, data, entry, xp)


def cap_session_xp(spec: CharacterSpec, data: GameData, start: CharacterSpec) -> int:
    """Maximum XP in one session (Player's Book p91): a character cannot
    advance more than one level in a session.  ``start`` is the character as
    the session began; any class XP that would reach two levels above its
    level then is lost, leaving it 1 XP short of that level.  The level is the
    higher of the recorded level and the one its session-start XP already
    reaches (a level-up not yet confirmed).  Clamps ``spec`` in place and
    returns the XP lost.  A monster NPC has no levels and is never capped.

    Under the Training rule this cap does not apply: training takes
    precedence (``grant_xp`` already stops each class at its next level's
    threshold and freezes XP until it has trained)."""
    if spec.monster is not None or training_applies(spec):
        return 0
    started = {e.class_id: e for e in start.classes}
    lost = 0
    for entry in spec.classes:
        cls = data.classes[entry.class_id]
        before = started.get(entry.class_id, entry)
        level = max(before.level, _xp_level(start, data, before, before.xp))
        ceiling = (level_row(cls, level + 2)
                   if level + 2 <= _effective_max_level(spec, data, entry) else None)
        if ceiling is None:
            continue
        cap = max(ceiling.xp_required - 1, before.xp)
        if entry.xp > cap:
            lost += entry.xp - cap
            entry.xp = cap
    return lost


def _effective_max_level(spec: CharacterSpec, data: GameData, entry: ClassEntry) -> int:
    cls = data.classes[entry.class_id]
    eff = class_max_level(cls, spec.ruleset.high_level_play)
    # Lifting demihuman restrictions applies only to a character who chose
    # race and class separately, never to a demihuman class.
    if not (spec.ruleset.lift_demihuman_restrictions and separate_race(spec)):
        race = data.races[spec.race_id]
        race_cap = race.class_level_caps.get(entry.class_id)
        if race_cap is not None:
            eff = min(eff, race_cap)
    return eff


class TrainingProgress(BaseModel):
    """A class's training, as the sheet shows it."""
    mentor: bool
    mentor_name: str
    weeks: int                  # base weeks (rolled or the referee's call)
    weeks_total: int            # doubled when training alone
    weeks_done: int
    week_cost_gp: int | float   # the price of the next week (an int while whole gp)
    gp_paid: int | float
    complete: bool


class ClassAdvancement(OmitWhen):
    omit_when = {"training_rates": None}

    class_id: str
    name: str
    current_level: int
    next_level: int | None
    next_threshold: int | None  # XP the class needs for its next level
    current_threshold: int      # XP floor of the current level (0 for L1)
    current_xp: int             # the class's own XP count
    can_level: bool
    at_max: bool
    xp_bonus_pct: int           # XP adjustment actually applied: prime + xp_bonus (+5/+10/…)
    # Training rule (PB p91): the class has the XP but must train first.
    training_required: bool = False
    training: TrainingProgress | None = None
    # A week's training at the current Level in gp, with a mentor and alone
    # (GameProfile.training); only while training is required. Omitted while None.
    training_rates: dict[str, int | float] | None = None



def class_advancement(spec: CharacterSpec, data: GameData,
                      entry: ClassEntry) -> ClassAdvancement:
    cls = data.classes[entry.class_id]
    next_level = entry.level + 1
    eff_max = _effective_max_level(spec, data, entry)
    current = entry.xp
    current_level_data = level_row(cls, entry.level)
    current_threshold = current_level_data.xp_required if current_level_data else 0
    xp_bonus_pct = xp_adjustment_pct(spec, data, cls)

    next_row = level_row(cls, next_level) if next_level <= eff_max else None
    if next_row is None:
        return ClassAdvancement(
            class_id=entry.class_id,
            name=cls.name,
            current_level=entry.level,
            next_level=None,
            next_threshold=None,
            current_threshold=current_threshold,
            current_xp=current,
            can_level=False,
            at_max=True,
            xp_bonus_pct=xp_bonus_pct,
        )

    threshold = next_row.xp_required
    required = awaiting_training(spec, data, entry)
    progress = None
    from aose.engine.detail import gp_value
    from aose.engine.training import week_cost_cp, week_rates_cp
    if required and entry.training is not None:
        t = entry.training
        progress = TrainingProgress(
            mentor=t.mentor, mentor_name=t.mentor_name, weeks=t.weeks,
            weeks_total=training_weeks_total(entry), weeks_done=t.weeks_done,
            week_cost_gp=gp_value(week_cost_cp(entry, data)), gp_paid=gp_value(t.cp_paid),
            complete=training_complete(entry))
    # Only while the class awaits training (the training modal's figures):
    # a sheet under the rule but not yet at its threshold keeps its old dump.
    rates = ({k: gp_value(v) for k, v in week_rates_cp(entry.level, data).items()}
             if required else None)
    return ClassAdvancement(
        class_id=entry.class_id,
        name=cls.name,
        current_level=entry.level,
        next_level=next_level,
        next_threshold=threshold,
        current_threshold=current_threshold,
        current_xp=current,
        can_level=current >= threshold and (not required or training_complete(entry)),
        at_max=False,
        xp_bonus_pct=xp_bonus_pct,
        training_required=required,
        training=progress,
        training_rates=rates,
    )


def _require_can_level(advancement: ClassAdvancement) -> None:
    if advancement.can_level:
        return
    if advancement.training_required:
        raise ValueError(f"{advancement.name} must finish training before reaching "
                         f"L{advancement.next_level}.")
    raise ValueError(
        f"Need {advancement.next_threshold} XP for {advancement.name} L"
        f"{advancement.next_level}, have {advancement.current_xp}"
    )


def all_advancement(spec: CharacterSpec, data: GameData) -> list[ClassAdvancement]:
    """One advancement row per class entry on the spec, preserving order."""
    return [class_advancement(spec, data, e) for e in spec.classes]


def cancel_pending_level_up(spec: CharacterSpec, class_id: str, *,
                            strict: bool = False) -> None:
    """Idempotently clear any pending level-up HP roll for ``class_id``.

    ``strict`` (the character's campaign is in Strict Mode, decided by the
    caller): a rolled hit die is locked, so cancelling would only open the way
    to a re-roll. Raises ``ValueError`` instead of discarding it; with nothing
    pending there is nothing to protect and the call is a no-op."""
    if strict and class_id in spec.pending_level_up:
        raise ValueError("Hit points are already rolled and locked (Strict Mode): "
                         "confirm the level-up.")
    spec.pending_level_up.pop(class_id, None)
    spec.pending_level_up_dice.pop(class_id, None)


def roll_pending_hp(spec: CharacterSpec, data: GameData, class_id: str,
                    rng: Optional[random.Random] = None, *, strict: bool = False) -> int:
    """Roll the new level's hit die and store the result in
    ``spec.pending_level_up[class_id]``.

    Does NOT advance the class or touch ``hp_rolls`` — call
    :func:`confirm_level_up` to commit.  Raises ``ValueError`` if the class is
    missing, at max, short on XP, at/beyond name level (no die rolled), or if
    ``strict`` (the character's campaign is in Strict Mode, decided by the
    caller) locks an existing pending roll.  Returns the rolled HP.

    A race feature that rolls hit points several times and keeps the best
    (Blessed: :func:`~aose.engine.features.character_hp_best_of`) rolls that
    many dice, keeps the highest, and records them all in
    ``spec.pending_level_up_dice``.
    """
    entry = next((e for e in spec.classes if e.class_id == class_id), None)
    if entry is None:
        raise ValueError(f"Character has no class {class_id!r}")

    advancement = class_advancement(spec, data, entry)
    if advancement.at_max:
        raise ValueError(f"{advancement.name} is already at maximum level")
    _require_can_level(advancement)

    cls = data.classes[class_id]
    if entry.level >= cls.name_level:
        raise ValueError(
            f"{advancement.name} L{advancement.next_level} is at or beyond name "
            f"level — no Hit Die rolled; confirm directly."
        )

    if strict and class_id in spec.pending_level_up:
        raise ValueError("Hit points are already rolled and locked.")

    sets, _name = character_hp_best_of(spec, data)
    dice = [roll_hp(cls.rolled_hit_die(spec.ruleset), rng=rng) for _ in range(sets)]
    new_hp = max(dice)
    spec.pending_level_up[class_id] = new_hp
    if sets > 1:
        spec.pending_level_up_dice[class_id] = dice
    else:
        spec.pending_level_up_dice.pop(class_id, None)
    return new_hp


def confirm_level_up(spec: CharacterSpec, data: GameData, class_id: str) -> int:
    """Commit a level-up.

    Sub-name-level: requires a pending HP roll in ``spec.pending_level_up``;
    appends it to ``entry.hp_rolls``, clears the pending entry, bumps
    ``entry.level``.  Returns the HP gained. Once-per-Level innate uses whose
    Level rose come back.

    At/beyond name level: no Hit Die is rolled, so a pending roll is neither
    needed nor consumed; bumps ``entry.level`` and returns 0.  (The flat
    ``hp_after_name_level`` is applied by ``hp.py``.)

    Raises ``ValueError`` if the class is missing, at max, short on XP, or if a
    pending roll is required but absent.
    """
    entry = next((e for e in spec.classes if e.class_id == class_id), None)
    if entry is None:
        raise ValueError(f"Character has no class {class_id!r}")

    advancement = class_advancement(spec, data, entry)
    if advancement.at_max:
        raise ValueError(f"{advancement.name} is already at maximum level")
    _require_can_level(advancement)

    cls = data.classes[class_id]
    if entry.level >= cls.name_level:
        before = innate_abilities(spec, data)
        entry.level += 1
        entry.training = None
        spec.innate_uses = level_counters_renewed(before, spec, data)
        return 0

    if class_id not in spec.pending_level_up:
        raise ValueError(
            f"No pending HP roll for {advancement.name} — roll before confirming."
        )
    before = innate_abilities(spec, data)
    gained = spec.pending_level_up.pop(class_id)
    spec.pending_level_up_dice.pop(class_id, None)
    entry.hp_rolls.append(gained)
    entry.level += 1
    entry.training = None
    spec.innate_uses = level_counters_renewed(before, spec, data)
    return gained


def level_up(spec: CharacterSpec, data: GameData, class_id: str,
             rng: Optional[random.Random] = None, *, strict: bool = False) -> int:
    """Advance the named class by one level in one shot.

    Convenience wrapper around :func:`roll_pending_hp` and
    :func:`confirm_level_up` for callers that don't need the interactive
    Roll → Confirm split (tests, scripts, legacy route).  Sub-name-level:
    rolls a fresh hit die, applies it, returns the new roll.  At/beyond name
    level: bumps the level only, returns 0.
    """
    entry = next((e for e in spec.classes if e.class_id == class_id), None)
    if entry is None:
        raise ValueError(f"Character has no class {class_id!r}")
    cls = data.classes[class_id]
    if entry.level >= cls.name_level:
        return confirm_level_up(spec, data, class_id)
    # ``strict``: a locked pending roll may not be replaced by this shortcut.
    rolled = roll_pending_hp(spec, data, class_id, rng=rng, strict=strict)
    confirm_level_up(spec, data, class_id)
    return rolled
