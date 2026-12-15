"""Phase-2 bulk magic-item import: load-and-spot-check against real data."""
import random

import pytest

from aose.data.loader import GameData
from aose.models import MagicItem
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def test_gear_preserves_referenced_ids(data):
    for gid in ("torch", "crowbar", "lantern", "waterskin", "thieves_tools"):
        assert gid in data.items
    assert data.items["torch"].weight_cn == 0        # gear weight not tracked
    assert data.items["torch"].bundle_count == 6     # sold in sets of 6


def test_gear_has_descriptions(data):
    assert data.items["crowbar"].description
    assert "prying open doors" in data.items["crowbar"].description.lower()


def test_gear_adds_new_markdown_items(data):
    for gid in ("garlic", "grappling_hook", "holy_symbol", "wolfsbane", "pole_10ft"):
        assert gid in data.items


def test_containers_have_descriptions(data):
    bp = data.items["backpack"]
    assert "400 coins" in (bp.description or "")
    assert data.items["bag_of_holding"].magic is True


def test_armour_shield_enchantments(data):
    e = data.enchantments
    assert e["armour_plus_3"].kind == "armor" and e["armour_plus_3"].magic_bonus == 3
    assert e["shield_plus_2"].kind == "shield" and e["shield_plus_2"].magic_bonus == 2
    assert e["cursed_armour_minus_1"].magic_bonus == -1
    assert e["cursed_armour_minus_1"].cursed is True
    ac9 = e["cursed_armour_ac_9"]
    assert ac9.cursed is True
    assert ac9.modifiers[0].target == "ac" and ac9.modifiers[0].op == "set"
    assert ac9.modifiers[0].value == 9


def test_sword_enchantments(data):
    e = data.enchantments
    assert e["short_sword_of_quickness"].magic_bonus == 2
    assert e["short_sword_of_quickness"].applies_to.include == ["short_sword"]
    vsdrag = e["sword_plus_1_vs_dragons"]
    assert vsdrag.magic_bonus == 1 and vsdrag.conditional_bonus.bonus == 2
    assert e["sword_minus_1_berserker"].cursed is True
    assert e["sword_minus_1_berserker"].magic_bonus == -1
    assert e["sword_energy_drain"].charge_dice == "1d4+4"
    assert e["sword_nine_lives_stealer"].max_charges == 9
    assert e["sword_holy_avenger"].modifiers[0].target == "save:spells"
    assert e["sword_holy_avenger"].modifiers[0].value == 4
    assert e["sword_defender"].magic_bonus == 3 and e["sword_defender"].modifiers == []
    assert e["luck_blade"].charge_dice == "1d4"
    assert e["luck_blade"].modifiers[0].target == "save:all"


def test_weapon_enchantments(data):
    e = data.enchantments
    assert e["axe_plus_2"].magic_bonus == 2 and e["axe_plus_2"].applies_to.include == ["axe"]
    assert e["war_hammer_dwarven_thrower"].magic_bonus == 3
    assert e["spear_backbiter"].cursed is True and e["spear_backbiter"].magic_bonus == -1
    cb = e["dagger_plus_2_vs_goblinoids"]
    assert cb.magic_bonus == 2 and cb.conditional_bonus.bonus == 1
    assert e["trident_fish_command"].charge_dice == "1d4+16"
    assert e["trident_warning"].charge_dice == "1d6+18"
    assert e["javelin_of_seeking"].applies_to.include == ["javelin"]


def test_weapon_enchantment_composes_on_base(data):
    from aose.engine.enchant import new_enchanted_instance
    from aose.engine.items import effective_item as resolve_instance
    inst = new_enchanted_instance("battle_axe", "axe_plus_1", data)
    resolved = resolve_instance(inst, data)
    assert resolved.magic_bonus == 1
    assert resolved.base_weapon == "battle_axe"


def test_potions_loaded(data):
    potions = [i for i in data.items.values()
               if isinstance(i, MagicItem) and i.category == "magic_potions"
               and i.source in {"ose_core", "ose_core"}]
    assert len(potions) == 26
    heal = data.items["potion_healing"]
    assert heal.magic is True and heal.equippable is False
    assert heal.cost_gp == 0 and heal.description
    assert heal.modifiers == [] and heal.charge_dice is None


def test_rings_loaded(data):
    prot = data.items["ring_protection_plus_1"]
    assert prot.equippable is True and prot.category == "magic_rings"
    targets = {(m.target, m.op, m.value) for m in prot.modifiers}
    assert ("ac", "add", 1) in targets
    assert ("save:all", "add", 1) in targets
    weak = data.items["ring_weakness"]
    assert weak.modifiers[0].target == "ability:STR"
    assert weak.modifiers[0].op == "set" and weak.modifiers[0].value == 3
    assert data.items["ring_spell_turning"].charge_dice == "2d6"
    assert data.items["ring_wishes_2_4"].charge_dice == "1d3+1"


