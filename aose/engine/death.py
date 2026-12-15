"""Death as stored state: death's door, Undo, resurrection and Weakened.

PB p224 (Hovering at death's door) and p225 (Limits on magical resurrection).
``CharacterSpec.death_state`` holds what HP alone can't say; this module owns
every transition between states. Callers (sheet routes, retainers, campaign GM
health actions) never edit ``damage_taken`` directly.

The read side is :func:`effective_state`: a living character whose current HP
has reached 0 (an old save, or max HP fell under them) reads as dead/dying
without being rewritten. Every transition :func:`normalise`\\ s first, so the
stored spec catches up on its next write.

Imports :mod:`aose.engine.hp`; ``hp`` never imports this module.
"""
from __future__ import annotations

import random

from pydantic import BaseModel

from aose.data.loader import GameData
from aose.models import Ability, CharacterSpec, DeathState

from . import dice, hp, states

# Chance of surviving magical resurrection by permanent CON (PB p225).
SURVIVAL_CHANCE: dict[int, int] = {
    3: 40, 4: 45, 5: 50, 6: 55, 7: 60, 8: 65, 9: 70, 10: 75,
    11: 80, 12: 85, 13: 90, 14: 92, 15: 94, 16: 96, 17: 98, 18: 100,
}

_DEAD = ("dead", "dead_final")


class DeathError(ValueError):
    """A death transition that the character's state refuses."""


def effective_state(spec: CharacterSpec, data: GameData) -> DeathState:
    """The death state as play sees it, normalising what the stored state
    can't know: HP reaching 0 without a recorded death, or death's door
    switched off while dying."""
    door = spec.ruleset.deaths_door
    stored = spec.death_state
    if stored == "dying" and not door:
        return "dead"
    if stored != "alive":
        return stored
    cur = hp.current_hp(spec, data)
    if cur > 0:
        return "alive"
    if not door:
        return "dead"
    return "dying" if cur >= data.game.deaths_door.dying_from else "dead"


def is_dead(spec: CharacterSpec, data: GameData) -> bool:
    return effective_state(spec, data) in _DEAD


def is_dying(spec: CharacterSpec, data: GameData) -> bool:
    return effective_state(spec, data) == "dying"


def is_down(spec: CharacterSpec, data: GameData) -> bool:
    """Dying or dead: can't act, cast or rest."""
    return effective_state(spec, data) != "alive"


def permanent_con(spec: CharacterSpec) -> int:
    """CON as resurrection sees it: the stored score less one per return and
    any CON lost at death's door, ignoring magic items and temporary
    modifiers, clamped to [3, 18]."""
    lost = spec.resurrections + spec.ability_losses.get(Ability.CON, 0)
    return max(3, min(18, spec.abilities[Ability.CON] - lost))


def normalise(spec: CharacterSpec, data: GameData) -> None:
    """Write :func:`effective_state` back to ``spec`` (in place). A death
    without death's door leaves HP at exactly 0."""
    state = effective_state(spec, data)
    spec.death_state = state
    if state != "alive":
        spec.subdual_taken = 0
    if state in _DEAD and not spec.ruleset.deaths_door:
        spec.damage_taken = hp.max_hp(spec, data)


# ── Transitions (all mutate ``spec`` in place) ─────────────────────────────

def _floor_damage(spec: CharacterSpec, data: GameData) -> int:
    """The most ``damage_taken`` can hold: HP at the floor (0 or -10)."""
    return hp.max_hp(spec, data) - hp.hp_floor(spec, data)


def _revive(spec: CharacterSpec, data: GameData) -> None:
    """Back from the brink with 1 hp and the after-being-revived weakness."""
    spec.death_state = "alive"
    spec.weakened = True
    spec.damage_before_death = None
    spec.damage_taken = hp.max_hp(spec, data) - 1


def _revive_with_loss(spec: CharacterSpec, data: GameData,
                      rng: random.Random | None) -> Ability:
    """Saved at death's door by magic (DPB p168): 1 hp, not weakened, and one
    point permanently lost from a random ability score. Returns it. The
    point comes off first: a lost CON point can lower max HP, and the 1 hp
    is counted from the new max."""
    spec.death_state = "alive"
    spec.damage_before_death = None
    order = list(Ability)
    with dice.labelled("Ability point lost"):
        lost = order[dice.roll(f"1d{len(order)}", rng) - 1]
    spec.ability_losses = {**spec.ability_losses,
                           lost: spec.ability_losses.get(lost, 0) + 1}
    spec.damage_taken = hp.max_hp(spec, data) - 1
    return lost


def _settle_down(spec: CharacterSpec, data: GameData, before: int) -> None:
    """A living character has just dropped to <= 0 hp: record Undo's restore
    point and decide dying or dead (the game's ``dying_from``)."""
    spec.damage_before_death = before
    if not spec.ruleset.deaths_door:
        spec.death_state = "dead"
        spec.damage_taken = hp.max_hp(spec, data)
        return
    cur = hp.max_hp(spec, data) - spec.damage_taken
    spec.death_state = "dying" if cur >= data.game.deaths_door.dying_from else "dead"


