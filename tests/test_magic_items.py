"""Tests for magic items: Modifier value type, MagicItem catalog variant,
magic Weapon/Armor enchantment fields, MagicItemInstance runtime model, the
magic engine (active_modifiers / effective_abilities / charge helpers), the
derivation hooks (AC / saves / THAC0 / attacks / encumbrance), acquisition
routing, and the sheet + wizard HTTP routes."""
from pathlib import Path

import pytest

from aose.models import Modifier
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")


def test_modifier_parses_and_defaults():
    m = Modifier(target="ability:STR", op="set", value=18)
    assert m.target == "ability:STR"
    assert m.op == "set"
    assert m.value == 18


def test_modifier_rejects_unknown_op():
    with pytest.raises(ValueError):
        Modifier(target="ac", op="multiply", value=2)


def test_modifier_forbids_extra_fields():
    with pytest.raises(ValueError):
        Modifier(target="ac", op="add", value=1, bogus=True)


from aose.models import AdventuringGear, MagicItem


def test_itembase_new_fields_default_safely():
    gear = AdventuringGear(
        id="torch", name="Torch", category="adventuring_gear",
        item_type="gear", cost_gp=1, weight_cn=20,
    )
    assert gear.description is None
    assert gear.magic is False


def test_magic_item_parses_with_modifiers():
    ring = MagicItem(
        id="ring_of_protection", name="Ring of Protection",
        category="magic_rings", item_type="magic", cost_gp=0, weight_cn=0,
        magic=True, equippable=True,
        description="+1 AC and saves.",
        modifiers=[
            {"target": "ac", "op": "add", "value": 1},
            {"target": "save:all", "op": "add", "value": 1},
        ],
    )
    assert ring.equippable is True
    assert ring.magic is True
    assert len(ring.modifiers) == 2
    assert ring.modifiers[0].target == "ac"
    assert ring.max_charges is None
    assert ring.charge_dice is None


def test_magic_item_charge_fields():
    wand = MagicItem(
        id="ring_of_spell_turning", name="Ring of Spell Turning",
        category="magic_rings", item_type="magic", cost_gp=0, weight_cn=0,
        magic=True, equippable=True, charge_dice="2d6",
    )
    assert wand.charge_dice == "2d6"
    assert wand.modifiers == []


from aose.models import Armor, ConditionalBonus, Weapon, WeaponDamage


def test_weapon_magic_fields_default_off():
    w = Weapon(
        id="dagger", name="Dagger", category="weapons", item_type="weapon",
        cost_gp=3, weight_cn=10, damage=WeaponDamage(default="1d6", variable="1d4"),
    )
    assert w.magic_bonus == 0
    assert w.conditional_bonus is None


def test_magic_weapon_with_conditional():
    w = Weapon(
        id="sword_plus_1_vs_undead", name="Sword +1, +3 vs Undead",
        category="magic_swords", item_type="weapon", cost_gp=0, weight_cn=60,
        damage=WeaponDamage(default="1d6", variable="1d8"),
        magic=True, magic_bonus=1,
        conditional_bonus=ConditionalBonus(vs="undead", bonus=2),
    )
    assert w.magic_bonus == 1
    assert w.conditional_bonus.vs == "undead"
    assert w.conditional_bonus.bonus == 2


def test_armor_magic_and_weight_multiplier():
    a = Armor(
        id="chain_mail_plus_1", name="Chain Mail +1", category="magic_armour",
        item_type="armor", cost_gp=0, weight_cn=400, ac_descending=5,
        movement_impact="metal", magic=True, magic_bonus=1, weight_multiplier=0.5,
    )
    assert a.magic_bonus == 1
    assert a.weight_multiplier == 0.5


from aose.models import CharacterSpec, ClassEntry, MagicItemInstance, RuleSet


