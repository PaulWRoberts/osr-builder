"""The referee's dungeon turn clock: time in 10-minute turns, light sources
burning down, the rest the party owes, effect timers and wandering monster
checks.

Pure apart from rolling (every die goes through ``aose.engine.dice``, so a
request's dice tray throws it). The clock's state is a plain dict, kept as JSON
by ``aose.campaigns.turn_clock``::

    {turn, since_rest, since_check, checks_due,
     settings: {rest_every, check_every, check_chance, check_die, auto_check,
                wandering_table},
     lights: [{id, name, turns, left, lit}],
     timers: [{id, name, kind, left, source}]}

Rules used (the numbers are the game's ``GameProfile.turn_clock`` defaults and
the referee's settings, never fixed here):
- A torch burns 1 hour (6 turns); a flask of oil fuels a lantern for 4 hours
  (24 turns) (the packs' torch, lantern and oil text).
- The party rests 1 turn in every 6; one that doesn't takes a penalty (OSE:
  -1 to attack and damage) until it rests.
- The referee checks for wandering monsters every 2 turns, 1-in-6.
"""
from __future__ import annotations

import copy
import math
import random
import re
import uuid
from typing import Callable

from aose.engine import dice

MAX_ADVANCE = 144          # a day of turns in one step
MAX_CHECKS_DUE = 10
TURN_MINUTES = 10
ROUNDS_PER_TURN = 60       # 10-second rounds in a 10-minute turn

_DURATION = re.compile(
    r"^\s*(?:(\d+)\s*d\s*(\d+)(?:\s*([+-])\s*(\d+))?|(\d+))\s*"
    r"(turns?|hours?|rounds?|minutes?|mins?)\s*$", re.IGNORECASE)


def new_state(rules) -> dict:
    """A fresh clock with the game's defaults (``GameProfile.turn_clock``)."""
    return {"turn": 0, "since_rest": 0, "since_check": 0, "checks_due": 0,
            "settings": {"rest_every": rules.rest_every, "check_every": rules.check_every,
                         "check_chance": rules.check_chance, "check_die": 6,
                         "auto_check": False, "wandering_table": ""},
            "lights": [], "timers": []}


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def rest_status(state: dict) -> dict:
    """``due``: this turn should be the rest (5 of 6 explored); ``overdue``:
    the party has explored past it and suffers the penalty until it rests."""
    every = state["settings"]["rest_every"]
    since = state["since_rest"]
    return {"due": since == every - 1, "overdue": since >= every,
            "turns_to_rest": max(0, every - 1 - since)}


def elapsed(turns: int) -> str:
    """``"2h 30m"`` for 15 turns."""
    minutes = turns * TURN_MINUTES
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m" if hours else f"{minutes}m"


def advance(state: dict, turns: int, *, resting: bool = False,
            roll_check: Callable[[], bool] | None = None) -> tuple[dict, list[str], int]:
    """Move the clock on ``turns`` turns → ``(state, events, unspent)``.

    Each turn lit lights and every timer lose one: a light at 0 goes out and
    stays listed (to be refilled or removed); a timer at 0 ends and is
    removed. ``resting``: every turn is rest (``since_rest`` back to 0);
    otherwise exploring turns add to ``since_rest`` ("Rest overdue" is logged
    once, on the turn it becomes so). Every ``check_every`` turns a wandering
    monster check falls due: with ``roll_check`` it is rolled on its turn
    (true: an encounter, and the clock stops there with the remaining turns
    ``unspent``); without, it adds to ``checks_due`` (at most
    ``MAX_CHECKS_DUE``)."""
    if not 1 <= turns <= MAX_ADVANCE:
        raise ValueError(f"Turns must be from 1 to {MAX_ADVANCE}.")
    state = copy.deepcopy(state)
    settings = state["settings"]
    events: list[str] = []
    for step in range(turns):
        state["turn"] += 1
        label = f"Turn {state['turn']}"
        for light in state["lights"]:
            if light["lit"] and light["left"] > 0:
                light["left"] -= 1
                if light["left"] == 0:
                    light["lit"] = False
                    events.append(f"{label}: {light['name']} burns out")
        ended = [t for t in state["timers"] if t["left"] <= 1]
        for timer in state["timers"]:
            timer["left"] -= 1
        state["timers"] = [t for t in state["timers"] if t["left"] > 0]
        events += [f"{label}: {t['name']} ends" for t in ended]
        if resting:
            state["since_rest"] = 0
        else:
            state["since_rest"] += 1
            if state["since_rest"] == settings["rest_every"]:
                events.append(f"{label}: rest overdue")
        state["since_check"] += 1
        if state["since_check"] >= settings["check_every"]:
            state["since_check"] = 0
            if roll_check is not None:
                if roll_check():
                    events.append(f"{label}: wandering monster check — encounter!")
                    return state, events, turns - step - 1
                events.append(f"{label}: wandering monster check — nothing")
            else:
                state["checks_due"] = min(MAX_CHECKS_DUE, state["checks_due"] + 1)
    return state, events, 0


def wandering_roll(chance: int, die: int = 6, rng: random.Random | None = None) -> dict:
    """One wandering monster check: 1d``die``, an encounter on ``chance`` or
    less. Thrown as one tray group with its outcome."""
    start = dice.mark()
    roll = dice.draw(die, rng or random.Random())
    encounter = roll <= chance
    dice.group(start, f"1d{die}", roll,
               outcome=f"{'encounter!' if encounter else 'nothing'} ({chance}-in-{die})")
    return {"notation": f"1d{die}", "dice": [roll], "total": roll, "encounter": encounter,
            "outcome": "encounter!" if encounter else "nothing"}


def duration_turns(text: str) -> int | str | None:
    """A duration as whole turns: ``"6 turns"`` → 6, ``"1 hour"`` → 6,
    ``"12 rounds"`` → 1 (rounds rounded up), ``"30 minutes"`` → 3; a rolled
    one in turns as its dice, ``"1d6 turns"`` → ``"1d6"`` (the caller rolls
    it); anything else (per level, permanent, instant, rolled hours) →
    ``None``."""
    m = _DURATION.match(str(text or ""))
    if not m:
        return None
    count, sides, sign, adjust, fixed, unit = m.groups()
    unit = unit.lower()
    if fixed is None:
        if not unit.startswith("turn"):
            return None
        return f"{count}d{sides}" + (f"{sign}{adjust}" if sign else "")
    n = int(fixed)
    if unit.startswith("turn"):
        turns = n
    elif unit.startswith("hour"):
        turns = n * 60 // TURN_MINUTES
    elif unit.startswith("round"):
        turns = math.ceil(n / ROUNDS_PER_TURN)
    else:
        turns = math.ceil(n / TURN_MINUTES)
    return turns or None
