"""Which catalog items an ``AppliesTo`` token list admits.

One matcher for everything that targets "these weapons / armour / shields /
ammunition": enchantments (``enchant.is_compatible``), materials
(``materials.fits``) and the loader's material checks.  Imports only models, so
the loader and any engine module can use it without a cycle.

A token is a kind wildcard (``any_weapon`` / ``any_armour`` / ``any_shield`` /
``any_ammunition``), an item id, or a group in ``item.groups``.  An item is
admitted when it matches an ``include`` token and no ``exclude`` token
(exclude wins).
"""
from __future__ import annotations

from aose.models import Ammunition, Armor, Weapon

_WILDCARDS = {"any_weapon": "weapon", "any_armour": "armor",
              "any_shield": "shield", "any_ammunition": "ammunition"}


def nature(item) -> str | None:
    """weapon / armor / shield / ammunition, or None for anything else."""
    if isinstance(item, Weapon):
        return "weapon"
    if isinstance(item, Armor):
        return "shield" if item.is_shield else "armor"
    if isinstance(item, Ammunition):
        return "ammunition"
    return None


def matches(item, token: str) -> bool:
    """Whether ``item`` matches one token (see the module docstring)."""
    if token in _WILDCARDS:
        return nature(item) == _WILDCARDS[token]
    return token == item.id or token in getattr(item, "groups", [])


def admits(item, applies_to) -> bool:
    """Whether an ``AppliesTo`` (include/exclude token lists) admits ``item``.
    A ``no_variants`` item (an energy weapon or power cell) admits nothing:
    it is never enchanted or made in another material."""
    if getattr(item, "no_variants", False):
        return False
    if any(matches(item, t) for t in applies_to.exclude):
        return False
    return any(matches(item, t) for t in applies_to.include)