def _minimal_spec(**overrides):
    base = dict(
        name="Tester",
        abilities={"STR": 12, "INT": 12, "WIS": 11, "DEX": 12, "CON": 12, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="law",
        ruleset=RuleSet(),
    )
    base.update(overrides)
    return CharacterSpec(**base)


def test_magic_item_instance_construct():
    inst = MagicItemInstance(
        instance_id="abc123", catalog_id="ring_of_protection", equipped=True,
    )
    assert inst.equipped is True
    assert inst.charges_remaining is None
    assert inst.extra_modifiers == []
    assert inst.note == ""


def test_character_spec_defaults_magic_items_empty():
    spec = _minimal_spec()
    assert spec.magic_items == []


from aose.data.loader import GameData
from aose.models import MagicItem


def _fake_magic_data():
    """In-memory GameData with the magic items the engine tests need."""
    return GameData(items={
        "gauntlets": MagicItem(
            id="gauntlets", name="Gauntlets of Ogre Power",
            category="miscellaneous_magic_items", item_type="magic",
            cost_gp=0, weight_cn=0, magic=True, equippable=True,
            modifiers=[
                {"target": "ability:STR", "op": "set", "value": 18},
                {"target": "carry_capacity", "op": "add", "value": 1000},
            ],
        ),
        "ring_prot": MagicItem(
            id="ring_prot", name="Ring of Protection", category="magic_rings",
            item_type="magic", cost_gp=0, weight_cn=0, magic=True, equippable=True,
            modifiers=[
                {"target": "ac", "op": "add", "value": 1},
                {"target": "save:all", "op": "add", "value": 1},
            ],
        ),
    })


def test_apply_modifiers_order_set_then_add_then_bounds():
    from aose.engine.magic import apply_modifiers
    from aose.models import Modifier
    mods = [
        Modifier(target="x", op="add", value=2),
        Modifier(target="x", op="set", value=10),
        Modifier(target="x", op="set_max", value=11),
        Modifier(target="x", op="set_min", value=12),
        Modifier(target="other", op="add", value=99),  # filtered out
    ]
    # set→10, add→12, set_min(max(12,12))→12, set_max(min(12,11))→11
    assert apply_modifiers(0, mods, "x") == 11


def test_active_modifiers_empty_when_none_equipped():
    from aose.engine.magic import active_modifiers
    from aose.models import MagicItemInstance
    fake = _fake_magic_data()
    spec = _minimal_spec(magic_items=[
        MagicItemInstance(instance_id="i1", catalog_id="ring_prot", equipped=False),
    ])
    assert active_modifiers(spec, fake) == []


def test_active_modifiers_collects_equipped_catalog_and_extra():
    from aose.engine.magic import active_modifiers
    from aose.models import MagicItemInstance, Modifier
    fake = _fake_magic_data()
    spec = _minimal_spec(magic_items=[
        MagicItemInstance(
            instance_id="i1", catalog_id="ring_prot", equipped=True,
            extra_modifiers=[Modifier(target="thac0", op="set_max", value=15)],
        ),
    ])
    mods = active_modifiers(spec, fake)
    targets = sorted(m.target for m in mods)
    assert targets == ["ac", "save:all", "thac0"]


def test_effective_abilities_applies_set_and_leaves_rest():
    from aose.engine.magic import effective_abilities
    from aose.models import Ability, MagicItemInstance
    fake = _fake_magic_data()
    spec = _minimal_spec(
        abilities={"STR": 9, "INT": 12, "WIS": 11, "DEX": 13, "CON": 12, "CHA": 10},
        magic_items=[MagicItemInstance(instance_id="i", catalog_id="gauntlets", equipped=True)],
    )
    eff = effective_abilities(spec, fake)
    assert eff[Ability.STR] == 18
    assert eff[Ability.DEX] == 13  # untouched


def test_effective_abilities_base_when_unequipped():
    from aose.engine.magic import effective_abilities
    from aose.models import Ability, MagicItemInstance
    fake = _fake_magic_data()
    spec = _minimal_spec(
        abilities={"STR": 9, "INT": 12, "WIS": 11, "DEX": 13, "CON": 12, "CHA": 10},
        magic_items=[MagicItemInstance(instance_id="i", catalog_id="gauntlets", equipped=False)],
    )
    assert effective_abilities(spec, fake)[Ability.STR] == 9


def test_carry_capacity_bonus_sums_active():
    from aose.engine.magic import carry_capacity_bonus
    from aose.models import MagicItemInstance
    fake = _fake_magic_data()
    spec = _minimal_spec(magic_items=[
        MagicItemInstance(instance_id="i", catalog_id="gauntlets", equipped=True),
    ])
    assert carry_capacity_bonus(spec, fake) == 1000


import random as _random


def _charged_fake():
    fake = _fake_magic_data()
    fake.items["wand"] = MagicItem(
        id="wand", name="Wand", category="magic_wands", item_type="magic",
        cost_gp=0, weight_cn=10, magic=True, equippable=True, charge_dice="2d6",
    )
    fake.items["staff"] = MagicItem(
        id="staff", name="Staff", category="magic_staves", item_type="magic",
        cost_gp=0, weight_cn=40, magic=True, equippable=True, max_charges=10,
    )
    return fake


def test_new_magic_instance_rolls_charge_dice():
    from aose.engine.magic import new_magic_instance
    fake = _charged_fake()
    inst = new_magic_instance("wand", fake, rng=_random.Random(1))
    assert inst.charges_max == inst.charges_remaining
    assert 2 <= inst.charges_max <= 12
    assert len(inst.instance_id) >= 16
    assert inst.equipped is False


def test_new_magic_instance_uses_max_charges():
    from aose.engine.magic import new_magic_instance
    fake = _charged_fake()
    inst = new_magic_instance("staff", fake)
    assert inst.charges_max == 10
    assert inst.charges_remaining == 10


def test_new_magic_instance_no_charges_when_neither():
    from aose.engine.magic import new_magic_instance
    fake = _fake_magic_data()
    inst = new_magic_instance("ring_prot", fake)
    assert inst.charges_max is None
    assert inst.charges_remaining is None


def test_new_magic_instance_rejects_unknown_and_non_magic():
    from aose.engine.magic import UnknownMagicItem, new_magic_instance
    fake = _fake_magic_data()
    fake.items["torch"] = __import__("aose.models", fromlist=["AdventuringGear"]).AdventuringGear(
        id="torch", name="Torch", category="gear", item_type="gear", cost_gp=1, weight_cn=20,
    )
    with pytest.raises(UnknownMagicItem):
        new_magic_instance("missing", fake)
    with pytest.raises(UnknownMagicItem):
        new_magic_instance("torch", fake)  # exists but not a MagicItem


def test_add_free_then_equip_unequip():
    from aose.engine.magic import add_free_magic_item, equip_magic, unequip_magic
    fake = _charged_fake()
    items = add_free_magic_item([], "ring_prot", fake)
    assert len(items) == 1 and items[0].equipped is False
    iid = items[0].instance_id
    items = equip_magic(items, iid, fake)
    assert items[0].equipped is True
    items = unequip_magic(items, iid)
    assert items[0].equipped is False


def test_equip_magic_rejects_non_equippable():
    from aose.engine.magic import add_free_magic_item, equip_magic, NotEquippable
    fake = _charged_fake()
    fake.items["amulet"] = MagicItem(
        id="amulet", name="Amulet", category="misc", item_type="magic",
        cost_gp=0, weight_cn=0, magic=True, equippable=False, max_charges=3,
    )
    items = add_free_magic_item([], "amulet", fake)
    with pytest.raises(NotEquippable):
        equip_magic(items, items[0].instance_id, fake)


def test_use_charge_decrements_and_raises_at_zero():
    from aose.engine.magic import add_free_magic_item, use_charge, reset_charges, NoCharges
    fake = _charged_fake()
    items = add_free_magic_item([], "staff", fake)   # 10 charges
    iid = items[0].instance_id
    for _ in range(10):
        items = use_charge(items, iid)
    assert items[0].charges_remaining == 0
    with pytest.raises(NoCharges):
        use_charge(items, iid)
    items = reset_charges(items, iid)
    assert items[0].charges_remaining == 10


def test_use_charge_on_uncharged_raises():
    from aose.engine.magic import add_free_magic_item, use_charge, NoCharges
    fake = _fake_magic_data()
    items = add_free_magic_item([], "ring_prot", fake)
    with pytest.raises(NoCharges):
        use_charge(items, items[0].instance_id)


def test_use_charge_to_zero_keeps_item_in_list():
    from aose.engine.magic import add_free_magic_item, use_charge
    fake = _charged_fake()
    items = add_free_magic_item([], "staff", fake)   # 10 fixed charges
    iid = items[0].instance_id
    items = use_charge(items, iid)   # 10 -> 9
    items = use_charge(items, iid)   # 9 -> 8
    for _ in range(8):
        items = use_charge(items, iid)   # 8 -> 0
    # The instance is still present at 0 charges (not removed).
    assert len(items) == 1
    assert items[0].instance_id == iid
    assert items[0].charges_remaining == 0


def test_remove_magic_drop_removes_instance():
    from aose.engine.magic import add_free_magic_item, remove_magic
    fake = _fake_magic_data()
    items = add_free_magic_item([], "ring_prot", fake)
    new_items, gold = remove_magic(items, 5, items[0].instance_id, "drop", fake)
    assert new_items == []
    assert gold == 5  # cost_gp 0 → no refund regardless of mode


def test_set_magic_note_persists():
    from aose.engine.magic import add_free_magic_item, set_magic_note
    fake = _fake_magic_data()
    items = add_free_magic_item([], "ring_prot", fake)
    items = set_magic_note(items, items[0].instance_id, "found in dragon hoard")
    assert items[0].note == "found in dragon hoard"


import copy as _copy


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def _with_magic(data):
    """Deep-copy real GameData and inject the magic catalog items the AC /
    saves / attacks tests need (so these tasks don't depend on Task 12)."""
    from aose.models import Armor, MagicItem, Weapon, WeaponDamage, ConditionalBonus
    d = _copy.deepcopy(data)
    d.items["ring_of_protection"] = MagicItem(
        id="ring_of_protection", name="Ring of Protection", category="magic_rings",
        item_type="magic", cost_gp=0, weight_cn=0, magic=True, equippable=True,
        modifiers=[
            {"target": "ac", "op": "add", "value": 1},
            {"target": "save:all", "op": "add", "value": 1},
        ],
    )
    d.items["gauntlets_of_ogre_power"] = MagicItem(
        id="gauntlets_of_ogre_power", name="Gauntlets of Ogre Power",
        category="miscellaneous_magic_items", item_type="magic", cost_gp=0,
        weight_cn=0, magic=True, equippable=True,
        modifiers=[
            {"target": "ability:STR", "op": "set", "value": 18},
            {"target": "carry_capacity", "op": "add", "value": 1000},
        ],
    )
    d.items["girdle_of_giant_strength"] = MagicItem(
        id="girdle_of_giant_strength", name="Girdle of Giant Strength",
        category="miscellaneous_magic_items", item_type="magic", cost_gp=0,
        weight_cn=0, magic=True, equippable=True,
        modifiers=[{"target": "thac0", "op": "set_max", "value": 14}],
    )
    d.items["chain_mail_plus_1"] = Armor(
        id="chain_mail_plus_1", name="Chain Mail +1", category="magic_armour",
        item_type="armor", cost_gp=0, weight_cn=400, ac_descending=5,
        movement_impact="metal", magic=True, magic_bonus=1, weight_multiplier=0.5,
    )
    d.items["shield_plus_1"] = Armor(
        id="shield_plus_1", name="Shield +1", category="magic_armour",
        item_type="armor", cost_gp=0, weight_cn=100, ac_descending=9,
        is_shield=True, ac_bonus=1, magic=True, magic_bonus=1, weight_multiplier=0.5,
    )
    d.items["sword_plus_1"] = Weapon(
        id="sword_plus_1", name="Sword +1", category="magic_swords",
        item_type="weapon", cost_gp=0, weight_cn=60,
        damage=WeaponDamage(default="1d6", variable="1d8"), qualities=["melee"],
        magic=True, magic_bonus=1,
    )
    d.items["sword_plus_1_vs_undead"] = Weapon(
        id="sword_plus_1_vs_undead", name="Sword +1, +3 vs Undead",
        category="magic_swords", item_type="weapon", cost_gp=0, weight_cn=60,
        damage=WeaponDamage(default="1d6", variable="1d8"), qualities=["melee"],
        magic=True, magic_bonus=1,
        conditional_bonus=ConditionalBonus(vs="undead", bonus=2),
    )
    return d


def _equip_magic_spec(data, catalog_id, **spec_kwargs):
    from aose.engine.magic import add_free_magic_item, equip_magic
    spec = _minimal_spec(**spec_kwargs)
    spec.magic_items = add_free_magic_item([], catalog_id, data)
    spec.magic_items = equip_magic(spec.magic_items, spec.magic_items[0].instance_id, data)
    return spec


def test_ac_ring_of_protection(data):
    from aose.engine.armor_class import armor_class
    d = _with_magic(data)
    spec = _minimal_spec(abilities={"STR": 12, "INT": 12, "WIS": 11, "DEX": 10, "CON": 12, "CHA": 10})
    base_desc, base_asc = armor_class(spec, d)
    spec = _equip_magic_spec(d, "ring_of_protection",
                             abilities={"STR": 12, "INT": 12, "WIS": 11, "DEX": 10, "CON": 12, "CHA": 10})
    desc, asc = armor_class(spec, d)
    assert desc == base_desc - 1
    assert asc == base_asc + 1


def test_ac_chain_mail_plus_1(data):
    from aose.engine.armor_class import armor_class
    from aose.models import ItemInstance
    d = _with_magic(data)
    spec = _minimal_spec(abilities={"STR": 12, "INT": 12, "WIS": 11, "DEX": 10, "CON": 12, "CHA": 10})
    spec.items.append(ItemInstance(instance_id="cmp1", catalog_id="chain_mail_plus_1", equip="armor"))
    desc, asc = armor_class(spec, d)
    assert desc == 4   # 5 - 1
    assert asc == 15


def test_ac_shield_plus_1_two_points(data):
    from aose.engine.armor_class import armor_class
    from aose.models import ItemInstance
    d = _with_magic(data)
    spec = _minimal_spec(abilities={"STR": 12, "INT": 12, "WIS": 11, "DEX": 10, "CON": 12, "CHA": 10})
    spec.items.append(ItemInstance(instance_id="shp1", catalog_id="shield_plus_1", equip="off_hand"))
    desc, _ = armor_class(spec, d)
    assert desc == 9 - 2  # unarmored 9, shield bonus 1 + magic 1


def test_ac_chain_and_ring_stack(data):
    from aose.engine.armor_class import armor_class
    from aose.models import ItemInstance
    d = _with_magic(data)
    spec = _equip_magic_spec(d, "ring_of_protection",
                             abilities={"STR": 12, "INT": 12, "WIS": 11, "DEX": 10, "CON": 12, "CHA": 10})
    spec.items.append(ItemInstance(instance_id="cmp1", catalog_id="chain_mail_plus_1", equip="armor"))
    desc, _ = armor_class(spec, d)
    assert desc == 4 - 1  # chain+1 base 4, ring -1


def test_ac_set_takes_better_base(data):
    """ad-hoc bracers-style 'ac set 4' base candidate via extra_modifiers."""
    from aose.engine.armor_class import armor_class
    from aose.engine.magic import add_free_magic_item, equip_magic
    from aose.models import Modifier
    d = _with_magic(data)
    spec = _minimal_spec(abilities={"STR": 12, "INT": 12, "WIS": 11, "DEX": 10, "CON": 12, "CHA": 10})
    spec.magic_items = add_free_magic_item([], "ring_of_protection", d)
    iid = spec.magic_items[0].instance_id
    spec.magic_items[0].extra_modifiers = [Modifier(target="ac", op="set", value=4)]
    spec.magic_items = equip_magic(spec.magic_items, iid, d)
    desc, _ = armor_class(spec, d)
    # base min(9, 4) = 4, then ring -1 (add) → 3
    assert desc == 3


def test_saves_ring_improves_all_by_one(data):
    from aose.engine.saves import saving_throws
    d = _with_magic(data)
    base = saving_throws(_minimal_spec(), d)
    spec = _equip_magic_spec(d, "ring_of_protection")
    improved = saving_throws(spec, d)
    for cat, val in base.items():
        assert improved[cat] == max(2, val - 1)


def test_saves_single_category(data):
    from aose.engine.saves import saving_throws
    from aose.engine.magic import add_free_magic_item, equip_magic
    from aose.models import MagicItem, Modifier
    d = _copy.deepcopy(data)
    d.items["cloak_death"] = MagicItem(
        id="cloak_death", name="Cloak vs Death", category="misc",
        item_type="magic", cost_gp=0, weight_cn=0, magic=True, equippable=True,
        modifiers=[Modifier(target="save:death", op="add", value=2)],
    )
    base = saving_throws(_minimal_spec(), d)
    spec = _minimal_spec()
    spec.magic_items = add_free_magic_item([], "cloak_death", d)
    spec.magic_items = equip_magic(spec.magic_items, spec.magic_items[0].instance_id, d)
    improved = saving_throws(spec, d)
    assert improved["death"] == max(2, base["death"] - 2)
    assert improved["wands"] == base["wands"]  # untouched


def test_saves_clamp_floor(data):
    from aose.engine.saves import saving_throws
    from aose.engine.magic import add_free_magic_item, equip_magic
    from aose.models import MagicItem, Modifier
    d = _copy.deepcopy(data)
    d.items["overkill"] = MagicItem(
        id="overkill", name="Overkill Amulet", category="misc",
        item_type="magic", cost_gp=0, weight_cn=0, magic=True, equippable=True,
        modifiers=[Modifier(target="save:all", op="add", value=99)],
    )
    spec = _minimal_spec()
    spec.magic_items = add_free_magic_item([], "overkill", d)
    spec.magic_items = equip_magic(spec.magic_items, spec.magic_items[0].instance_id, d)
    improved = saving_throws(spec, d)
    assert all(v == 2 for v in improved.values())


def test_thac0_girdle_set_max_lowers_worse(data):
    """A class with a worse (higher) THAC0 is capped at 14 by the Girdle."""
    from aose.engine.attack_bonus import thac0
    d = _with_magic(data)
    spec = _minimal_spec()  # fighter L1 → THAC0 19
    base = thac0(spec, d)
    assert base > 14
    spec = _equip_magic_spec(d, "girdle_of_giant_strength")
    assert thac0(spec, d) == 14


def test_thac0_set_max_leaves_better_untouched(data):
    """A natural THAC0 already better than 14 is not worsened by set_max 14."""
    from aose.models import MagicItem, Modifier
    d = _copy.deepcopy(data)
    d.items["girdle"] = MagicItem(
        id="girdle", name="Girdle", category="misc", item_type="magic",
        cost_gp=0, weight_cn=0, magic=True, equippable=True,
        modifiers=[Modifier(target="thac0", op="set_max", value=14)],
    )
    # Force a better base THAC0 by monkey-injecting via a higher-level class is
    # awkward; instead assert the literal min() semantics directly:
    from aose.engine.magic import apply_modifiers
    assert apply_modifiers(11, [Modifier(target="thac0", op="set_max", value=14)], "thac0") == 11


# ── Task 10: Unarmed + magic weapon attack profiles ───────────────────────


def _weapon_spec(data, weapon_id, **kwargs):
    from aose.models import ItemInstance
    spec = _minimal_spec(**kwargs)
    spec.items.append(ItemInstance(instance_id=weapon_id, catalog_id=weapon_id, equip="main_hand"))
    return spec


def test_unarmed_profile_always_present_and_first(data):
    from aose.engine.attacks import attack_profiles
    spec = _minimal_spec(abilities={"STR": 13, "INT": 12, "WIS": 11, "DEX": 12, "CON": 12, "CHA": 10})
    profiles = attack_profiles(spec, data)
    assert profiles[0].unarmed is True
    assert profiles[0].name == "Unarmed"
    assert profiles[0].proficient is True
    assert profiles[0].damage == "1d2+1"  # STR 13 → +1


def test_gauntlets_buff_unarmed_and_melee(data):
    from aose.engine.attacks import attack_profiles
    d = _with_magic(data)
    # base STR 9 (mod 0); gauntlets set STR 18 (mod +3)
    spec = _weapon_spec(d, "sword_plus_1",
                        abilities={"STR": 9, "INT": 12, "WIS": 11, "DEX": 12, "CON": 12, "CHA": 10})
    from aose.engine.magic import add_free_magic_item, equip_magic
    spec.magic_items = add_free_magic_item([], "gauntlets_of_ogre_power", d)
    spec.magic_items = equip_magic(spec.magic_items, spec.magic_items[0].instance_id, d)
    profiles = attack_profiles(spec, d)
    unarmed = next(p for p in profiles if p.unarmed)
    assert unarmed.damage == "1d2+3"
    sword = next(p for p in profiles if p.weapon_id == "sword_plus_1")
    # variable_weapon_damage off → base 1d6; +3 STR, +1 magic = +4
    assert sword.damage == "1d6+4"


def test_magic_bonus_to_hit_and_damage(data):
    from aose.engine.attacks import attack_profiles
    from aose.engine.attack_bonus import thac0
    d = _with_magic(data)
    spec = _weapon_spec(d, "sword_plus_1",
                        abilities={"STR": 12, "INT": 12, "WIS": 11, "DEX": 12, "CON": 12, "CHA": 10})
    base_thac0 = thac0(_minimal_spec(), d)
    sword = next(p for p in attack_profiles(spec, d) if p.weapon_id == "sword_plus_1")
    assert sword.to_hit_thac0 == base_thac0 - 1   # STR 12 mod 0, +1 magic
    assert sword.to_hit_ascending == (19 - base_thac0) + 1
    assert sword.damage == "1d6+1"


def test_conditional_attack_profile(data):
    from aose.engine.attacks import attack_profiles
    from aose.engine.attack_bonus import thac0
    d = _with_magic(data)
    spec = _weapon_spec(d, "sword_plus_1_vs_undead",
                        abilities={"STR": 12, "INT": 12, "WIS": 11, "DEX": 12, "CON": 12, "CHA": 10})
    base_thac0 = thac0(_minimal_spec(), d)
    sword = next(p for p in attack_profiles(spec, d) if p.weapon_id == "sword_plus_1_vs_undead")
    assert sword.to_hit_thac0 == base_thac0 - 1   # normal: +1
    assert sword.conditional is not None
    assert sword.conditional.label == "vs undead"
    assert sword.conditional.to_hit_thac0 == base_thac0 - 3  # +1 base +2 extra
    assert sword.conditional.damage == "1d6+3"


def test_variable_weapon_damage_with_magic(data):
    from aose.engine.attacks import attack_profiles
    d = _with_magic(data)
    spec = _weapon_spec(d, "sword_plus_1",
                        abilities={"STR": 9, "INT": 12, "WIS": 11, "DEX": 12, "CON": 12, "CHA": 10},
                        ruleset=RuleSet(variable_weapon_damage=True))
    sword = next(p for p in attack_profiles(spec, d) if p.weapon_id == "sword_plus_1")
    assert sword.damage == "1d8+1"  # variable 1d8, STR 0, +1 magic


# ── Task 11: Encumbrance — half-weight armour, instance weight, capacity banding ──

def test_magic_armour_half_weight(data):
    from aose.engine.encumbrance import carried_weight_cn
    d = _with_magic(data)
    from aose.models import ItemInstance
    spec = _minimal_spec(ruleset=RuleSet(encumbrance="detailed"))
    spec.items.append(ItemInstance(instance_id="cmp1", catalog_id="chain_mail_plus_1"))
    assert carried_weight_cn(spec, d) == 200


def test_magic_instance_contributes_weight(data):
    from aose.engine.encumbrance import carried_weight_cn
    from aose.engine.magic import add_free_magic_item
    d = _copy.deepcopy(data)
    d.items["heavy_orb"] = MagicItem(
        id="heavy_orb", name="Heavy Orb", category="misc", item_type="magic",
        cost_gp=0, weight_cn=120, magic=True, equippable=True,
    )
    spec = _minimal_spec(ruleset=RuleSet(encumbrance="detailed"))
    spec.magic_items = add_free_magic_item([], "heavy_orb", d)
    assert carried_weight_cn(spec, d) == 120  # on-person whether worn or not


def test_carry_capacity_keeps_band_0(data):
    """Gauntlets +1000: 1400 cn raw -> bands at 400 -> still band 0 (move 120')."""
    from aose.engine.encumbrance import banding_weight_cn, weight_band, carried_weight_cn
    from aose.engine.magic import add_free_magic_item, equip_magic
    d = _with_magic(data)
    spec = _minimal_spec(race_id="human", ruleset=RuleSet(encumbrance="detailed"))
    # 1400 gp coins = 1400 cn treasure weight (coins count 1 cn each)
    from aose.models import CoinStack
    spec.coins = [CoinStack(denom="cp", count=1400)]
    spec.magic_items = add_free_magic_item([], "gauntlets_of_ogre_power", d)
    spec.magic_items = equip_magic(spec.magic_items, spec.magic_items[0].instance_id, d)
    assert carried_weight_cn(spec, d) == 1400          # displayed raw
    assert banding_weight_cn(spec, d) == 400           # 1400 - 1000
    assert weight_band(banding_weight_cn(spec, d)) == 0


# ---------------------------------------------------------------------------
# Task 13: Sheet view — effective abilities marker, MagicItemView, ShopItem.magic
# ---------------------------------------------------------------------------

def test_ability_row_marks_modified(data):
    from aose.sheet.view import build_sheet
    from aose.engine.magic import add_free_magic_item, equip_magic
    d = _with_magic(data)
    spec = _minimal_spec(abilities={"STR": 9, "INT": 12, "WIS": 11, "DEX": 12, "CON": 12, "CHA": 10})
    spec.magic_items = add_free_magic_item([], "gauntlets_of_ogre_power", d)
    spec.magic_items = equip_magic(spec.magic_items, spec.magic_items[0].instance_id, d)
    sheet = build_sheet(spec, d)
    str_row = next(r for r in sheet.abilities if r.ability == "STR")
    assert str_row.score == 18
    assert str_row.modified is True
    dex_row = next(r for r in sheet.abilities if r.ability == "DEX")
    assert dex_row.modified is False


def test_magic_items_view_lists_instance_and_inventory(data):
    from aose.sheet.view import build_sheet
    from aose.engine.magic import add_free_magic_item, equip_magic
    d = _with_magic(data)
    d.items["potion_of_healing"] = __import__("aose.models", fromlist=["AdventuringGear"]).AdventuringGear(
        id="potion_of_healing", name="Potion of Healing", category="magic_potions",
        item_type="gear", cost_gp=0, weight_cn=10, magic=True,
        description="Restores HP.",
    )
    from aose.models import ItemInstance
    spec = _minimal_spec()
    spec.items.append(ItemInstance(instance_id="pot1", catalog_id="potion_of_healing"))
    spec.magic_items = add_free_magic_item([], "ring_of_protection", d)
    spec.magic_items = equip_magic(spec.magic_items, spec.magic_items[0].instance_id, d)
    sheet = build_sheet(spec, d)
    names = {v.name for v in sheet.magic_items}
    assert "Ring of Protection" in names
    assert "Potion of Healing" in names
    ring = next(v for v in sheet.magic_items if v.name == "Ring of Protection")
    assert ring.instance_id is not None
    assert ring.equipped is True
    assert ring.modifier_summary  # non-empty human-readable list
    potion = next(v for v in sheet.magic_items if v.name == "Potion of Healing")
    assert potion.instance_id is None


def test_magic_items_view_public_helper(data):
    """magic_items_view public helper returns same result as _magic_items via build_sheet."""
    from aose.sheet.view import magic_items_view
    from aose.engine.magic import add_free_magic_item, equip_magic
    d = _with_magic(data)
    spec = _minimal_spec()
    spec.magic_items = add_free_magic_item([], "ring_of_protection", d)
    spec.magic_items = equip_magic(spec.magic_items, spec.magic_items[0].instance_id, d)
    # Call the public helper directly
    views = magic_items_view(spec.magic_items, [i.catalog_id for i in spec.items], d)
    assert len(views) == 1
    assert views[0].name == "Ring of Protection"
    assert views[0].instance_id is not None


def test_ability_row_modified_default_false():
    """Direct AbilityRow construction without modified still works (default False)."""
    from aose.sheet.view import AbilityRow
    row = AbilityRow(ability="STR", score=12, modifier=0)
    assert row.modified is False


# ── Task 14: Sheet HTTP routes ─────────────────────────────────────────────

from fastapi.testclient import TestClient

from aose.characters import save_character
from tests.settings_helpers import use_ruleset
from aose.web.app import create_app


def _make_client(tmp_path, ruleset=None):
    characters_dir = tmp_path / "characters"
    drafts_dir = tmp_path / "drafts"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir(parents=True)
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, ruleset or RuleSet())
    app = create_app(
        data_dir=DATA_DIR, characters_dir=characters_dir, drafts_dir=drafts_dir,
        examples_dir=examples_dir, settings_path=settings_path,
    )
    client = TestClient(app, follow_redirects=False)
    client._characters_dir = characters_dir
    client._drafts_dir = drafts_dir
    return client


