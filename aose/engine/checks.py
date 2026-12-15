"""On-sheet rolls: ability checks, saving throws, skill checks, attack and
damage rolls, and free dice from the dice box.

Each function takes the figures the sheet already shows (a save target, a
weapon's attack bonus, a skill target) plus the game's ``RollRules``, draws
its dice through ``dice.draw`` (so they land in the open tray and tumble on
screen) and returns a :class:`CheckResult`: the dice, the total and what it
came to in words ("saved (needs 12)", "hits AC 4"). The tray keeps the same
roll as one readable group.

How each roll is judged is pack data (``GameProfile.rolls``, and the
profile's ``ability_check`` for a modifier check), never a game id:
- ability check, ``roll_under`` (OSE PB p222): 1d20 at or under the score; a
  natural 1 always succeeds and a natural 20 always fails. A situational
  modifier is a bonus to the character: +2 lets the roll reach 2 higher.
- ability check, ``modifier`` (DPB p144): the profile's die plus the
  ability's modifier must reach its target; ``auto_fail``/``auto_succeed``.
- saving throw (PB p223, DPB p145): 1d20 plus modifiers at or over the save.
- skill check (CC1 p29, DPB p144): 1d6 plus modifiers at or over the target.
- a printed-table skill (PB p66): d% at or under the percentage, or 1d6
  within 1..N for an in-six column (hear noise "1–2").
- attack roll (PB p239, DPB p145): 1d20 plus the weapon's figure: ascending
  AC reads the AC hit straight off the total, THAC0 subtracts it from the
  THAC0, and the attack matrix looks it up in the THAC0's row (PB p245).
- damage (PB p239, DPB p145): the weapon's dice; a hit always deals at least 1.
- initiative (PB p234, DPB p164): the game's die for the side, or plus the
  character's initiative modifier under the individual-initiative rule.
- surprise (PB p234, DPB p164): one die for the side, surprised at or
  under the game's chance.
- reaction (PB p235, DPB p165): the game's reaction dice plus the speaker's
  CHA modifier, read on the game's reaction table (``EncounterRollRules``).
- turning the undead (PB p50): 2d6 at or over the table's number (``T`` and
  ``D`` need no roll), then the Hit Dice affected (``turning.roll_turning``).
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import Optional

from aose.models.game import AbilityCheck, ReactionBand, RollRules

from . import dice
from .ability_mods import ability_modifier, column_modifier
from .attack_bonus import attack_matrix_row

# The dice the dice box offers (all physical dice the 3D tray can throw).
BOX_SIDES = (4, 6, 8, 10, 12, 20, 100)
MAX_DICE = 30            # in one free roll, every term counted
MAX_FLAT = 100           # the largest flat modifier a free roll may carry
MAX_MODIFIER = 20        # a situational modifier on a check or attack
MAX_EXPRESSION = 200     # characters in a free roll's dice (30 dice and a flat fit easily)


class CheckError(ValueError):
    """A roll that can't be made (bad dice notation, no damage to roll)."""


@dataclass(frozen=True)
class CheckResult:
    label: str
    notation: str
    dice: list[int]
    total: int
    outcome: str = ""
    success: Optional[bool] = None
    extra: dict = field(default_factory=dict)

    def text(self) -> str:
        """The roll in words, as the tray's readout puts it."""
        return dice.describe([{"label": self.label, "notation": self.notation,
                               "dice": self.dice, "total": self.total,
                               "outcome": self.outcome}])


def _signed(n: int) -> str:
    return f"+{n}" if n >= 0 else f"-{abs(n)}"


def _with(base: str, flat: int) -> str:
    """``1d20`` with a flat modifier: ``1d20+3``, ``1d20-1``; nothing at 0."""
    return base if flat == 0 else f"{base}{_signed(flat)}"


def _check_modifier(modifier: int) -> int:
    if not -MAX_MODIFIER <= modifier <= MAX_MODIFIER:
        raise CheckError(f"The modifier runs from -{MAX_MODIFIER} to +{MAX_MODIFIER}.")
    return modifier