def test_rods_staves_wands_loaded(data):
    assert data.items["rod_striking"].charge_dice == "1d10"
    assert data.items["staff_striking"].charge_dice == "3d10"
    assert data.items["wand_fire_balls"].charge_dice == "2d10"
    assert data.items["rod_absorption"].max_charges == 50
    assert data.items["rod_absorption"].charge_dice is None
    assert data.items["rod_cancellation"].max_charges == 1
    assert data.items["rod_immovable"].charge_dice is None
    assert data.items["staff_healing"].charge_dice is None
    rsw = [i for i in data.items.values()
           if isinstance(i, MagicItem) and i.category == "magic_rods_staves_wands"
           and i.source in {"ose_core", "ose_core"}]
    assert len(rsw) == 35


def test_misc_stat_items(data):
    g = data.items["gauntlets_of_ogre_power"]
    assert g.equippable is True
    mods = {(m.target, m.op, m.value) for m in g.modifiers}
    assert ("ability:STR", "set", 18) in mods
    assert ("carry_capacity", "add", 1000) in mods
    assert data.items["girdle_of_giant_strength"].modifiers[0].target == "thac0"
    assert data.items["girdle_of_giant_strength"].modifiers[0].op == "set_max"
    assert data.items["bracers_of_defencelessness"].modifiers[0].value == 9
    assert data.items["luckstone"].modifiers[0].target == "save:all"


def test_bracers_of_armour_rolls_at_acquisition(data):
    import random
    from aose.engine.magic import new_magic_instance
    b = data.items["bracers_of_armour"]
    assert b.modifiers == []
    rm = b.rolled_modifiers[0]
    assert rm.target == "ac" and rm.op == "set"
    inst = new_magic_instance("bracers_of_armour", data, rng=random.Random(0))
    rolled = [m for m in inst.extra_modifiers if m.target == "ac"]
    assert len(rolled) == 1 and 4 <= rolled[0].value <= 7


def test_misc_count_and_descriptions(data):
    misc = [i for i in data.items.values()
            if isinstance(i, MagicItem) and i.category == "miscellaneous_magic_items"]
    assert len(misc) >= 128
    assert all(i.description for i in misc)
    assert all(i.cost_gp == 0 and i.magic for i in misc)


def test_everything_loads_without_error():
    GameData.load(DATA_DIR)


def test_sword_enchantment_composes_on_all_sword_group_weapons(data):
    from aose.engine.enchant import compatible_bases
    bases = {b.id for b in compatible_bases(data.enchantments["sword_plus_1"], data)}
    assert {"short_sword", "sword", "two_handed_sword"} <= bases


def test_generic_weapon_plus1_not_on_swords(data):
    from aose.engine.enchant import is_compatible
    assert not is_compatible(data.items["short_sword"],
                             data.enchantments["generic_plus_1"])
    assert is_compatible(data.items["battle_axe"],
                         data.enchantments["generic_plus_1"])


def test_ring_passive_modifier_changes_ac_on_sheet(tmp_path):
    # A worn Ring of Protection +1 lowers (improves) descending AC by 1.
    from aose.engine.armor_class import armor_class
    from aose.engine.magic import add_free_magic_item, equip_magic
    from aose.models import CharacterSpec, ClassEntry
    d = GameData.load(DATA_DIR)
    spec = CharacterSpec(
        name="R", abilities={"STR": 12, "INT": 12, "WIS": 11,
                             "DEX": 10, "CON": 12, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter")], alignment="law",
    )
    base_ac, _ = armor_class(spec, d)
    spec.magic_items = add_free_magic_item(spec.magic_items, "ring_protection_plus_1", d)
    iid = spec.magic_items[0].instance_id
    spec.magic_items = equip_magic(spec.magic_items, iid, d)
    worn_ac, _ = armor_class(spec, d)
    assert worn_ac == base_ac - 1   # descending AC improves by 1


def test_rolled_modifier_rolls_into_extra_modifiers():
    """A MagicItem.rolled_modifiers entry becomes a concrete per-instance
    extra_modifier with a rolled value when the instance is created."""
    from aose.engine.magic import new_magic_instance
    d = GameData()
    d.items["test_bracers"] = MagicItem(
        id="test_bracers", name="Test Bracers", category="x", item_type="magic",
        cost_gp=0, magic=True, equippable=True,
        rolled_modifiers=[{"target": "ac", "op": "set", "dice": "1d4+3"}],
    )
    inst = new_magic_instance("test_bracers", d, rng=random.Random(1))
    assert len(inst.extra_modifiers) == 1
    m = inst.extra_modifiers[0]
    assert m.target == "ac" and m.op == "set" and 4 <= m.value <= 7
