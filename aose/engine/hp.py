from fractions import Fraction

from aose.data.loader import GameData
from aose.models import Ability, CharacterSpec

from .ability_mods import ability_modifier
from .high_level import STANDARD_MAX, hp_per_level
from .magic import effective_abilities


def _hp_events(spec: CharacterSpec, data: GameData) -> list[int]:
    """The sequence of HP-gain *events*, each an integer roll-sum.

    At character creation every class rolls its hit die simultaneously — that is
    a single event whose value is the sum of those rolls.  Each subsequent
    per-class level-up is its own single-die event.  Rolls live per class on
    ``ClassEntry.hp_rolls`` (index 0 = the creation roll).

    Each class contributes only its first ``name_level`` rolls: Hit Dice stop at
    name level, so any rolls stored beyond that (e.g. on a character leveled
    under an older engine) are ignored defensively.
    """
    rolls = [e.hp_rolls[: data.classes[e.class_id].name_level] for e in spec.classes]
    if not any(rolls):
        return []
    events: list[int] = [sum(r[0] for r in rolls if r)]
    max_len = max(len(r) for r in rolls)
    for k in range(1, max_len):
        for r in rolls:
            if k < len(r):
                events.append(r[k])
    return events


def _flat_hp(cls, level: int) -> int:
    """Flat HP for levels beyond name level: ``hp_after_name_level`` each up to
    the class's own top level (14th, or past it for a class that runs further:
    Dolmenwood's 15, DW p65), then the high-level rate (PB p93) for each level
    past that."""
    top = max(STANDARD_MAX, cls.max_level)
    standard = max(0, min(level, top) - cls.name_level) * cls.hp_after_name_level
    beyond = max(0, level - top)
    return standard + (beyond * hp_per_level(cls) if beyond else 0)


def _hp_total(spec: CharacterSpec, data: GameData) -> Fraction:
    """Exact (fractional) maximum HP before flooring.

    Two contributions, both divided by the number of classes N (AOSE Advanced
    Multiple Classes rule) and summed as exact ``Fraction``s, floored once:

    * Rolled Hit Dice (up to name level): each event gets the *effective* CON
      modifier added, with a floor of 1 HP per event (min 1 per Hit Die).
    * Fixed post-name-level HP: ``hp_after_name_level`` per level beyond name
      level, per class (the high-level rate past 14th, see ``_flat_hp``).  This is a flat bonus — NO CON modifier and NO per-event
      floor — so partial hit points accumulate and may form whole HP later.

    Single-class (N=1) below name level reduces to ``sum(max(1, roll + CON))``.
    CON is read from ``effective_abilities`` — never baked into stored rolls.

    A monster (a normal-human retainer) has its rolled hit points as they
    stand, plus its CON modifier (min 1) only when its stat block says
    ``hp_con_bonus`` (the normal human does).
    """
    if spec.monster is not None:
        monster = data.monsters.get(spec.monster.monster_id)
        if monster is None or not monster.hp_con_bonus:
            return Fraction(spec.monster.hp_roll)
        con_mod = ability_modifier(effective_abilities(spec, data)[Ability.CON])
        return Fraction(max(1, spec.monster.hp_roll + con_mod))
    n = len(spec.classes)
    con_mod = ability_modifier(effective_abilities(spec, data)[Ability.CON])
    total = Fraction(0)
    for event in _hp_events(spec, data):
        total += max(Fraction(1), Fraction(event, n) + con_mod)
    fixed = sum(_flat_hp(data.classes[e.class_id], e.level) for e in spec.classes)
    total += Fraction(fixed, n)
    # A serving familiar's hit points (DG p143; engine/bonds.py), whole.
    total += sum(a.owner_hp for a in spec.animals if a.bond is not None)
    return total


def max_hp(spec: CharacterSpec, data: GameData) -> int:
    """Maximum hit points (floored). See :func:`_hp_total`."""
    return int(_hp_total(spec, data))  # total is non-negative → int() == floor


def hp_remainder(spec: CharacterSpec, data: GameData) -> Fraction:
    """The accumulated fractional hit point not yet counted toward ``max_hp``
    (``Σ events − floor``).  Zero for single-class characters.  Derived from the
    rolls + effective CON; nothing is stored."""
    total = _hp_total(spec, data)
    return total - int(total)


# ── Play-state: current HP (damage, healing and death: aose/engine/death.py) ─

def hp_floor(spec: CharacterSpec, data: GameData) -> int:
    """The lowest current HP can read: the game's death's door floor under
    that rule (OSE -10, PB p224; Dolmenwood 0, DPB p168), else 0."""
    return data.game.deaths_door.floor if spec.ruleset.deaths_door else 0


def current_hp(spec: CharacterSpec, data: GameData) -> int:
    """Current hit points: ``max_hp − damage_taken`` floored at :func:`hp_floor`,
    plus any active state's bonus hit points.

    A weakened living character (revived or raised, PB p224) has 1 hp until
    bed rest, even if max HP rises meanwhile; a dying or dead one never reads
    above 0 (a level-up or CON boost doesn't lift them)."""
    value = max(hp_floor(spec, data), max_hp(spec, data) - spec.damage_taken)
    if spec.death_state != "alive":
        value = min(0, value)
    elif spec.weakened:
        value = min(1, value)
    elif value > 0:
        # A switched-on state's bonus hit points sit above the normal maximum
        # (aose/engine/states.py); damage spends them first.
        value += sum(v for k, v in spec.state_hp.items() if k in spec.active_states)
        value += sum(e.bonus_hp_left for e in spec.active_effects)
    return value
