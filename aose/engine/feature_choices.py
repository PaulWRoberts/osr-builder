"""Rolling and validating CC3 feature choices. Cycle-free: imports ``random``
and the choice models only."""
import random as _random
from collections.abc import Collection, Iterable

from aose.models import CharClass, FeatureChoice, Race


class ChoiceError(Exception):
    """Raised when a submitted choice is invalid (wrong count, a duplicate of a
    non-repeatable option, or an unknown option id)."""


def _band_lookup(table: dict[int, int], key: int) -> int:
    candidates = [k for k in table if k <= key]
    return table[max(candidates)] if candidates else 0


def effective_pick(group: FeatureChoice, level: int) -> int:
    """Total picks allowed for ``group`` at ``level`` — the banded
    ``pick_by_level`` value if set, else the flat ``pick``."""
    if group.pick_by_level:
        return _band_lookup(group.pick_by_level, level)
    return group.pick


def taken_options(group: FeatureChoice, owners: Iterable[Race | CharClass],
                  selections: dict[str, list[str]]) -> set[str]:
    """The non-repeatable option ids already chosen in every group of
    ``owners`` that shares ``group.options_from`` (a shared table is drawn
    without repeats across kindred and class), or, for a group with no table,
    in ``group`` itself."""
    if group.options_from is None:
        sharing = [group]
    else:
        sharing = [g for owner in owners for g in owner.feature_choices
                   if g.options_from == group.options_from]
    taken: set[str] = set()
    for g in sharing:
        once = {o.id for o in g.options if not o.repeatable}
        taken |= once & set(selections.get(g.id, []))
    return taken


def roll_choice(group: FeatureChoice, rng: _random.Random | None = None,
                pick: int | None = None, taken: Collection[str] = ()) -> list[str]:
    """Pick options using their table weights, rerolling duplicates: removing a
    selected option is equivalent to rerolling duplicate outcomes. A
    ``repeatable`` option stays on the table, so it may come up again.
    Equal-weight tables without a repeatable option retain the original
    uniform sampling behavior. Options in ``taken`` are off the table; when
    too few remain for the roll it raises ``ChoiceError``."""
    _rng = rng or _random.Random()
    want = group.pick if pick is None else pick
    pool = [o for o in group.options if o.id not in taken]
    repeats = any(o.repeatable for o in pool)
    if taken and (not pool or (not repeats and len(pool) < want)):
        raise ChoiceError(f"No {group.name} left to roll")
    ids = [o.id for o in pool]
    k = want if repeats else min(want, len(ids))
    if not repeats and len({o.roll_weight for o in pool}) <= 1:
        return _rng.sample(ids, k)
    remaining = list(pool)
    chosen = []
    for _ in range(k):
        if not remaining:
            break
        option = _rng.choices(remaining, weights=[o.roll_weight for o in remaining], k=1)[0]
        chosen.append(option.id)
        if not option.repeatable:
            remaining.remove(option)
    return chosen


def validate_choice(group: FeatureChoice, chosen: list[str],
                    pick: int | None = None, taken: Collection[str] = ()) -> None:
    """Raise ``ChoiceError`` unless ``chosen`` is exactly ``pick`` (or
    ``group.pick``) valid option ids, distinct except for ``repeatable``
    options, none of them in ``taken`` (chosen already from a shared table)."""
    want = group.pick if pick is None else pick
    ids = {o.id for o in group.options}
    if len(chosen) != want:
        raise ChoiceError(
            f"{group.name}: choose exactly {want} (got {len(chosen)})."
        )
    repeatable = {o.id for o in group.options if o.repeatable}
    once = [c for c in chosen if c not in repeatable]
    if len(set(once)) != len(once):
        raise ChoiceError(f"{group.name}: choices must be distinct.")
    bad = [c for c in chosen if c not in ids]
    if bad:
        raise ChoiceError(f"{group.name}: unknown option(s) {bad}.")
    clash = [c for c in chosen if c in taken]
    if clash:
        raise ChoiceError(f"{group.name}: already taken {clash}.")