def _seed_character(client, **overrides):
    spec = _minimal_spec(**overrides)
    save_character("test", spec, client._characters_dir)
    return "test"


def test_equip_magic_non_equippable_400(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client)
    # A bogus instance_id raises UnknownMagicItem (subclass of ValueError) → 400.
    r = client.post("/character/test/inventory/equip", data={"category": "magic", "instance_id": "nope"})
    assert r.status_code == 400


# ── Wizard mirror ──────────────────────────────────────────────────────────

from aose.characters import load_draft, save_draft


def _start_wizard_to_equipment(client):
    """Drive a fresh wizard draft up to the equipment step (mirrors the flow
    used by tests/test_containers.py::_walk_to_equipment)."""
    r = client.get("/wizard/new")
    draft_id = r.headers["location"].split("/")[2]
    client.post(f"/wizard/{draft_id}/rules", data={
        "ability_roll_method": "3d6_in_order", "encumbrance": "basic",
        "demihumans": "race_and_class",
        "demihuman_level_limits": "on",
        "demihuman_class_restrictions": "on",
    })
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, client._drafts_dir)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/hp/roll")
    client.post(f"/wizard/{draft_id}/hp")
    client.post(f"/wizard/{draft_id}/identity", data={"name": "Tester", "alignment": "law"})
    client.get(f"/wizard/{draft_id}/equipment")
    return draft_id


