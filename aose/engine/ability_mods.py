import random

from aose.engine.dice import roll
from aose.models import Ability
from aose.models.game import AbilityCheck, AbilityColumn, Adjustment

_MOD_TABLE = {
    3: -3,
    4: -2, 5: -2,
    6: -1, 7: -1, 8: -1,
    9: 0, 10: 0, 11: 0, 12: 0,
    13: 1, 14: 1, 15: 1,
    16: 2, 17: 2,
    18: 3,
}


def ability_modifier(score: int) -> int:
    if score < 3:
        return -3
    if score > 18:
        return 3
    return _MOD_TABLE[score]


def ability_check(score: int, check: AbilityCheck,
                  rng: random.Random | None = None) -> tuple[int, bool]:
    """A game's ability check (DPB p144): roll 1d``die``; ``auto_fail`` or
    less fails and ``auto_succeed`` or more succeeds whatever the score;
    otherwise the die plus the ability's modifier must reach ``target``.
    Returns ``(die result, success)``."""
    die = roll(f"1d{check.die}", rng)
    if die <= check.auto_fail:
        return die, False
    if die >= check.auto_succeed:
        return die, True
    return die, die + ability_modifier(score) >= check.target


def initiative_modifier(score: int) -> int:
    """DEX initiative modifier (banded; clamps below 3 and above 18)."""
    chosen = _DEX_INIT_VALUES[min(_DEX_INIT_VALUES)]
    for threshold in sorted(_DEX_INIT_VALUES):
        if score >= threshold:
            chosen = _DEX_INIT_VALUES[threshold]
    return chosen


# ── Per-ability reference tables (AOSE ability-modifier tables) ────────────
# Each column is a banded lookup: keyed by the lowest score of each band; the
# cell for a score is the entry for the greatest key <= score. Values are the
# exact book display strings (minus sign U+2212).

def _band(table: dict[int, str], score: int) -> str:
    chosen = table[min(table)]
    for threshold in sorted(table):
        if score >= threshold:
            chosen = table[threshold]
    return chosen


def column_modifier(bands: dict[int, str], score: int) -> int:
    """A modifier column's value at ``score`` as a number: ``"−2"`` (the
    tables' minus sign) → -2, ``"+1"`` → 1, ``"None"`` → 0."""
    text = str(_band(bands, score)).strip().replace("\u2212", "-").lstrip("+")
    if text.lower() in ("none", "", "—"):
        return 0
    try:
        return int(text)
    except ValueError:
        return 0


# Numeric source of truth for the DEX initiative modifier (used by the
# individual-initiative optional rule). The profile's Initiative column must
# match it; ``test_ose_profile_columns_match_numeric_tables`` guards that.
_DEX_INIT_VALUES = {3: -2, 4: -1, 9: 0, 13: 1, 18: 2}


def _fmt_init(value: int) -> str:
    if value == 0:
        return "None"
    return f"+{value}" if value > 0 else f"−{abs(value)}"  # U+2212 minus


_CHA_RETAINERS_MAX = {3: "1", 4: "2", 6: "3", 9: "4", 13: "5", 16: "6", 18: "7"}
_CHA_RETAINERS_LOYALTY = {3: "4", 4: "5", 6: "6", 9: "7", 13: "8", 16: "9", 18: "10"}


def max_retainers(cha: int) -> int:
    """Maximum retainers the hiring PC may employ (AOSE CHA table)."""
    return int(_band(_CHA_RETAINERS_MAX, cha))


def base_loyalty(cha: int) -> int:
    """Starting loyalty rating for the PC's retainers (AOSE CHA table)."""
    return int(_band(_CHA_RETAINERS_LOYALTY, cha))

_PRIME_XP = {3: "−20%", 6: "−10%", 9: "None", 13: "+5%", 16: "+10%"}

def _band_bumped(table: dict[int, str], score: int, bump: int) -> str:
    """Like ``_band`` but advances ``bump`` whole categories up the table,
    clamped to the top band. Used for the gargantua Open Doors bonus ("treated
    as the next highest STR category")."""
    thresholds = sorted(table)
    idx = 0
    for i, threshold in enumerate(thresholds):
        if score >= threshold:
            idx = i
    idx = min(idx + bump, len(thresholds) - 1)
    return table[thresholds[idx]]


def ability_table_row(columns: list[AbilityColumn], score: int, *,
                      is_prime: bool = False,
                      open_doors_category_bonus: int = 0) -> list[tuple[str, str]]:
    """Return the reference-table row for the COMPUTED ``score`` as ordered
    ``(label, value)`` cells, one per profile column. When ``is_prime`` is set
    the prime-requisite XP-modifier cell is appended. ``open_doors_category_bonus``
    advances the ``open_doors`` column that many categories up the table — the
    gargantua's "next highest STR category" rule."""
    cells = [
        (col.label,
         _band_bumped(col.bands, score, open_doors_category_bonus)
         if col.id == "open_doors" and open_doors_category_bonus
         else _band(col.bands, score))
        for col in columns
    ]
    if is_prime:
        cells.append(("XP Modifier", _band(_PRIME_XP, score)))
    return cells


def prime_requisite_xp_multiplier(score: int) -> float:
    if score <= 5:
        return 0.80
    if score <= 8:
        return 0.90
    if score <= 12:
        return 1.00
    if score <= 15:
        return 1.05
    return 1.10


