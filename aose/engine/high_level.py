"""High-level play (PB p93): advancement beyond 14th level, up to 36th.

Only classes whose standard maximum is 14th level advance further; demihuman
classes (``race_locked``) and race-based level caps are untouched. A demihuman
*race* with a human class reaches 36th only when Lifting demihuman restrictions
is also on (that rule removes the race cap; this one raises the class's).

Per-level XP and HP past 14th come from the class's ``high_level`` block (the
PB's High-Level Advancement table, core classes only). A class without one
takes the derived rule, which reproduces 12 of the table's 13 rows exactly:

* XP per level = the class's last XP step (13th → 14th level);
* HP per level = its flat ``hp_after_name_level``.

(The druid is the exception the table overrides: its OSE steps jump to 750,000
at the top, the PB gives 150,000.)

Saves, spell slots, mental powers and the like stay at their 14th-level values
(the PB leaves new abilities to the referee). THAC0 continues the High-Level
Attack Table: it improves every 3 / 4 / 5 levels for martial / semi-martial /
non-martial classes, down to a floor of 2. Martial characters also gain extra
attacks per round at 20th, 25th and 30th level.
"""
from __future__ import annotations

from aose.models import CharClass, ClassLevelData

HIGH_LEVEL_MAX = 36
STANDARD_MAX = 14

# THAC0 by attack band (PB p93, "hit AC 0" column): band = (level-1) // period.
_THAC0_BANDS = (19, 17, 14, 12, 10, 8, 6, 4, 2)
# Martial classes: attacks per round from these levels (PB p93).
_MARTIAL_ATTACKS = ((30, 4), (25, 3), (20, 2))


def extends(cls: CharClass) -> bool:
    """Whether High-level play lets this class advance past 14th level."""
    return (cls.race_locked is None and cls.max_level == STANDARD_MAX
            and STANDARD_MAX in cls.progression and STANDARD_MAX - 1 in cls.progression)


def xp_per_level(cls: CharClass) -> int:
    """Additional XP needed for each level beyond 14th."""
    if cls.high_level is not None:
        return cls.high_level.xp_per_level
    return (cls.progression[STANDARD_MAX].xp_required
            - cls.progression[STANDARD_MAX - 1].xp_required)


def hp_per_level(cls: CharClass) -> int:
    """Flat hit points gained for each level beyond 14th (no CON modifier)."""
    if cls.high_level is not None:
        return cls.high_level.hp_per_level
    return cls.hp_after_name_level


def _thac0_period(cls: CharClass) -> int:
    """Levels per THAC0 improvement: 3 martial, 4 semi-martial, 5 non-martial.
    The same derivation as ``proficiency.combat_category`` (which imports this
    module, so it is not imported back)."""
    levels = sorted(cls.progression)
    if not levels:
        return 5
    base = cls.progression[levels[0]].thac0
    for lvl in levels[1:]:
        if cls.progression[lvl].thac0 < base:
            return min(5, max(3, lvl - 1))
    return 5


def _band_thac0(level: int, period: int) -> int:
    return _THAC0_BANDS[min((level - 1) // period, len(_THAC0_BANDS) - 1)]


def level_row(cls: CharClass, level: int) -> ClassLevelData | None:
    """The class's progression row for ``level``: the table row when there is
    one, a synthesised row past 14th for a class that extends, else None.

    Callers decide whether ``level`` is reachable (the rule being on); this only
    describes it."""
    row = cls.progression.get(level)
    if row is not None or level <= STANDARD_MAX or level > HIGH_LEVEL_MAX or not extends(cls):
        return row
    top = cls.progression[STANDARD_MAX]
    period = _thac0_period(cls)
    # Continue from the class's own 14th-level THAC0 by the table's deltas.
    drop = _band_thac0(STANDARD_MAX, period) - _band_thac0(level, period)
    return top.model_copy(update={
        "xp_required": top.xp_required + (level - STANDARD_MAX) * xp_per_level(cls),
        "thac0": max(2, top.thac0 - drop),
    })


def class_max_level(cls: CharClass, high_level_play: bool) -> int:
    """The class's own maximum level (before any race cap)."""
    if high_level_play and extends(cls):
        return HIGH_LEVEL_MAX
    return cls.max_level


def attacks_per_round(cls: CharClass, level: int) -> int:
    """Attacks per round for a class at ``level``: extra for martial classes at
    20th, 25th and 30th level, else 1."""
    if level < _MARTIAL_ATTACKS[-1][0]:
        return 1
    if _thac0_period(cls) != 3:
        return 1
    return next(n for lvl, n in _MARTIAL_ATTACKS if level >= lvl)