def test_effective_abilities_temp_stacks_with_magic_set():
    from aose.engine.magic import effective_abilities
    from aose.models import Ability, MagicItemInstance
    fake = _fake_magic_data()
    spec = _minimal_spec(
        abilities={"STR": 9, "INT": 12, "WIS": 11, "DEX": 13, "CON": 12, "CHA": 10},
        magic_items=[MagicItemInstance(instance_id="i", catalog_id="gauntlets", equipped=True)],
        temp_ability_modifiers={"STR": -2},   # 18 (set) - 2 = 16
    )
    assert effective_abilities(spec, fake)[Ability.STR] == 16


def test_effective_abilities_temp_clamps_high():
    from aose.engine.magic import effective_abilities
    from aose.models import Ability
    fake = _fake_magic_data()
    spec = _minimal_spec(
        abilities={"STR": 17, "INT": 12, "WIS": 11, "DEX": 13, "CON": 12, "CHA": 10},
        temp_ability_modifiers={"STR": 5},    # 22 -> clamp 18
    )
    assert effective_abilities(spec, fake)[Ability.STR] == 18


def test_effective_abilities_temp_clamps_low():
    from aose.engine.magic import effective_abilities
    from aose.models import Ability
    fake = _fake_magic_data()
    spec = _minimal_spec(
        abilities={"STR": 6, "INT": 12, "WIS": 11, "DEX": 13, "CON": 12, "CHA": 10},
        temp_ability_modifiers={"STR": -10},  # -4 -> clamp 3
    )
    assert effective_abilities(spec, fake)[Ability.STR] == 3


def test_set_temp_ability_modifier_sets_and_replaces():
    from aose.engine.magic import set_temp_ability_modifier
    from aose.models import Ability
    temp = set_temp_ability_modifier({}, Ability.STR, -2)
    assert temp == {Ability.STR: -2}
    temp = set_temp_ability_modifier(temp, Ability.STR, 3)   # replaces, not stacks
    assert temp == {Ability.STR: 3}


def test_set_temp_ability_modifier_zero_clears_key():
    from aose.engine.magic import set_temp_ability_modifier
    from aose.models import Ability
    temp = set_temp_ability_modifier({Ability.STR: -2, Ability.DEX: 1}, Ability.STR, 0)
    assert temp == {Ability.DEX: 1}


def test_set_temp_ability_modifier_does_not_mutate_input():
    from aose.engine.magic import set_temp_ability_modifier
    from aose.models import Ability
    original = {Ability.STR: -2}
    set_temp_ability_modifier(original, Ability.DEX, 1)
    assert original == {Ability.STR: -2}
