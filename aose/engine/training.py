"""Training (optional rule, PB p91, DPB p25; ``RuleSet.training``).

A player character whose XP reaches a class's next level must train before
that class advances, and gains no XP meanwhile (the freeze lives in
:func:`aose.engine.leveling.grant_xp`).  Training takes 1d4 weeks (or as long
as the referee says) under a mentor of the same class and higher level, at the
game's price per week per *current* level (``GameProfile.training``, in
copper: OSE 400gp, Dolmenwood 250gp).  Alone, the total cost is halved and the
time doubled: a quarter of the price per week for twice the weeks.

The app keeps no calendar, so training advances a week at a time: each
:func:`train_week` pays that week from carried coins.  Once every week is
trained the usual Roll HP → Confirm level-up runs, and confirming clears the
training (:func:`aose.engine.leveling.confirm_level_up`).
"""
from __future__ import annotations

import random
from typing import Optional

from aose.data.loader import GameData
from aose.engine import dice
from aose.engine.detail import gp_value
from aose.engine.leveling import (
    awaiting_training, training_complete, training_weeks_total,
)
from aose.models import CharacterSpec, ClassEntry, TrainingState

MAX_WEEKS = 52
MAX_MENTOR_NAME = 120


class TrainingError(ValueError):
    pass


def week_rates_cp(level: int, data: GameData) -> dict[str, int]:
    """One week's price in copper at ``level``, with a mentor and alone."""
    rules = data.game.training
    return {"mentor": rules.mentor_cp_per_level * level,
            "alone": rules.alone_cp_per_level * level}


def week_cost_cp(entry: ClassEntry, data: GameData) -> int:
    """The price in copper of one week's training at the class's current
    level (with a mentor until training alone has started)."""
    mentor = entry.training is None or entry.training.mentor
    return week_rates_cp(entry.level, data)["mentor" if mentor else "alone"]


def _entry(spec: CharacterSpec, class_id: str) -> ClassEntry:
    entry = next((e for e in spec.classes if e.class_id == class_id), None)
    if entry is None:
        raise TrainingError(f"Character has no class {class_id!r}")
    return entry


def _awaiting(spec: CharacterSpec, data: GameData, class_id: str) -> ClassEntry:
    entry = _entry(spec, class_id)
    if not awaiting_training(spec, data, entry):
        raise TrainingError(f"{data.classes[class_id].name} has nothing to train for.")
    return entry


def _weeks(weeks: int) -> int:
    if not 1 <= weeks <= MAX_WEEKS:
        raise TrainingError(f"Training takes 1 to {MAX_WEEKS} weeks.")
    return weeks


def start_training(spec: CharacterSpec, data: GameData, class_id: str, *,
                   mentor: bool, mentor_name: str = "", weeks: int | None = None,
                   rng: Optional[random.Random] = None) -> TrainingState:
    """Begin training a class that has the XP for its next level.

    ``weeks`` is the base time; None rolls 1d4 (the caller decides whether the
    player may choose instead).  Nothing is paid until a week is trained."""
    entry = _awaiting(spec, data, class_id)
    if entry.training is not None:
        raise TrainingError(f"{data.classes[class_id].name} is already training.")
    if weeks is None:
        with dice.labelled("Training weeks"):
            weeks = dice.roll("1d4", rng)
    entry.training = TrainingState(
        mentor=mentor, mentor_name=(mentor_name or "").strip()[:MAX_MENTOR_NAME] if mentor else "",
        weeks=_weeks(weeks))
    return entry.training


def train_week(spec: CharacterSpec, data: GameData, class_id: str) -> int:
    """Train one week, paying it from carried coins. Returns the copper paid."""
    from aose.engine.shop import InsufficientFunds, spend_cp
    entry = _awaiting(spec, data, class_id)
    if entry.training is None:
        raise TrainingError("Start training first.")
    if training_complete(entry):
        raise TrainingError("Training is complete: level up.")
    cost = week_cost_cp(entry, data)
    try:
        spend_cp(spec, cost)
    except InsufficientFunds as e:
        raise TrainingError(f"A week's training costs {gp_value(cost):,}gp: "
                            f"not enough carried coin ({e}).")
    entry.training.weeks_done += 1
    entry.training.cp_paid += cost
    return cost


def set_weeks(spec: CharacterSpec, data: GameData, class_id: str, weeks: int) -> None:
    """The referee's call on the base training time (e.g. shorter for clever
    play). Weeks already trained stand; training alone still doubles it."""
    entry = _awaiting(spec, data, class_id)
    if entry.training is None:
        raise TrainingError("Training has not started.")
    entry.training.weeks = _weeks(weeks)


def abandon_training(spec: CharacterSpec, data: GameData, class_id: str) -> None:
    """Give up training (to change mentor, say). Gold paid is not refunded."""
    entry = _entry(spec, class_id)
    if entry.training is None:
        raise TrainingError("Not training.")
    entry.training = None


__all__ = [
    "TrainingError", "week_cost_cp", "week_rates_cp", "start_training", "train_week", "set_weeks",
    "abandon_training", "training_weeks_total", "training_complete",
]
