"""Shared helpers for the black powder firearms (CC1 pp. 24-27) tests."""
from aose.models import RuleSet
from tests.energy_helpers import game_data, inst  # noqa: F401  (re-exported)
from tests.energy_helpers import spec as _spec

# Firearms on, Issue 1's own content (goblin, hephaestan, ...) off.
FIREARMS = RuleSet(black_powder_firearms=True)

MECHANISMS = ("matchlock", "wheellock", "flintlock")
TYPES = ("pistol", "blunderbuss", "musket", "heavy_musket")
GUNS = tuple(f"{m}_{t}" for t in TYPES for m in MECHANISMS)


def spec(class_id: str = "fighter", items=(), ruleset: RuleSet = FIREARMS, **kw):
    return _spec(class_id=class_id, items=items, ruleset=ruleset, **kw)
