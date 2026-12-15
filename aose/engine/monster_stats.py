"""Derive monster / normal-human combat stats from Hit Dice via table lookup.

Cycle-free: imports only the loader's GameData type. The single home for
"given HD, what are the THAC0 / attack bonus / saving throws". AC is stored
descending; ascending is the 19-minus convention used across the app.
"""
from __future__ import annotations

import re

from pydantic import BaseModel

from aose.data.loader import GameData


class AttackStats(BaseModel):
    thac0: int
    attack_bonus: int


def ascending_ac(descending: int) -> int:
    """AOSE descending→ascending AC: AAC = 19 − descending (AC 9 → 10, 7 → 12)."""
    return 19 - descending


# Attack-matrix bands in ascending order, each as (lower_exclusive, key).
# A band covers HD strictly greater than `lower` up to the next band's lower:
# "7+_to_9" holds 7+x, 8, 8+x and 9 (the matrix prints "7+ to 9" as one row).
_ATTACK_BANDS = [
    (1, "1+_to_2"), (2, "2+_to_3"), (3, "3+_to_4"), (4, "4+_to_5"),
    (5, "5+_to_6"), (6, "6+_to_7"), (7, "7+_to_9"), (9, "9+_to_11"),
    (11, "11+_to_13"), (13, "13+_to_15"), (15, "15+_to_17"),
    (17, "17+_to_19"), (19, "19+_to_21"), (21, "21+"),
]
# "4", "4+1", "2+", "1-1", "6**": whole dice, then a bonus or penalty.
_RATING = re.compile(r"^(\d+)\s*(?:([+-])\s*\d*)?\s*\**$")


def hd_to_attack_band(hd: str) -> str:
    """Map an HD-rating string to an attack-matrix band key.

    "NH" → nh; "½"/"0"/"1"/"1-1" → up_to_1; otherwise the band whose range
    holds the HD: a plain N (or N−x) sits at the top of its band, N+x just
    above N ("9" → 7+_to_9, "9+2" → 9+_to_11).
    """
    s = str(hd).strip()
    if s.upper() == "NH":
        return "nh"
    if s in ("½", "1/2", "0", "<1"):
        return "up_to_1"
    m = _RATING.match(s)
    if m is None:
        raise ValueError(f"Hit Dice {hd!r} are not a rating like 4, 4+1 or 3*")
    base, has_plus = int(m.group(1)), m.group(2) == "+"
    # "N+x" is more than N; a plain "N" (or "N-x") is more than N-1.
    lower = base if has_plus else base - 1
    band = "up_to_1"
    for lo, key in _ATTACK_BANDS:
        if lo <= lower:
            band = key
    return band


def attack_for_hd(hd: str, data: GameData) -> AttackStats:
    row = data.monster_attack_matrix[hd_to_attack_band(hd)]
    return AttackStats(thac0=row["thac0"], attack_bonus=row["attack_bonus"])


# Save bands: (inclusive_upper, key). "NH" handled separately.
_SAVE_BANDS = [
    (3, "1-3"), (6, "4-6"), (9, "7-9"), (12, "10-12"),
    (15, "13-15"), (18, "16-18"), (21, "19-21"),
]


def _save_band(save_as_hd: int | str) -> str:
    if str(save_as_hd).upper() == "NH":
        return "nh"
    n = int(save_as_hd)
    for upper, key in _SAVE_BANDS:
        if n <= upper:
            return key
    return "22+"


def saves_for_hd(save_as_hd: int | str, data: GameData) -> dict[str, int]:
    return dict(data.monster_saves[_save_band(save_as_hd)])


def monster_saves(monster, data: GameData) -> dict[str, int]:
    """A stat block's saves: printed (DPB p134), else the monster table's at
    its save-as rating."""
    if monster.saves is not None:
        return dict(monster.saves)
    return saves_for_hd(monster.save_as_hd, data)


def monster_attack(monster, data: GameData) -> AttackStats:
    """A stat block's THAC0 / attack bonus: printed (THAC0 = 19 - bonus, as
    the animals'), else its ``attack_as_hd`` row when set (the normal human
    attacks as "NH"), else its Hit Dice's."""
    if monster.attack_bonus is not None:
        return AttackStats(thac0=19 - monster.attack_bonus, attack_bonus=monster.attack_bonus)
    return attack_for_hd(monster.attack_as_hd or monster.hd, data)


def monster_hit_dice(hd: str) -> str:
    """Dice for a monster's hit points from its HD rating: ½ HD is 1d4 (RB),
    N HD is Nd8, and "N+x" adds x."""
    s = str(hd).strip()
    if s in ("½", "1/2"):
        return "1d4"
    base, _, plus = s.partition("+")
    return f"{int(base)}d8" + (f"+{int(plus)}" if plus else "")