def _result(start: int, label: str, notation: str, values: list[int], total: int,
            outcome: str, success: Optional[bool], **extra) -> CheckResult:
    dice.group(start, notation, total, label=label, outcome=outcome)
    return CheckResult(label=label, notation=notation, dice=values, total=total,
                       outcome=outcome, success=success, extra=extra)


def _verdict(success: bool, yes: str, no: str, natural: Optional[int], need: str) -> str:
    word = yes if success else no
    if natural is not None:
        return f"{word} (natural {natural})"
    return f"{word} ({need})"


# ── ability checks ──────────────────────────────────────────────────────────

def ability_check(label: str, score: int, rules: RollRules, check: AbilityCheck | None,
                  modifier: int = 0, rng: random.Random | None = None) -> CheckResult:
    """An ability check against ``score`` (see the module docstring)."""
    modifier = _check_modifier(modifier)
    start = dice.mark()
    if rules.ability_check == "modifier":
        if check is None:
            raise CheckError("This game has no ability check to roll.")
        die = dice.draw(check.die, rng)
        flat = ability_modifier(score) + modifier
        total = die + flat
        natural = die if die <= check.auto_fail or die >= check.auto_succeed else None
        if die <= check.auto_fail:
            success = False
        elif die >= check.auto_succeed:
            success = True
        else:
            success = total >= check.target
        outcome = _verdict(success, "success", "failure", natural, f"needs {check.target}")
        return _result(start, label, _with(f"1d{check.die}", flat), [die], total,
                       outcome, success)
    die = dice.draw(20, rng)
    limit = score + modifier
    if die == 1:
        success, natural = True, 1
    elif die == 20:
        success, natural = False, 20
    else:
        success, natural = die <= limit, None
    outcome = _verdict(success, "success", "failure", natural, f"needs {limit} or less")
    return _result(start, label, "1d20", [die], die, outcome, success)


# ── saving throws and skills ────────────────────────────────────────────────

def _roll_over(label: str, sides: int, target: int, naturals: bool, modifier: int,
               yes: str, no: str, rng) -> CheckResult:
    modifier = _check_modifier(modifier)
    start = dice.mark()
    die = dice.draw(sides, rng)
    total = die + modifier
    natural = None
    if naturals and die == 1:
        success, natural = False, 1
    elif naturals and die == sides:
        success, natural = True, sides
    else:
        success = total >= target
    outcome = _verdict(success, yes, no, natural, f"needs {target}")
    return _result(start, label, _with(f"1d{sides}", modifier), [die], total, outcome, success)


def saving_throw(label: str, target: int, rules: RollRules, modifier: int = 0,
                 rng: random.Random | None = None) -> CheckResult:
    """1d20 plus ``modifier`` at or over the save's ``target``."""
    return _roll_over(label, 20, target, rules.save_naturals, modifier, "saved", "failed", rng)


def skill_check(label: str, target: int, rules: RollRules, modifier: int = 0,
                rng: random.Random | None = None) -> CheckResult:
    """1d6 plus ``modifier`` at or over the skill's ``target``."""
    return _roll_over(label, 6, target, rules.skill_naturals, modifier,
                      "success", "failure", rng)


def table_skill_check(label: str, chance: int, roll: str,
                      rng: random.Random | None = None) -> CheckResult:
    """A printed-table skill (PB p66): ``percent`` is d% at or under the
    chance, ``in_six`` is 1d6 within 1..chance (hear noise's "1–2")."""
    if roll not in ("percent", "in_six"):
        raise CheckError("That column isn't rolled.")
    sides = 100 if roll == "percent" else 6
    start = dice.mark()
    die = dice.draw(sides, rng)
    success = die <= chance
    if roll == "percent":
        need = f"needs {chance} or less"
    else:
        need = "needs 1" if chance == 1 else f"needs 1–{chance}"
    outcome = f"{'success' if success else 'failure'} ({need})"
    return _result(start, label, f"1d{sides}", [die], die, outcome, success)


# ── attacks ─────────────────────────────────────────────────────────────────

