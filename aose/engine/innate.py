"""Innate limited-use abilities (CC3): breath weapons, fungal spores, and chosen
spell-granting options (Fiendish Gifts). The non-caster analogue of the mental-
power pool — a per-ability counter, renewed by its period (``use_limit``):
a rest, a Level gained, by hand, or never.

Cycle-free: imports models, loader, and ``iter_reached`` from features (which
imports only models/loader/magic). Never imported by features.py.
"""
from __future__ import annotations

from dataclasses import dataclass

from aose.data.loader import GameData
from aose.models import CharacterSpec, DailyUses, Period
from aose.engine.features import iter_reached


class InnateError(Exception):
    """Raised on an invalid innate-use operation (unknown id, over/under flow)."""


@dataclass
class InnateAbility:
    id: str
    name: str
    text: str
    source: str
    spell_id: str | None
    max_uses: int
    used: int
    remaining: int
    # How the uses come back (``Period``): "day" on a rest, "level" on a Level
    # gained, "week"/"year" by hand, "ever" never.
    period: str = "day"
    # The Level the uses are reckoned at (the granting class's, or the
    # character's for a kindred ability); None for a monster's.
    level: int | None = None


def use_limit(daily_uses: DailyUses, level: int | None) -> tuple[int, Period]:
    """(uses, period) at ``level``: the reached ``period_by_level`` band, else the
    per-day count (``per_day_by_level`` band, ``scales_with_level``, ``per_day``)."""
    lvl = level or 1
    if daily_uses.period_by_level:
        bands = [n for n in daily_uses.period_by_level if n <= lvl]
        if bands:
            band = daily_uses.period_by_level[max(bands)]
            return band.uses, band.per
    if daily_uses.per_day_by_level:
        thresholds = [n for n in daily_uses.per_day_by_level if n <= lvl]
        if thresholds:
            return daily_uses.per_day_by_level[max(thresholds)], "day"
    if daily_uses.scales_with_level:
        return max(1, lvl), "day"
    return daily_uses.per_day, "day"


def innate_abilities(spec: CharacterSpec, data: GameData) -> list[InnateAbility]:
    """Every reached feature/option carrying ``daily_uses``, with resolved max
    uses and the character's spent count. Ordered by appearance in iter_reached.
    An ability reached more than once (a repeatable option chosen again, or by
    both kindred and class) is one ability whose uses double on each duplicate:
    2 copies 2x, 3 copies 4x (a duplicate rune, DPB p92; ruling A82)."""
    by_id: dict[str, InnateAbility] = {}
    for feat, level, src in iter_reached(spec, data):
        du = getattr(feat, "daily_uses", None)
        if du is None:
            continue
        mx, period = use_limit(du, level)
        seen = by_id.get(feat.id)
        if seen is not None:
            seen.max_uses *= 2
            continue
        by_id[feat.id] = InnateAbility(
            id=feat.id, name=feat.name, text=feat.text, source=src,
            spell_id=getattr(feat, "spell_id", None),
            max_uses=mx, used=0, remaining=0, period=period, level=level,
        )
    for ab in by_id.values():
        ab.used = min(spec.innate_uses.get(ab.id, 0), ab.max_uses)
        ab.remaining = max(0, ab.max_uses - ab.used)
    return list(by_id.values())


def is_magical(spec: CharacterSpec, data: GameData, ability_id: str) -> bool:
    """Whether the reached feature or option ``ability_id`` is of a magical
    nature (``magical`` in the data: glamours, runes, enchantments; DPB p119)."""
    return any(feat.id == ability_id and getattr(feat, "magical", False)
               for feat, _level, _src in iter_reached(spec, data))


def _ability_max(spec: CharacterSpec, data: GameData, ability_id: str) -> int:
    for ab in innate_abilities(spec, data):
        if ab.id == ability_id:
            return ab.max_uses
    raise InnateError(f"No innate ability {ability_id!r}")


def spend_innate(spec: CharacterSpec, ability_id: str,
                 data: GameData | None = None) -> CharacterSpec:
    """Increment one use; raise if already at max. ``data`` is required to know
    the max — callers on the live sheet pass the loaded GameData."""
    if data is None:
        raise InnateError("spend_innate requires GameData to resolve the max")
    mx = _ability_max(spec, data, ability_id)
    used = spec.innate_uses.get(ability_id, 0)
    if used >= mx:
        raise InnateError(f"{ability_id!r} has no uses remaining")
    new = dict(spec.innate_uses)
    new[ability_id] = used + 1
    return spec.model_copy(update={"innate_uses": new})


def restore_innate(spec: CharacterSpec, ability_id: str) -> CharacterSpec:
    """Decrement one use (floor 0); drops the key at 0."""
    used = spec.innate_uses.get(ability_id, 0)
    new = dict(spec.innate_uses)
    if used <= 1:
        new.pop(ability_id, None)
    else:
        new[ability_id] = used - 1
    return spec.model_copy(update={"innate_uses": new})


def reset_innate(spec: CharacterSpec, data: GameData | None = None,
                 periods: tuple[str, ...] = ("day",)) -> CharacterSpec:
    """A rest (``periods=("day",)``): clear the counters of abilities whose uses
    come back each ``periods`` period, and of ids the character no longer
    reaches; week, Level, year and once-ever uses stay spent. Without
    ``data`` every counter is cleared."""
    if data is None:
        return spec.model_copy(update={"innate_uses": {}})
    period_of = {ab.id: ab.period for ab in innate_abilities(spec, data)}
    kept = {k: v for k, v in spec.innate_uses.items()
            if k in period_of and period_of[k] not in periods}
    return spec.model_copy(update={"innate_uses": kept})


def level_counters_renewed(before: list[InnateAbility], spec: CharacterSpec,
                           data: GameData) -> dict[str, int]:
    """``spec.innate_uses`` after a Level gain: the counters of abilities that
    were once per Level (``before``, read before the gain) and whose Level rose
    are cleared."""
    now = {ab.id: ab.level for ab in innate_abilities(spec, data)}
    renewed = {ab.id for ab in before
               if ab.period == "level" and now.get(ab.id) != ab.level}
    return {k: v for k, v in spec.innate_uses.items() if k not in renewed}