def take_damage(spec: CharacterSpec, data: GameData, amount: int) -> None:
    """Lose ``amount`` (>= 0) hp. A blow that drops a living character to
    0 hp kills them, or under death's door knocks them out down to the game's
    ``dying_from`` (OSE -3; Dolmenwood 0, HP stopping there) and kills below.
    A dying character dies when real damage leaves them at the floor (OSE
    -10; in Dolmenwood any further damage, as HP already sits at 0)."""
    if amount < 0:
        raise DeathError("Damage must be zero or more")
    normalise(spec, data)
    state = spec.death_state
    if state in _DEAD:
        raise DeathError("A dead character can't take damage")
    if state == "alive" and not spec.weakened:
        amount = states.absorb_damage(spec, amount)   # state bonus hp go first
    m = hp.max_hp(spec, data)
    if state == "alive" and spec.weakened:
        spec.damage_taken = max(spec.damage_taken, m - 1)  # count down from the pinned 1
    before = spec.damage_taken
    spec.damage_taken = min(_floor_damage(spec, data), before + amount)
    cur = m - spec.damage_taken
    if state == "alive":
        if cur <= 0:
            _settle_down(spec, data, before)
    elif amount > 0 and cur <= hp.hp_floor(spec, data):
        spec.death_state = "dead"
    if spec.death_state != "alive":
        spec.subdual_taken = 0   # going down wipes the subdual tally


# ── Subdual damage (Subduing, PB p241; non-lethal attacks, DPB p168) ───────
# A tally apart from damage_taken: it never wounds or kills. Subdued when it
# reaches current HP (real + subdual >= max, and right while weakened pins HP
# at 1). Healing leaves it, unless the game's magic heals it first
# (GameProfile.subdual); clear_subdual, recover_subdual or going down lowers it.

def take_subdual(spec: CharacterSpec, data: GameData, amount: int) -> None:
    """Add ``amount`` (>= 0) subdual damage, capped at max HP."""
    if amount < 0:
        raise DeathError("Subdual damage must be zero or more")
    if not spec.ruleset.subduing:
        raise DeathError("Subduing is not in use")
    normalise(spec, data)
    if spec.death_state != "alive":
        raise DeathError("A character who is down can't be subdued")
    spec.subdual_taken = min(hp.max_hp(spec, data), spec.subdual_taken + amount)


def clear_subdual(spec: CharacterSpec, data: GameData | None = None) -> None:
    spec.subdual_taken = 0


def is_subdued(spec: CharacterSpec, data: GameData) -> bool:
    return (spec.ruleset.subduing and spec.subdual_taken > 0
            and effective_state(spec, data) == "alive"
            and spec.subdual_taken >= hp.current_hp(spec, data))


def _recovery_level(spec: CharacterSpec, data: GameData) -> int:
    """The Level non-lethal recovery counts: the highest class Level, or a
    monster's Hit Dice; at least 1."""
    if spec.classes:
        return max(1, max(e.level for e in spec.classes))
    if spec.monster is not None:
        monster = data.monsters.get(spec.monster.monster_id)
        hd = str(monster.hd).split("+", 1)[0] if monster is not None else ""
        return max(1, int(hd)) if hd.isdigit() else 1
    return 1


def recovery_per_hour(spec: CharacterSpec, data: GameData) -> int:
    """Non-lethal points recovered an hour at the character's Level (0: the
    game has no rate)."""
    return data.game.subdual.recovery_per_level_per_hour * _recovery_level(spec, data)


def recover_subdual(spec: CharacterSpec, data: GameData, hours: int) -> int:
    """``hours`` (1-24) of rest lower the non-lethal tally by Level x hours
    x the game's rate (DPB p168: 1 point per Level per hour). Returns the
    points recovered."""
    if not spec.ruleset.subduing:
        raise DeathError("Subduing is not in use")
    rate = recovery_per_hour(spec, data)
    if rate == 0:
        raise DeathError("Non-lethal damage heals as the referee rules.")
    if not 1 <= hours <= 24:
        raise DeathError("Recover between 1 and 24 hours")
    recovered = min(spec.subdual_taken, rate * hours)
    spec.subdual_taken -= recovered
    return recovered


def heal(spec: CharacterSpec, data: GameData, amount: int, magical: bool = False,
         rng: random.Random | None = None) -> None:
    """Regain ``amount`` (>= 0) hp. Magical healing wakes a dying character
    with 1 hp: weakened (OSE), or with a point lost from a random ability
    (the game's ``revival``, DPB p168). Ordinary healing can't. Nothing heals
    the dead or the weakened."""
    if amount < 0:
        raise DeathError("Healing must be zero or more")
    normalise(spec, data)
    state = spec.death_state
    if state in _DEAD:
        raise DeathError("A dead character can't be healed: use Resurrect")
    if state == "dying":
        if not magical:
            if not data.game.deaths_door.bind_wounds:
                raise DeathError("Only magical healing saves a character at death's door.")
            raise DeathError("A dying character needs Bind wounds or magical healing")
        if data.game.deaths_door.revival == "ability_loss":
            _revive_with_loss(spec, data, rng)
        else:
            _revive(spec, data)
        return
    if spec.weakened:
        raise DeathError("Weakened: only bed rest restores hit points")
    if magical and spec.ruleset.subduing and data.game.subdual.magic_heals_first:
        # DPB p168: magic heals non-lethal damage, the excess restoring HP.
        healed = min(spec.subdual_taken, amount)
        spec.subdual_taken -= healed
        amount -= healed
    spec.damage_taken = max(0, spec.damage_taken - amount)