def apply_racial_modifiers(base: dict[str, int], race, *,
                           include_optional: bool = False) -> dict[str, int]:
    """Return ``base`` with ``race.ability_modifiers`` applied (and, when
    ``include_optional`` is set, ``race.optional_ability_modifiers`` on top),
    each score clamped to ``[3, 18]``.

    The input dict is not mutated. Callers decide whether to apply (Advanced
    only) and whether the optional human_racial_abilities rule is active; this
    helper does not consult the ruleset.
    """
    result = dict(base)
    deltas: dict = {}
    for ability, delta in race.ability_modifiers.items():
        key = ability.value if hasattr(ability, "value") else ability
        deltas[key] = deltas.get(key, 0) + delta
    if include_optional:
        for ability, delta in race.optional_ability_modifiers.items():
            key = ability.value if hasattr(ability, "value") else ability
            deltas[key] = deltas.get(key, 0) + delta
    for key, delta in deltas.items():
        result[key] = max(3, min(18, result.get(key, 0) + delta))
    return result


def ability_warnings(abilities: dict[str, int]) -> dict:
    """Non-blocking creation warnings derived purely from ability scores.

    * ``subpar``   — True when the set may be rolled again: every score is
                     lower than 9, or two or more scores are lower than 7.
                     These are the only start-over conditions.
    * ``all_low``  — True when every score is lower than 9.
    * ``very_low`` — the names of abilities that rolled lower than 7.

    Advisory only; nothing here blocks character creation.
    """
    all_low = all(v < 9 for v in abilities.values())
    very_low = [name for name, v in abilities.items() if v < 7]
    subpar = all_low or len(very_low) >= 2
    return {"subpar": subpar, "all_low": all_low, "very_low": very_low}


class AdjustmentError(ValueError):
    """Raised when a proposed ability-score adjustment violates the rules."""


def adjustable_abilities(classes, rules: Adjustment) -> dict:
    """Return ``{'raisable': set[str], 'lowerable': set[str]}`` for the selected
    classes.

    * raisable  = union of every class's prime requisites.
    * lowerable = ``rules.lowerable`` minus the raisable set minus the union of every
      class's ``non_reducible_abilities``.
    """
    raisable: set[str] = set()
    non_reducible: set[str] = set()
    for cls in classes:
        raisable |= {a.value for a in cls.prime_requisites}
        non_reducible |= {a.value for a in cls.non_reducible_abilities}
    lowerable = {a.value for a in rules.lowerable} - raisable - non_reducible
    return {"raisable": raisable, "lowerable": lowerable}


def ability_floor(ability: str, classes, floor: int) -> int:
    """The lowest a lowered ability may reach: ``max(floor, highest class
    requirement for that ability)``."""
    reqs = [cls.ability_requirements.get(Ability(ability), 0) for cls in classes]
    return max(floor, max(reqs, default=0))


def validate_ability_adjustments(post_racial: dict, classes,
                                 adjustments: dict, rules: Adjustment) -> None:
    """Raise ``AdjustmentError`` unless every rule holds:

    * raised abilities ⊆ raisable; lowered ⊆ lowerable
    * each lowered amount is even (−2 per +1, from a single score)
    * ``lowered_total == 2 * raised_total`` (exact, no waste)
    * each lowered post-value ≥ ``max(rules.floor, class requirement)``
    * each raised post-value ≤ ``rules.raise_cap``
    """
    adj = adjustable_abilities(classes, rules)
    raised = {a: d for a, d in adjustments.items() if d > 0}
    lowered = {a: -d for a, d in adjustments.items() if d < 0}  # positive amounts

    bad_raise = set(raised) - adj["raisable"]
    if bad_raise:
        raise AdjustmentError(
            f"Cannot raise non-prime-requisite abilities: {sorted(bad_raise)}"
        )
    bad_lower = set(lowered) - adj["lowerable"]
    if bad_lower:
        raise AdjustmentError(f"Cannot lower abilities: {sorted(bad_lower)}")

    odd_lowers = sorted(a for a, amt in lowered.items() if amt % 2 != 0)
    if odd_lowers:
        raise AdjustmentError(
            "Each lowered ability must drop by an even amount "
            f"(2 points buys 1 raise): {odd_lowers}."
        )

    raised_total = sum(raised.values())
    lowered_total = sum(lowered.values())
    if lowered_total != 2 * raised_total:
        raise AdjustmentError(
            "Must lower exactly 2 points for every 1 raised (no waste): "
            f"lowered {lowered_total}, raised {raised_total}."
        )

    for ability, amount in lowered.items():
        new_value = post_racial[ability] - amount
        floor = ability_floor(ability, classes, rules.floor)
        if new_value < floor:
            raise AdjustmentError(
                f"{ability} may not drop below {floor} (would be {new_value})."
            )
    for ability, amount in raised.items():
        new_value = post_racial[ability] + amount
        if new_value > rules.raise_cap:
            raise AdjustmentError(
                f"{ability} may not exceed {rules.raise_cap} (would be {new_value})."
            )


def apply_ability_adjustments(scores: dict, adjustments: dict) -> dict:
    """Return ``scores`` with ``adjustments`` added per key. No clamping —
    validation has already bounded the result. Input is not mutated."""
    result = dict(scores)
    for ability, delta in adjustments.items():
        result[ability] = result.get(ability, 0) + delta
    return result
