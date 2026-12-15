"""WeaponAllowance: one question, "may these classes use this weapon?", with
"any weapon" kept as any (spec §9)."""
from aose.engine.proficiency import WeaponAllowance, allowed_weapon_ids
from aose.models import RuleSet, Weapon
from tests.energy_helpers import game_data


def _allowance(*class_ids, ruleset=None) -> WeaponAllowance:
    data = game_data()
    return allowed_weapon_ids([data.classes[c] for c in class_ids], data, ruleset)


def test_any_weapon_admits_unknown_new_weapon():
    new = Weapon(id="zz_new", item_type="weapon", name="Zz", category="weapons", cost_gp=1)
    assert _allowance("fighter").allows(new)


def test_list_class():
    w = game_data().items
    mu = _allowance("magic_user")
    assert mu.allows(w["dagger"]) and not mu.allows(w["sword"]) and not mu.allows(w["staff"])
    assert _allowance("magic_user", ruleset=RuleSet(optional_staves=True)).allows(w["staff"])


def test_quality_class():
    w = game_data().items
    cleric = _allowance("cleric")
    assert cleric.allows(w["mace"]) and not cleric.allows(w["sword"])


def test_union_multiclass():
    w = game_data().items
    both = _allowance("magic_user", "cleric")
    assert both.allows(w["dagger"]) and both.allows(w["mace"]) and not both.allows(w["sword"])


def test_no_profiles_allows_nothing():
    assert not allowed_weapon_ids([], game_data()).allows(game_data().items["dagger"])


def test_listed_property():
    assert _allowance("fighter").listed == "all"
    assert _allowance("magic_user").listed == frozenset({"dagger"})