def attack_roll(label: str, ac_system: str, thac0: int, to_hit_thac0: int,
                to_hit_ascending: int, rules: RollRules, modifier: int = 0,
                rng: random.Random | None = None) -> CheckResult:
    """1d20 plus the weapon's figure; the outcome names the best AC it hits.

    ``thac0`` is the character's own (the matrix row); ``to_hit_thac0`` and
    ``to_hit_ascending`` the weapon's, every modifier counted, as the sheet's
    attack row shows them."""
    modifier = _check_modifier(modifier)
    start = dice.mark()
    die = dice.draw(20, rng)
    if ac_system == "ascending":
        flat = to_hit_ascending + modifier
        total = die + flat
        hit = f"hits AC {total}"
        hit_ac = total
    else:
        flat = thac0 - to_hit_thac0 + modifier
        total = die + flat
        if ac_system == "descending_matrix":
            hits = [ac for ac, need in attack_matrix_row(thac0) if need <= total]
            hit_ac = min(hits) if hits else None
            hit = f"hits AC {hit_ac}" if hits else "hits no AC on the matrix"
        else:
            hit_ac = thac0 - total
            hit = f"hits AC {hit_ac}"
    if rules.attack_naturals and die == 20:
        outcome, success = "natural 20: hits", True
    elif rules.attack_naturals and die == 1:
        outcome, success = "natural 1: misses", False
    else:
        outcome, success = hit, None
    return _result(start, label, _with("1d20", flat), [die], total, outcome, success,
                   hit_ac=hit_ac)


_DAMAGE = re.compile(r"^\s*(\d+)d(\d+)\s*([+-]\s*\d+)?\s*$")


def damage_roll(label: str, damage: str, modifier: int = 0,
                rng: random.Random | None = None) -> CheckResult:
    """Roll a weapon's damage as the sheet prints it (``1d8+1``, ``½·1d8``,
    ``½(1d8+2)`` for a broken weapon). A hit always deals at least 1."""
    modifier = _check_modifier(modifier)
    text = (damage or "").strip()
    halved = text.startswith("½")
    if halved:
        text = text[1:].lstrip("·").strip()
        if text.startswith("(") and text.endswith(")"):
            text = text[1:-1]
    m = _DAMAGE.match(text)
    if not m:
        raise CheckError("This attack has no damage to roll.")
    n, sides = int(m.group(1)), int(m.group(2))
    flat = (int(m.group(3).replace(" ", "")) if m.group(3) else 0) + modifier
    if not 1 <= n <= MAX_DICE:
        raise CheckError("Too many dice.")
    start = dice.mark()
    values = [dice.draw(sides, rng) for _ in range(n)]
    raw = sum(values) + flat
    total = raw // 2 if halved else raw
    notes = []
    if halved:
        notes.append("halved")
    if total < 1:
        total = 1
        notes.append("at least 1")
    notation = _with(f"{n}d{sides}", flat)
    if halved:
        notation = f"½({notation})"
    return _result(start, label, notation, values, total, ", ".join(notes), None)


# ── encounters: initiative and reaction ────────────────────────────────────

def initiative_roll(label: str, die: int, modifier: int | None = None,
                    rng: random.Random | None = None, *, side: bool = False,
                    notes: list[str] | None = None) -> CheckResult:
    """Initiative: 1d``die`` for the side (``modifier`` None), or 1d``die``
    plus the character's modifier under individual initiative. Higher acts
    first; the total is the result. ``side``: the modifier is a situational
    one on the side's die, not the character's own. ``notes`` (the sheet's
    initiative notes, "Decisiveness: wins tied initiative") join the words,
    so a tie reads right at the table (PB p38, DPB p45)."""
    start = dice.mark()
    rolled = dice.draw(die, rng)
    extra = "".join(f"; {n}" for n in notes or [])
    if modifier is None:
        return _result(start, label, f"1d{die}", [rolled], rolled, "for the side" + extra, None)
    modifier = _check_modifier(modifier)
    words = ("for the side" if side else "individual") + extra
    return _result(start, label, _with(f"1d{die}", modifier), [rolled], rolled + modifier,
                   words, None)


