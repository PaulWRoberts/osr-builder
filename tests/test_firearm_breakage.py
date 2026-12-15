"""Firearms break when clubbing; a gunsmith repairs them at no price (spec §4)."""
import pytest

from aose.engine import items, shop
from aose.engine.attacks import attack_profiles
from tests.energy_helpers import ENERGY
from tests.energy_helpers import spec as energy_spec
from tests.firearm_helpers import FIREARMS, game_data, inst, spec


def _gp(s):
    return sum(c.count for c in s.coins if c.denom == "gp")


def test_gun_track():
    musket = inst("matchlock_musket", equip="main_hand")
    s = spec(items=[musket])
    data = game_data()
    assert items.breakage_track(musket, data) == ["intact", "broken"]
    assert items.damage_verb(musket, data) == "break"
    items.damage_weapon(s, musket.instance_id, data)
    assert musket.condition == "broken"
    assert items.next_condition(musket, data) is None
    with pytest.raises(ValueError):
        items.damage_weapon(s, musket.instance_id, data)


def test_gunsmith_repair_free():
    pistol = inst("flintlock_pistol", condition="broken")
    s = spec(items=[pistol], coins_gp=7)
    data = game_data()
    assert items.repair_cost_cp(pistol, data, FIREARMS) == 0
    items.repair_weapon(s, pistol.instance_id, data, FIREARMS)
    assert pistol.condition == "intact"
    assert _gp(s) == 7 and [c.denom for c in s.coins] == ["gp"]


def test_gunsmith_repair_needs_no_coins():
    pistol = inst("flintlock_pistol", condition="broken")
    s = spec(items=[pistol], coins_gp=0)
    items.repair_weapon(s, pistol.instance_id, game_data(), FIREARMS)
    assert pistol.condition == "intact"


def test_row_shows_gunsmith():
    data = game_data()
    broken = inst("wheellock_blunderbuss", condition="broken")
    row = shop._build_row(broken.catalog_id, 1, data, inst=broken, ruleset=FIREARMS)
    assert row.repair_by == "gunsmith" and row.repair_cost_gp is None
    intact = inst("wheellock_blunderbuss")
    row = shop._build_row(intact.catalog_id, 1, data, inst=intact, ruleset=FIREARMS)
    assert row.repair_by is None and row.repair_cost_gp is None
    assert row.damage_action == "break"
    assert "1–3" in row.damage_tip and "gunsmith" in row.damage_tip


def test_broken_cannot_fire():
    musket = inst("flintlock_musket", equip="main_hand", condition="broken")
    pouch = inst("ammunition_pouch", count=20)
    musket.loaded_ammo_id = pouch.instance_id
    rows = {r.name: r for r in attack_profiles(spec(items=[musket, pouch]), game_data())}
    gun = rows["Flintlock Musket (broken)"]
    assert gun.unloaded and gun.unloaded_label == "broken — cannot fire"
    club = rows["Flintlock Musket (club)"]
    assert not club.unloaded


def test_energy_and_material_repair_unchanged():
    data = game_data()
    pistol = inst("ion_pistol", condition="broken")
    assert items.repair_cost_cp(pistol, data, ENERGY) == 2000
    row = shop._build_row("ion_pistol", 1, data, inst=pistol, ruleset=ENERGY)
    assert row.repair_by is None and row.repair_cost_gp == 20
    sword = inst("sword", material_id="bronze", condition="bent")
    s = energy_spec(items=[sword])
    cost = items.repair_cost_cp(sword, data, s.ruleset)
    price = items.instance_price_cp(sword.model_copy(update={"condition": "intact"}), data, s.ruleset)
    assert cost == -(-price // 3) and cost > 0
    row = shop._build_row("sword", 1, data, inst=sword, ruleset=s.ruleset)
    assert row.repair_by is None and row.repair_cost_gp == cost / 100


def test_heavy_musket_unbreakable():
    data = game_data()
    for mech in ("matchlock", "wheellock", "flintlock"):
        gun = inst(f"{mech}_heavy_musket")
        assert items.breakage_for(gun, data) is None
        assert items.breakage_track(gun, data) == []
