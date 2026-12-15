"""Switchable feature states: drunk, mounted, in bright light.

A class/race feature (or chosen option) may declare a ``FeatureState``. The
sheet offers one on/off toggle per state id among the character's reached
features; the ids switched on live in ``CharacterSpec.active_states``. There
are no timers: the player switches a state off when it ends.

Effects, all data-driven:

- **Modifiers** — ``features.feature_modifiers`` emits a stated feature's
  grants as authored while its state is on (so they fold into AC, attacks,
  saves) and with ``condition=<state id>`` while off (a situational line).
- **Bonus hit points** — ``FeatureState.bonus_hp`` dice are rolled into
  ``CharacterSpec.state_hp[<id>]`` when the state is switched on. They sit on
  top of current HP (``hp.current_hp``), soak damage first
  (``death.take_damage`` via :func:`absorb_damage`), and are dropped when the
  state ends.
- **Rest** — a ``clears_on_rest`` state is switched off by a night's rest.

No engine code names any state id.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from aose.data.loader import GameData
from aose.models import CharacterSpec, FeatureState

from . import dice
from .features import iter_reached


class StateError(ValueError):
    pass


@dataclass(frozen=True)
class OfferedState:
    """A state the character can switch, with what switching it on rolls."""
    state: FeatureState
    sources: tuple[str, ...]        # feature names that depend on it
    bonus_hp_dice: str | None       # resolved for the granting level


def _band(table: dict[int, str], level: int | None) -> str | None:
    if not table:
        return None
    if level is None:                       # a monster's ability: lowest band
        return table[min(table)]
    keys = [k for k in table if k <= level]
    return table[max(keys)] if keys else None


def offered_states(spec: CharacterSpec, data: GameData) -> list[OfferedState]:
    """Every state id the character's reached features declare, first
    declaration wins for its name/dice; feature names are collected."""
    seen: dict[str, OfferedState] = {}
    for feat, level, _src in iter_reached(spec, data):
        st = getattr(feat, "state", None)
        if st is None:
            continue
        prev = seen.get(st.id)
        if prev is None:
            seen[st.id] = OfferedState(st, (feat.name,), _band(st.bonus_hp, level))
        elif feat.name not in prev.sources:
            seen[st.id] = OfferedState(prev.state, prev.sources + (feat.name,),
                                       prev.bonus_hp_dice)
    return list(seen.values())


def is_on(spec: CharacterSpec, state_id: str) -> bool:
    return state_id in spec.active_states


def set_state(spec: CharacterSpec, data: GameData, state_id: str, on: bool,
              rng: random.Random | None = None) -> int | None:
    """Switch a state on or off. Switching on rolls its bonus hit points (if
    any) and returns the roll; switching off drops what is left of them."""
    offered = {o.state.id: o for o in offered_states(spec, data)}
    if state_id not in offered:
        raise StateError(f"No feature offers the state {state_id!r}")
    if not on:
        end_state(spec, state_id)
        return None
    if state_id in spec.active_states:
        return None
    spec.active_states = [*spec.active_states, state_id]
    o = offered[state_id]
    if o.bonus_hp_dice:
        with dice.labelled(f"{o.state.name}: bonus hit points"):
            rolled = dice.roll(o.bonus_hp_dice, rng)
        spec.state_hp = {**spec.state_hp, state_id: rolled}
        return rolled
    return None


def end_state(spec: CharacterSpec, state_id: str) -> None:
    spec.active_states = [s for s in spec.active_states if s != state_id]
    spec.state_hp = {k: v for k, v in spec.state_hp.items() if k != state_id}


def end_states_on_rest(spec: CharacterSpec, data: GameData) -> None:
    """A night's rest switches off every ``clears_on_rest`` state."""
    for o in offered_states(spec, data):
        if o.state.clears_on_rest:
            end_state(spec, o.state.id)


def bonus_hp(spec: CharacterSpec) -> int:
    """Temporary hit points left across active states and active effects
    (aose/engine/effects.py)."""
    return (sum(v for k, v in spec.state_hp.items() if k in spec.active_states)
            + sum(e.bonus_hp_left for e in spec.active_effects))


def absorb_damage(spec: CharacterSpec, amount: int) -> int:
    """Spend state bonus hit points against ``amount`` damage (in the order
    the states were switched on); returns the damage left over."""
    pool = dict(spec.state_hp)
    for sid in spec.active_states:
        if amount <= 0:
            break
        left = pool.get(sid, 0)
        if left <= 0:
            continue
        soak = min(left, amount)
        pool[sid] = left - soak
        amount -= soak
    spec.state_hp = pool
    # Then an active effect's temporary hit points, in the order applied.
    if amount > 0 and any(e.bonus_hp_left for e in spec.active_effects):
        effects = []
        for e in spec.active_effects:
            soak = min(e.bonus_hp_left, amount)
            amount -= soak
            effects.append(e.model_copy(update={"bonus_hp_left": e.bonus_hp_left - soak})
                           if soak else e)
        spec.active_effects = effects
    return amount
