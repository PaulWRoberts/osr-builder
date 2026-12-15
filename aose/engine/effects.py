"""Spell dice and active effects (spells, conditions, custom buffs).

- **Spell dice.** A spell's ``rolls`` (``SpellRoll``) resolve at a caster
  level to plain dice (:func:`roll_expr`): Fire Ball's "1d6 per level" is
  ``5d6`` at level 5. A spell's ``duration`` text is parsed, not authored
  (:func:`parse_duration`): "1d6 turns +1 per level" rolls 1d6 and adds the
  level. Instant, permanent, concentration and other unparsed durations give
  None: the effect lasts until removed.
- **Active effects.** Applying a spell's ``effects``, a catalogued
  ``Condition`` or a custom effect puts an ``ActiveEffect`` on the character
  (``CharacterSpec.active_effects``). Its resolved modifiers fold into
  ``magic.active_modifiers`` (``magic.effect_modifiers``), so AC, attacks,
  saves, skills and ability scores all change, with the effect's name as the
  breakdown line. Temporary hit points sit on the effect (``bonus_hp_left``)
  and are spent after a feature state's (``states.absorb_damage``).
- **Time.** Durations are counted in rounds (:data:`ROUNDS`; a round is 10
  seconds and a turn 10 minutes, PB p228, DPB p150). :func:`advance` runs
  every effect down and drops what ran out; it is the hook the turn clock and
  a night's rest call.

No engine code names a spell, condition or game id: it is all data.
"""
from __future__ import annotations

import random
import re
import uuid
from dataclasses import dataclass

from aose.data.loader import GameData
from aose.models import ActiveEffect, CharacterSpec, Modifier, Spell, SpellRoll
from aose.models.effect import DICE_RE

from . import dice
from .features import _band_lookup, resolve_value
from .magic import effective_abilities

# Rounds in each unit of time (PB p228: a round is 10 seconds, a turn 10
# minutes; DPB p150 is the same).
ROUNDS = {"rounds": 1, "minutes": 6, "turns": 60, "hours": 360, "days": 8640}
_DURATION = re.compile(
    r"(?P<n>\d+)?(?:d(?P<s>\d+))?(?:\s*\+\s*(?P<k>\d+))?\s+"
    r"(?P<unit>round|minute|turn|hour|day)s?"
    r"(?P<per>\s+per\s+(?:(?P<pl>\d+)\s+)?levels?)?"
    r"(?:\s*\+\s*(?P<b>\d+)\s*(?:(?:round|minute|turn|hour|day)s?\s+)?per\s+level)?",
    re.IGNORECASE)


class EffectError(ValueError):
    pass