def set_hp(spec: CharacterSpec, data: GameData, value: int) -> None:
    """Set current HP: a drop is damage, a rise is ordinary healing."""
    delta = value - hp.current_hp(spec, data)
    if delta < 0:
        take_damage(spec, data, -delta)
    elif delta > 0:
        heal(spec, data, delta)


def next_round(spec: CharacterSpec, data: GameData,
               rng: random.Random | None = None) -> int | None:
    """A round passes for a dying character. "bleed" (OSE): they lose 1 hp
    and die at the floor; returns None. "roll" (DPB p168): roll the death
    die, and at ``death_chance`` or below they die; returns the roll."""
    normalise(spec, data)
    if spec.death_state != "dying":
        raise DeathError("Only a dying character loses hit points each round")
    rules = data.game.deaths_door
    if rules.each_round == "bleed":
        take_damage(spec, data, 1)
        return None
    with dice.labelled("Death's door"):
        rolled = dice.roll(f"1d{rules.death_die}", rng)
    if rolled <= rules.death_chance:
        spec.death_state = "dead"
    return rolled


def bind_wounds(spec: CharacterSpec, data: GameData,
                rng: random.Random | None = None) -> int:
    """An ally binds a dying character's wounds: they stop bleeding and wake
    1d6 turns later with 1 hp, weakened. Rounds and turns aren't tracked, so
    they revive now; the rolled turns are kept as a note. Returns the turns."""
    normalise(spec, data)
    if spec.death_state != "dying":
        raise DeathError("Only a dying character's wounds can be bound")
    if not data.game.deaths_door.bind_wounds:
        raise DeathError("Only magical healing saves a character at death's door.")
    _revive(spec, data)
    with dice.labelled("Wakes in (turns)"):
        spec.revive_turns = dice.roll("1d6", rng)
    return spec.revive_turns


def can_undo(spec: CharacterSpec, data: GameData) -> bool:
    """Whether Undo death is on offer: down, with a restore point (none for
    old saves, drain deaths, or once a resurrection has been tried)."""
    return (effective_state(spec, data) in ("dying", "dead")
            and spec.damage_before_death is not None)


def undo_death(spec: CharacterSpec, data: GameData) -> None:
    """Reverse a death entered by mistake: HP as before the blow, no penalty."""
    if not can_undo(spec, data):
        raise DeathError("Nothing to undo")
    spec.damage_taken = spec.damage_before_death
    spec.death_state = "alive"
    spec.damage_before_death = None


class ResurrectionStatus(BaseModel):
    allowed: bool
    reason: str | None = None
    # Survival % and resurrections left: only under Limits on magical resurrection.
    chance: int | None = None
    remaining: int | None = None


def resurrection_status(spec: CharacterSpec, data: GameData) -> ResurrectionStatus:
    state = effective_state(spec, data)
    if state == "dead_final":
        return ResurrectionStatus(allowed=False, reason="Death is final")
    if state != "dead":
        return ResurrectionStatus(allowed=False, reason="Not dead")
    if not spec.ruleset.resurrection_limits:
        return ResurrectionStatus(allowed=True)
    cap = spec.abilities[Ability.CON]
    if spec.resurrections >= cap:
        return ResurrectionStatus(allowed=False,
                                  reason=f"No resurrections left (limit CON {cap})")
    return ResurrectionStatus(allowed=True, chance=SURVIVAL_CHANCE[permanent_con(spec)],
                              remaining=cap - spec.resurrections)


def resurrect(spec: CharacterSpec, data: GameData,
              rng: random.Random | None = None) -> bool:
    """Return a dead character to life by magic. Under Limits, roll d100
    against the survival chance first: a failure makes the death final.
    Success costs 1 CON and leaves them weakened with 1 hp. Either way the
    Undo restore point is gone. Returns whether they survived."""
    status = resurrection_status(spec, data)
    if not status.allowed:
        raise DeathError(status.reason or "Can't resurrect")
    normalise(spec, data)
    spec.damage_before_death = None
    if status.chance is not None:
        with dice.labelled("Resurrection survival"):
            rolled = dice.roll("1d100", rng)
        if rolled > status.chance:
            spec.death_state = "dead_final"
            return False
    spec.resurrections += 1
    spec.revive_turns = None
    _revive(spec, data)
    return True


def finish_bed_rest(spec: CharacterSpec, data: GameData) -> None:
    """Two full weeks of bed rest end the weakness; they're left on 1 hp."""
    normalise(spec, data)
    if not spec.weakened or spec.death_state != "alive":
        raise DeathError("Not weakened")
    spec.weakened = False
    spec.revive_turns = None
    spec.damage_taken = hp.max_hp(spec, data) - 1
