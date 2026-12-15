"""Morale and loyalty checks: 2d6 against a score.

Pure apart from rolling (dice go through ``aose.engine.dice``, so a request's
tray throws them). Used by encounters (monsters), the retainer sheet
(loyalty, and morale, which a retainer takes from its loyalty) and companion
cards (an animal's morale), and kept free of storage so a combat tracker can
call it too: it hands back the result and the caller keeps the count.

Rules used:
- Morale (PB p242, optional rule): roll 2d6; higher than the morale score
  and the creature surrenders or tries to flee, otherwise it fights on. A
  score of 2 never fights and 12 fights to the death, so neither rolls, and
  situational adjustments (the book's −2 to +2) don't apply to them. A
  creature that passes two checks in an encounter fights to the death with
  no further checks.
- Loyalty (PB p117): 2d6 against the retainer's loyalty; at or under it
  succeeds. A failure in unexpected peril means the retainer flees; after an
  adventure, that it leaves the PC's employ. Retainers make no morale checks
  in combat (PB p242). No loyalty score is exempt from rolling.
"""
from __future__ import annotations

import random

from . import dice
from .checks import CheckError, CheckResult

MAX_MODIFIER = 20         # the situational adjustment, either way (as the dice box's)
FIGHTS_TO_DEATH = 2       # passed checks after which a creature stops checking


def _modifier(modifier: int) -> int:
    if not -MAX_MODIFIER <= modifier <= MAX_MODIFIER:
        raise CheckError(f"The modifier runs from -{MAX_MODIFIER} to +{MAX_MODIFIER}.")
    return modifier


def _two_d6(label: str, score: int, modifier: int, yes: str, no: str,
            rng: random.Random | None) -> CheckResult:
    r = rng or random.Random()
    start = dice.mark()
    faces = [dice.draw(6, r), dice.draw(6, r)]
    total = sum(faces) + modifier
    holds = total <= score
    notation = "2d6" if modifier == 0 else f"2d6{modifier:+d}"
    outcome = f"{yes if holds else no} (needs {score} or less)"
    dice.group(start, notation, total, label=label, outcome=outcome)
    return CheckResult(label=label, notation=notation, dice=faces, total=total,
                       outcome=outcome, success=holds, extra={"score": score})


def never(score: int, passes: int = 0) -> str | None:
    """Why a morale check rolls no dice, or None when it rolls: a score of
    2 or 12, or two checks already passed this fight."""
    if score >= 12:
        return "fights to the death"
    if score <= 2:
        return "never fights"
    if passes >= FIGHTS_TO_DEATH:
        return "fights to the death (passed two checks)"
    return None


def morale_check(score: int, modifier: int = 0, label: str = "Morale",
                 passes: int = 0, rng: random.Random | None = None) -> CheckResult:
    """2d6 + ``modifier`` against morale ``score``; ``success`` is "holds".
    With no dice to roll (see :func:`never`) the result has no dice, total 0
    and ``extra["never"]`` saying why."""
    modifier = _modifier(modifier)
    why = never(score, passes)
    if why is not None:
        return CheckResult(label=label, notation="", dice=[], total=0, outcome=why,
                           success=score > 2, extra={"score": score, "never": why})
    return _two_d6(label, score, modifier, "holds", "flees or surrenders", rng)


def loyalty_check(loyalty: int, modifier: int = 0, label: str = "Loyalty",
                  rng: random.Random | None = None) -> CheckResult:
    """2d6 + ``modifier`` against ``loyalty``; ``success`` is "stays".
    Loyalty may run past 2..12 with modifiers, so it is not clamped."""
    modifier = _modifier(modifier)
    return _two_d6(label, loyalty, modifier, "stays loyal", "fails (flees in peril; leaves after an adventure)", rng)


def after_check(passes: int, holds: bool) -> int:
    """Passed checks this fight after one more check."""
    return passes + 1 if holds else passes


def group_score(scores: list[int]) -> int:
    """One check for a group: the lowest score among them, so a mixed group
    breaks with its weakest."""
    if not scores:
        raise CheckError("Choose who checks morale.")
    return min(scores)
