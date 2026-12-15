"""Energy weapons catalogue (CC2 p26-27; spec §2)."""
import pytest

from aose.data.loader import GameData
from aose.models import Ammunition, Weapon
from aose.web.settings_routes import source_adds
from tests.energy_helpers import DATA_DIR, game_data

ENERGIES = {"ion": (1, "Ion"), "plasma": (2, "Plasma"), "laser": (3, "Laser")}
TYPES = {
    #          costs (ion, plasma, laser), weight, die, ranges, min category, class_list
    "dagger": ((15, 45, 150), 10, "1d4", None, "non_martial", True),
    "staff": ((25, 75, 250), 20, "1d6", None, "non_martial", True),
    "sword": ((35, 105, 350), 15, "1d8", None, "non_martial", True),
    "pistol": ((25, 75, 250), 20, "1d6", (50, 100, 150), "non_martial", False),
    "carbine": ((40, 120, 400), 50, "1d8", (70, 140, 210), "semi_martial", False),
    "rifle": ((60, 180, 600), 120, "1d10", (80, 160, 240), "martial", False),
}
CELLS = ["electric_cell", "fusion_cell", "void_cell"]
WEAPON_IDS = [f"{e}_{t}" for e in ENERGIES for t in TYPES]


def test_catalogue_complete():
    data = game_data()
    for cid in WEAPON_IDS + CELLS:
        item = data.items[cid]
        assert item.rule == "energy_weapons"
        assert item.source == "carcass_crawler_2"
        assert item.no_variants
        assert item.availability == "energy_weapon_availability"
        assert item.description


@pytest.mark.parametrize("cid", WEAPON_IDS)
def test_table_values(cid):
    energy, kind = cid.split("_")
    costs, weight, die, ranges, category, class_list = TYPES[kind]
    w = game_data().items[cid]
    assert isinstance(w, Weapon)
    assert w.cost_gp == costs[list(ENERGIES).index(energy)]
    assert w.weight_cn == weight
    assert w.damage.variable == die and w.damage.default == "1d6"
    assert (w.range_short, w.range_medium, w.range_long) == (ranges or (None, None, None))
    value, label = ENERGIES[energy]
    assert (w.built_in_bonus.value, w.built_in_bonus.label) == (value, label)
    assert w.min_combat_category == category
    assert w.class_list is class_list
    assert w.accepts_ammo == ["power_cell"]
    if class_list:   # blades count as their mundane weapon
        assert w.base_weapon == kind and w.melee and not w.ranged
        assert w.breakage is None and not w.rule_text
    else:            # guns share one proficiency per type, break when clubbing
        assert w.base_weapon == (None if energy == "ion" else f"ion_{kind}")
        assert w.type_name == f"Energy {kind}"
        assert w.club_damage == ("1d6" if kind == "rifle" else "1d4")
        assert w.breakage.track == "break" and not w.breakage.destroyable
        assert w.breakage.repair_gp == 20 and w.breakage.broken_effect == "cannot_fire"
        assert "set_to_stun" in w.rule_text
    assert ("point_blank" in w.quality_ids) is (kind == "pistol")
    assert (w.hands == 2) is (kind in ("staff", "carbine", "rifle"))
    assert ("slow" in w.quality_ids) is (kind == "staff")


def test_cells():
    data = game_data()
    expected = {"electric_cell": (10, 15, False), "fusion_cell": (15, 30, False),
                "void_cell": (250, 1, True)}
    for cid, (cost, bundle, unlimited) in expected.items():
        c = data.items[cid]
        assert isinstance(c, Ammunition)
        assert (c.cost_gp, c.bundle_count, c.unlimited) == (cost, bundle, unlimited)
        assert c.separate_stacks and c.groups == ["power_cell"] and c.weight_cn == 0


def test_new_qualities():
    q = game_data().qualities
    assert q["clubbing"].param == "damage"
    assert q["point_blank"].description


def test_breakage_needs_no_variants(tmp_path):
    import shutil
    shutil.copytree(DATA_DIR, tmp_path / "data")
    path = tmp_path / "data" / "equipment" / "energy_weapons.yaml"
    text = path.read_text(encoding="utf-8")
    head, tail = text.split("- id: ion_pistol", 1)   # a gun: it declares breakage
    tail = tail.replace("no_variants: true", "no_variants: false", 1)
    path.write_text(head + "- id: ion_pistol" + tail, encoding="utf-8")
    with pytest.raises(ValueError, match="no_variants"):
        GameData.load(tmp_path / "data")


def test_source_adds_skips_rule_items():
    adds = source_adds(game_data(), "carcass_crawler_2")
    assert "Wood Elf" in adds and "item" not in adds
