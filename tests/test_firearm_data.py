"""Black powder firearms catalogue (CC1 p26-27; spec §2-§3)."""
import pytest

from aose.engine.item_match import admits
from aose.engine.proficiency import base_weapon_id
from aose.engine.sources import content_available
from aose.models import Ammunition, AppliesTo, RuleSet, Weapon
from aose.web.settings_routes import source_adds
from tests.firearm_helpers import FIREARMS, GUNS, MECHANISMS, game_data

TYPES = {
    #    costs (matchlock, wheellock, flintlock), weight, die, ranges, min category
    "pistol": ((20, 170, 80), 20, "1d8", (25, 50, 90), "non_martial"),
    "blunderbuss": ((25, 200, 100), 45, "1d6", (10, 25, 40), "semi_martial"),
    "musket": ((30, 250, 120), 75, "1d10", (50, 100, 140), "semi_martial"),
    "heavy_musket": ((35, 300, 140), 150, "1d10", (70, 140, 210), "martial"),
}
MISFIRE = {"matchlock": (3, 6), "wheellock": (1, 2), "flintlock": (2, 4)}


def _split(cid):
    mech, kind = cid.split("_", 1)
    return mech, kind


def test_catalogue_complete():
    data = game_data()
    for cid in (*GUNS, "ammunition_pouch"):
        item = data.items[cid]
        assert item.rule == "black_powder_firearms"
        assert item.source == "carcass_crawler_1"
        assert item.no_variants and item.description


@pytest.mark.parametrize("cid", GUNS)
def test_table_values(cid):
    mech, kind = _split(cid)
    costs, weight, die, ranges, category = TYPES[kind]
    w = game_data().items[cid]
    assert isinstance(w, Weapon)
    assert w.cost_gp == costs[MECHANISMS.index(mech)]
    assert w.weight_cn == weight
    assert w.damage.variable == die and w.damage.default == "1d6"
    assert (w.range_short, w.range_medium, w.range_long) == ranges
    assert w.min_combat_category == category and w.class_list is False
    assert w.doctrine_rule == "firearms_for_clerics"
    assert w.accepts_ammo == ["black_powder"]
    assert w.misfire == MISFIRE[mech]
    assert {"loud", "reload", "missile", "misfire"} <= w.quality_ids
    assert ("point_blank" in w.quality_ids) is (kind in ("pistol", "blunderbuss"))
    assert ("spread" in w.quality_ids) is (kind == "blunderbuss")
    assert ("slow" in w.quality_ids) is (kind in ("musket", "heavy_musket"))
    assert (w.hands == 2) is (kind != "pistol")
    assert not w.melee
    assert "firearm_armour_penetration" in w.rule_text
    assert "firearm_armour_penetration" in w.rule_notes


def test_heavy_musket_never_clubs():
    data = game_data()
    for cid in GUNS:
        w = data.items[cid]
        if cid.endswith("heavy_musket"):
            assert w.club_damage is None and w.breakage is None
        else:
            assert w.club_damage == ("1d6" if cid.endswith("_musket") else "1d4")
            b = w.breakage
            assert (b.track, b.destroyable, b.repair_by, b.repair_gp, b.broken_effect) == (
                "break", False, "gunsmith", None, "cannot_fire")
            assert "1–3" in b.tip and "gunsmith" in b.tip


def test_types_share_base():
    data = game_data()
    for kind in TYPES:
        bases = {base_weapon_id(data.items[f"{m}_{kind}"]) for m in MECHANISMS}
        assert bases == {f"matchlock_{kind}"}
        assert data.items[f"matchlock_{kind}"].type_name


def test_pouch():
    p = game_data().items["ammunition_pouch"]
    assert isinstance(p, Ammunition)
    assert (p.cost_gp, p.bundle_count, p.weight_cn, p.groups) == (5, 20, 0, ["black_powder"])
    assert not p.separate_stacks and not p.unlimited


def test_new_qualities():
    q = game_data().qualities
    assert q["misfire"].param == "misfire"
    assert q["loud"].description and q["spread"].description
    assert "technician" not in q["clubbing"].description


def test_gating():
    data = game_data()
    for cid in (*GUNS, "ammunition_pouch"):
        item = data.items[cid]
        assert not content_available(item, RuleSet())
        assert not content_available(item, RuleSet(content_sources=["carcass_crawler_1"]))
        assert content_available(item, FIREARMS)


def test_source_adds_skips_rule_items():
    adds = source_adds(game_data(), "carcass_crawler_1")
    assert "Goblin" in adds and "item" not in adds


def test_no_variants():
    every_weapon = AppliesTo(include=["any_weapon", "black_powder"])
    for cid in (*GUNS, "ammunition_pouch"):
        assert not admits(game_data().items[cid], every_weapon)