def surprise_roll(label: str, die: int, surprised_on: int,
                  rng: random.Random | None = None) -> CheckResult:
    """A side's surprise roll: 1d``die``, surprised at or under
    ``surprised_on`` (DPB p164: one player rolls for the party)."""
    start = dice.mark()
    rolled = dice.draw(die, rng)
    surprised = rolled <= surprised_on
    outcome = (f"surprised ({surprised_on}-in-{die})" if surprised
               else f"not surprised ({surprised_on}-in-{die})")
    return _result(start, label, f"1d{die}", [rolled], rolled, outcome, not surprised)


def reaction_result(total: int, table: list[ReactionBand]) -> str:
    """The reaction table's words for ``total`` (the last band is open-ended)."""
    for band in table:
        if band.max is None or total <= band.max:
            return band.result
    return table[-1].result if table else ""


def reaction_modifier(cha: int, columns: list, column_id: str) -> int:
    """The CHA reaction modifier: the ability column ``column_id`` (the
    game's ``encounter_rolls.reaction_column``) at the effective ``cha``;
    0 when the game has no such column."""
    column = next((c for c in columns if c.id == column_id), None)
    return 0 if column is None else column_modifier(column.bands, cha)


def reaction_roll(label: str, notation: str, modifier: int, table: list[ReactionBand],
                  rng: random.Random | None = None) -> CheckResult:
    """A reaction roll: ``notation`` (2d6) plus ``modifier``, read on ``table``."""
    modifier = _check_modifier(modifier)
    m = re.match(r"^\s*(\d+)d(\d+)\s*$", notation)
    if not m:
        raise CheckError(f"Reaction dice “{notation}” are not like 2d6.")
    start = dice.mark()
    values = [dice.draw(int(m.group(2)), rng) for _ in range(int(m.group(1)))]
    total = sum(values) + modifier
    return _result(start, label, _with(notation, modifier), values, total,
                   reaction_result(total, table), None)
# ── turning the undead ──────────────────────────────────────────────────────

def turning_roll(label: str, column: str, result: str, affected: str = "2d6",
                limited: bool = False, rng: random.Random | None = None) -> CheckResult:
    """A turning attempt against undead of ``column`` HD (the table's
    heading, "2*") whose cell reads ``result`` (``turning.py``). The tray
    shows the 2d6 turning roll (none for T or D) and the Hit Dice roll as two
    groups. The result is the turning roll, or the Hit Dice roll for T or D,
    its outcome naming the Hit Dice turned or destroyed. ``limited`` (Limits
    on turning the undead, PB p135): turned undead are affected for 1 turn."""
    from .turning import NO_CHANCE
    if result == NO_CHANCE:
        raise CheckError(f"Undead of {column} HD can't be turned at this Level.")
    extra = {"column": column}
    rolled: list[int] | None = None
    if result not in ("T", "D"):
        start = dice.mark()
        rolled = [dice.draw(6, rng), dice.draw(6, rng)]
        need = int(result)
        if sum(rolled) < need:
            return _result(start, label, "2d6", rolled, sum(rolled),
                           f"fails (needs {need})", False, **extra)
        dice.group(start, "2d6", sum(rolled), label=label, outcome=f"success (needs {need})")
    destroy = result == "D"
    what = "destroyed" if destroy else "turned"
    for_a_turn = " for 1 turn" if limited and not destroy else ""
    n, _, sides = affected.partition("d")
    start = dice.mark()
    hd_dice = [dice.draw(int(sides), rng) for _ in range(int(n))]
    hd = sum(hd_dice)
    extra.update(hd=hd, destroy=destroy)
    if rolled is None:
        extra["automatic"] = True
        return _result(start, label, affected, hd_dice, hd,
                       f"{what} {hd} HD{for_a_turn} ({result}, no roll needed)", True,
                       **extra)
    dice.group(start, affected, hd, label=f"Hit Dice {what}", outcome=f"{what} {hd} HD{for_a_turn}")
    hd_text = " · ".join(str(v) for v in hd_dice)
    return CheckResult(label=label, notation="2d6", dice=rolled, total=sum(rolled),
                       outcome=f"{what} {hd} HD{for_a_turn} (needs {result}; {affected}: {hd_text})",
                       success=True, extra=extra)


