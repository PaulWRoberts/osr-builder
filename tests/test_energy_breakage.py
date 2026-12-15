"""Breakage decoupled from materials; energy guns break when clubbing
(spec §8)."""
import pytest

from aose.engine import items, shop
from aose.models import RuleSet
from tests.energy_helpers import ENERGY, game_data, inst, spec


def test_gun_track():
    pistol = inst("ion_pistol", equip="main_hand")
    s = spec(items=[pistol])
    assert items.breakage_track(pistol, game_data()) == ["intact", "broken"]
    items.damage_weapon(s, pistol.instance_id, game_data())
    assert pistol.condition == "broken"
    assert items.next_condition(pistol, game_data()) is None
    with pytest.raises(ValueError):
        items.damage_weapon(s, pistol.instance_id, game_data())


@pytest.mark.parametrize("rules", [ENERGY, RuleSet(energy_weapons=True,
                                                   energy_weapon_availability="exceptional")])
def test_gun_repair_fixed(rules):
    rifle = inst("laser_rifle", condition="broken")
    s = spec(items=[rifle], ruleset=rules, coins_gp=25)
    assert items.repair_cost_cp(rifle, game_data(), rules) == 2000
    items.repair_weapon(s, rifle.instance_id, game_data(), rules)
    assert rifle.condition == "intact"
    assert sum(c.count for c in s.coins if c.denom == "gp") == 5


def test_gun_broken_effect():
    pistol = inst("plasma_pistol", condition="broken")
    w = items.effective_item(pistol, game_data())
    assert w.cannot_fire and w.attack_adjust == 0 and not w.halve_damage
    assert any("cannot fire" in n for n in w.notes)


def test_gun_tip_on_row():
    pistol = inst("ion_pistol")
    row = shop._build_row("ion_pistol", 1, game_data(), inst=pistol, ruleset=ENERGY)
    assert row.damage_action == "break"
    assert row.damage_tip == game_data().items["ion_pistol"].breakage.tip


def test_blades_unbreakable():
    assert items.breakage_track(inst("ion_sword"), game_data()) == []


def test_bronze_sword_unchanged():
    sword = inst("sword", material_id="bronze")
    data = game_data()
    assert items.breakage_track(sword, data) == ["intact", "bent", "broken", "destroyed"]
    assert items.damage_verb(sword, data) == "bend"
    assert items.damage_tip(sword, data) == items.DAMAGE_TIPS["bend"]
