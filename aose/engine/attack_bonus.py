from aose.data.loader import GameData
from aose.models import CharacterSpec

from .magic import active_modifiers, apply_modifiers
from . import monster_stats
from .saves import _level_data


def thac0(spec: CharacterSpec, data: GameData) -> int:
    best = 20
    if spec.monster is not None:      # a monster (normal-human retainer)
        best = monster_stats.monster_attack(data.monsters[spec.monster.monster_id], data).thac0
    for entry in spec.classes:
        cls = data.classes[entry.class_id]
        ld = _level_data(cls, entry.level)
        if ld.thac0 < best:
            best = ld.thac0
    return apply_modifiers(best, active_modifiers(spec, data), "thac0")


def attack_bonus(spec: CharacterSpec, data: GameData) -> int:
    return 19 - thac0(spec, data)


def attack_matrix_row(thac0_value: int) -> list[tuple[int, int]]:
    """The attack-matrix row for a THAC0 (PB p245): ``[(ac, roll)]`` for AC 9 down to -3.

    Each entry is ``THAC0 - AC`` clamped to 2..20 (a natural 1 always misses, a 20 always hits).
    """
    return [(ac, min(20, max(2, thac0_value - ac))) for ac in range(9, -4, -1)]


def weapon_matrix_row(thac0_value: int, to_hit_thac0: int) -> list[tuple[int, int]]:
    """The natural d20 roll a weapon needs against AC 9 down to -3 (PB p239, p245).

    The attacker rolls 1d20, applies modifiers, then looks the result up in the
    matrix row for their own THAC0. So the modifier (``thac0_value -
    to_hit_thac0``) comes off the row's entry, not off the THAC0: a +2 weapon on
    the THAC0 19 row needs 18 against AC -3 (entry 20). Clamped to 2..20, as a
    natural 1 always misses and a natural 20 always hits."""
    mod = thac0_value - to_hit_thac0
    return [(ac, min(20, max(2, roll - mod))) for ac, roll in attack_matrix_row(thac0_value)]