# ── free dice (the dice box) ────────────────────────────────────────────────

_TERM = re.compile(r"\s*([+-])?\s*(?:(\d*)\s*d\s*(\d+|%)|(\d+))\s*", re.IGNORECASE)


def parse_expression(expr: str) -> tuple[list[tuple[int, int, int]], int]:
    """``2d6 + 1d8 - 1`` → ``([(1, 2, 6), (1, 1, 8)], -1)``: signed dice terms
    ``(sign, count, sides)`` and the flat total. Only dice the box offers;
    ``d%`` is a d100. Raises :class:`CheckError` on anything else."""
    text = (expr or "").strip()
    if not text:
        raise CheckError("Choose some dice to roll.")
    if len(text) > MAX_EXPRESSION:
        raise CheckError(f"Can't read the dice {text[:20]!r}…: that is too long.")
    pos, terms, flat, count = 0, [], 0, 0
    while pos < len(text):
        m = _TERM.match(text, pos)
        if not m or m.end() == pos or (pos > 0 and not m.group(1)):
            raise CheckError(f"Can't read the dice {expr!r}.")
        sign = -1 if m.group(1) == "-" else 1
        if m.group(4) is not None:
            flat += sign * int(m.group(4))
        else:
            n = int(m.group(2) or 1)
            sides = 100 if m.group(3) == "%" else int(m.group(3))
            if sides not in BOX_SIDES:
                raise CheckError(f"There is no d{sides} in the dice box.")
            if n < 1:
                raise CheckError(f"Can't read the dice {expr!r}.")
            count += n
            terms.append((sign, n, sides))
        pos = m.end()
    if not terms:
        raise CheckError("Choose some dice to roll.")
    if count > MAX_DICE:
        raise CheckError(f"At most {MAX_DICE} dice at once.")
    if abs(flat) > MAX_FLAT:
        raise CheckError(f"The modifier runs from -{MAX_FLAT} to +{MAX_FLAT}.")
    return terms, flat


def free_roll(expr: str, label: str = "", rng: random.Random | None = None) -> CheckResult:
    """Roll any mix of the box's dice plus a flat modifier."""
    terms, flat = parse_expression(expr)
    start = dice.mark()
    values: list[int] = []
    total = flat
    parts = []
    for sign, n, sides in terms:
        rolled = [dice.draw(sides, rng) for _ in range(n)]
        values.extend(rolled)
        total += sign * sum(rolled)
        term = f"{n}d{sides}"
        parts.append(term if not parts and sign > 0 else f"{'+' if sign > 0 else '-'}{term}")
    notation = _with("".join(parts), flat)
    return _result(start, label or "Dice", notation, values, total, "", None)


_SPELL_DICE = re.compile(r"^(?:(\d*)d(\d+)([+-]\d+)?|(\d+))(?:\s+[a-z]+)?$")


def spell_roll(label: str, expr: str, note: str = "") -> CheckResult:
    """A spell's dice at the sheet's caster level: "5d6", "1d6+1", "2d4
    rounds" (aose/engine/effects.py resolves them). Any die size the text
    names (a d3 too); the note ("save versus spells for half") is the
    outcome line."""
    expr = (expr or "").strip().removeprefix("up to ")
    m = _SPELL_DICE.match(expr)
    if m is None or m.group(4) is not None:
        raise CheckError(f"Can't roll {expr!r}.")
    n, sides, flat = int(m.group(1) or 1), int(m.group(2)), int(m.group(3) or 0)
    if not 1 <= n <= 100 or sides < 2:
        raise CheckError(f"Can't roll {expr!r}.")
    start = dice.mark()
    values = [dice.draw(sides) for _ in range(n)]
    total = sum(values) + flat
    unit = expr.strip().split(" ", 1)[1] if " " in expr.strip() else ""
    outcome = " · ".join(x for x in (unit, note) if x)
    return _result(start, label, _with(f"{n}d{sides}", flat), values, total, outcome, None)