@dataclass(frozen=True)
class DurationRoll:
    """A parsed spell duration: ``count`` (or ``count``d``sides``) + ``flat``
    units, the base multiplied by level // ``per_levels`` when per-level, plus
    ``bonus_per_level`` × level. ``up_to``: concentration or "up to" — the
    caster may end it sooner."""
    count: int
    sides: int | None
    flat: int
    unit: str
    per_levels: int | None
    bonus_per_level: int
    up_to: bool

    def expr(self, level: int) -> str:
        """The duration at ``level`` in words: "5 turns", "1d6+3 turns"."""
        count, flat = self._at(level)
        unit = self.unit if (self.sides or count + flat != 1) else self.unit[:-1]
        body = f"{count}d{self.sides}{flat:+d}" if self.sides and flat else (
            f"{count}d{self.sides}" if self.sides else f"{count + flat}")
        return f"{'up to ' if self.up_to else ''}{body} {unit}"

    def _at(self, level: int) -> tuple[int, int]:
        count = self.count
        if self.per_levels:
            count *= max(1, level // self.per_levels)
        return count, self.flat + self.bonus_per_level * level

    def roll(self, level: int, rng: random.Random | None = None) -> int:
        """The duration in rounds, rolling any dice into the tray."""
        count, flat = self._at(level)
        if self.sides:
            amount = dice.roll(f"{count}d{self.sides}", rng) + flat
        else:
            amount = count + flat
        return max(1, amount) * ROUNDS[self.unit]


def parse_duration(text: str | None) -> DurationRoll | None:
    """The first timed clause of a spell's ``duration``: "6 turns", "1 round
    per level", "1 Round per 2 Levels", "1d6 turns +1 per level", "1d4+1
    rounds", "Concentration (up to 6 rounds)". Instant, permanent, special
    and the like give None."""
    if not text:
        return None
    m = next((m for m in _DURATION.finditer(text) if m.group("n") or m.group("s")), None)
    if m is None:
        return None
    unit = m.group("unit").lower() + "s"
    lower = text.lower()
    return DurationRoll(
        count=int(m.group("n") or 1),
        sides=int(m.group("s")) if m.group("s") else None,
        flat=int(m.group("k") or 0),
        unit=unit,
        per_levels=int(m.group("pl") or 1) if m.group("per") else None,
        bonus_per_level=int(m.group("b") or 0),
        up_to="up to" in lower or "concentration" in lower,
    )


def describe_rounds(rounds: int | None) -> str:
    """Time left in the largest whole unit: "6 turns", "3 rounds"."""
    if rounds is None:
        return "until removed"
    for unit in ("days", "hours", "turns"):
        size = ROUNDS[unit]
        # Dungeon time reads in turns: hours only past two of them.
        if unit == "hours" and rounds <= 2 * size:
            continue
        if rounds >= size and rounds % size == 0:
            n = rounds // size
            return f"{n} {unit if n != 1 else unit[:-1]}"
    if rounds >= ROUNDS["turns"]:
        turns, rest = divmod(rounds, ROUNDS["turns"])
        return f"{turns} turn{'s' if turns != 1 else ''} {rest} round{'s' if rest != 1 else ''}"
    return f"{rounds} round{'s' if rounds != 1 else ''}"


# --- spell dice --------------------------------------------------------------

def roll_expr(roll: SpellRoll, level: int) -> str:
    """``roll`` at caster ``level`` as plain dice: "5d6", "1d8+3"."""
    m = DICE_RE.match(roll.dice)
    if m.group(4) is not None:                      # a plain number
        return str(int(m.group(4)) + roll.bonus_per_level * level)
    count, sides, flat = int(m.group(1) or 1), int(m.group(2)), int(m.group(3) or 0)
    if roll.count_by_level:
        count = _band_lookup(roll.count_by_level, level) or count
    elif roll.per_levels:
        count *= max(1, level // roll.per_levels)
    if roll.max_dice:
        count = min(count, roll.max_dice)
    flat += roll.bonus_per_level * level
    return f"{count}d{sides}" + (f"{flat:+d}" if flat else "")


def roll_label(roll: SpellRoll, expr: str) -> str:
    return f"{expr} {roll.unit}" if roll.kind == "duration" and roll.unit else expr


# --- active effects ------------------------------------------------------------

def _new_id() -> str:
    return uuid.uuid4().hex[:8]


def _replace(spec: CharacterSpec, effect: ActiveEffect) -> ActiveEffect:
    """Put ``effect`` on, replacing one from the same source (the same spell
    or condition doesn't stack with itself)."""
    keep = [e for e in spec.active_effects
            if e.source != effect.source or effect.source == "custom"]
    spec.active_effects = [*keep, effect]
    return effect


def spell_effect_name(spell: Spell, reversed: bool) -> str:
    return (spell.reverse_name or spell.name) if reversed else spell.name


def has_effect(spell: Spell, reversed: bool = False) -> bool:
    return any(e.reversed == reversed for e in spell.effects)


def effect_choices(spell: Spell) -> list[tuple[int, str, bool]]:
    """The separately applicable effects of ``spell``: (index, name,
    reversed). A spell whose effects are named (Emotion's Hate and Rage)
    offers each; otherwise one choice per form (normal, reversed)."""
    out: list[tuple[int, str, bool]] = []
    seen: set[bool] = set()
    for i, e in enumerate(spell.effects):
        if e.name:
            out.append((i, e.name, e.reversed))
        elif e.reversed not in seen:
            seen.add(e.reversed)
            out.append((-1, spell_effect_name(spell, e.reversed), e.reversed))
    return out


def apply_spell(spec: CharacterSpec, data: GameData, spell_id: str, *, level: int,
                reversed: bool = False, effect: int = -1,
                rng: random.Random | None = None) -> ActiveEffect:
    """Put a spell's effects on ``spec`` as cast at caster ``level``: its
    modifiers (level-scaled ones resolved now), its temporary hit points and
    its duration rolled from the spell's ``duration``. ``effect`` picks one
    named effect (:func:`effect_choices`); -1 takes every unnamed effect of
    the form."""
    spell = data.spells.get(spell_id)
    if spell is None:
        raise EffectError("Unknown spell.")
    if effect >= 0:
        if effect >= len(spell.effects):
            raise EffectError("Unknown effect.")
        chosen = [spell.effects[effect]]
    else:
        chosen = [e for e in spell.effects if e.reversed == reversed and not e.name]
    if not chosen:
        raise EffectError(f"{spell_effect_name(spell, reversed)} has no effect to apply.")
    name = chosen[0].name or spell_effect_name(spell, reversed)
    eff = effective_abilities(spec, data)
    mods: list[Modifier] = []
    bonus = 0
    notes: list[str] = []
    for e in chosen:
        for g in e.modifiers:
            mods.append(Modifier(target=g.target, op=g.op, condition=g.condition,
                                 value=resolve_value(g, level=level, eff=eff),
                                 source=name, note=g.note))
        if e.bonus_hp is not None:
            expr = roll_expr(e.bonus_hp, level)
            if expr.isdigit():
                bonus += int(expr)
            else:
                with dice.labelled(f"{name}: bonus hit points"):
                    bonus += max(0, dice.roll(expr, rng))
        if e.note:
            notes.append(e.note)
    duration = parse_duration(spell.duration)
    rounds = None
    if duration is not None:
        with dice.labelled(f"{name}: duration"):
            rounds = duration.roll(level, rng)
    notes.append(f"cast at level {level}")
    return _replace(spec, ActiveEffect(
        id=_new_id(), name=name, source=f"spell:{spell.id}", modifiers=mods,
        rounds_left=rounds, note="; ".join(notes), bonus_hp_left=bonus))


def apply_condition(spec: CharacterSpec, data: GameData, condition_id: str, *,
                    rounds: int | None = None,
                    rng: random.Random | None = None) -> ActiveEffect:
    """Put a catalogued condition on ``spec``: for ``rounds`` when given, else
    for its default duration (rolled), else until removed."""
    cond = data.conditions.get(condition_id)
    if cond is None:
        raise EffectError("Unknown condition.")
    if rounds is None:
        duration = parse_duration(cond.duration)
        if duration is not None:
            with dice.labelled(f"{cond.name}: duration"):
                rounds = duration.roll(1, rng)
    mods = [m.model_copy(update={"source": m.source or cond.name}) for m in cond.modifiers]
    return _replace(spec, ActiveEffect(
        id=_new_id(), name=cond.name, source=f"condition:{cond.id}", modifiers=mods,
        rounds_left=rounds))


# The targets a custom effect may name (one modifier, an add).
CUSTOM_TARGETS = ("ac", "attack", "damage", "save:all", "initiative",
                  "ability:STR", "ability:INT", "ability:WIS", "ability:DEX",
                  "ability:CON", "ability:CHA")


def apply_custom(spec: CharacterSpec, name: str, *, target: str | None = None,
                 value: int = 0, rounds: int | None = None) -> ActiveEffect:
    """A player-described effect: a name, at most one ``add`` modifier on a
    :data:`CUSTOM_TARGETS` target, and a duration (None: until removed)."""
    name = (name or "").strip()[:60]
    if not name:
        raise EffectError("Name the effect.")
    mods = []
    if target and value:
        if target not in CUSTOM_TARGETS:
            raise EffectError("Unknown target.")
        if not -20 <= value <= 20:
            raise EffectError("A custom effect's bonus is at most ±20.")
        mods.append(Modifier(target=target, op="add", value=value, source=name))
    if rounds is not None and rounds < 1:
        raise EffectError("A duration is at least 1 round.")
    return _replace(spec, ActiveEffect(id=_new_id(), name=name, source="custom",
                                       modifiers=mods, rounds_left=rounds))


def remove_effect(spec: CharacterSpec, effect_id: str) -> ActiveEffect:
    hit = next((e for e in spec.active_effects if e.id == effect_id), None)
    if hit is None:
        raise EffectError("That effect has already ended.")
    spec.active_effects = [e for e in spec.active_effects if e.id != effect_id]
    return hit


def advance(spec: CharacterSpec, rounds: int) -> list[str]:
    """Let ``rounds`` of game time pass: every timed effect runs down, and
    those that run out end (with their temporary hit points). Returns the
    names of the effects that ended. Effects without a duration stay."""
    if rounds <= 0:
        return []
    kept, ended = [], []
    for e in spec.active_effects:
        if e.rounds_left is None:
            kept.append(e)
        elif e.rounds_left <= rounds:
            ended.append(e.name)
        else:
            kept.append(e.model_copy(update={"rounds_left": e.rounds_left - rounds}))
    spec.active_effects = kept
    return ended


def to_rounds(amount: int, unit: str) -> int:
    if unit not in ROUNDS:
        raise EffectError(f"Unknown unit {unit!r}.")
    return amount * ROUNDS[unit]
