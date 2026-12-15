"""Attacks, AC and encumbrance consume the composed material/condition effects."""
from uuid import uuid4

import pytest

from aose.data.loader import GameData
from aose.engine.armor_class import armor_class
from aose.engine.attacks import attack_profiles
from aose.engine.encumbrance import effective_movement, equipment_weight_cn
from aose.models import CharacterSpec, ClassEntry, ItemInstance, RuleSet
from aose.paths import game_dir


@pytest.fixture(scope="module")
def data():
    return GameData.load(game_dir("ose"))


def _inst(cid, **kw):
    return ItemInstance(instance_id=uuid4().hex, catalog_id=cid, **kw)


def _spec(items, ruleset=None, **kw):
    return CharacterSpec(
        name="Mat", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        items=items, ruleset=ruleset or RuleSet(), **kw)


def _weapon_profile(profiles):
    return next(p for p in profiles if not p.unarmed)


def test_silver_dagger_is_proficient_and_noted(data):
    spec = _spec([_inst("dagger", material_id="silver", equip="main_hand")],
                 ruleset=RuleSet(weapon_proficiency=True), weapon_proficiencies=["dagger"])
    p = _weapon_profile(attack_profiles(spec, data))
    assert p.proficient is True
    assert any("Silver" in n for n in p.notes)


def test_adamantine_sword_hits_better_same_damage(data):
    steel = _weapon_profile(attack_profiles(_spec([_inst("sword", equip="main_hand")]), data))
    adam = _weapon_profile(attack_profiles(
        _spec([_inst("sword", material_id="adamantine", equip="main_hand")]), data))
    assert adam.to_hit_ascending == steel.to_hit_ascending + 1
    assert adam.to_hit_thac0 == steel.to_hit_thac0 - 1
    assert adam.damage == steel.damage
    assert adam.notes


def test_bone_spear_damage(data):
    spec = _spec([_inst("spear", material_id="bone", equip="main_hand")],
                 ruleset=RuleSet(variable_weapon_damage=False))
    assert _weapon_profile(attack_profiles(spec, data)).damage == "1d6-1"


def test_broken_bronze_sword_halved(data):
    spec = _spec([_inst("sword", material_id="bronze", condition="broken", equip="main_hand")],
                 ruleset=RuleSet(variable_weapon_damage=True))
    assert _weapon_profile(attack_profiles(spec, data)).damage.startswith("½")


def test_destroyed_weapon_has_no_profile(data):
    spec = _spec([_inst("sword", condition="destroyed", equip="main_hand")])
    assert all(p.unarmed for p in attack_profiles(spec, data))


def test_mithral_chain_basic_movement(data):
    spec = _spec([_inst("chain_mail", material_id="mithral", equip="armor")],
                 ruleset=RuleSet(encumbrance="basic"))
    assert effective_movement(spec, data) == 90


def test_adamantine_plate_and_shield_ac(data):
    plain = _spec([_inst("plate_mail", equip="armor")])
    adam = _spec([_inst("plate_mail", material_id="adamantine", equip="armor")])
    assert armor_class(adam, data)[0] == armor_class(plain, data)[0] - 1
    s0 = _spec([])
    s1 = _spec([_inst("shield", material_id="adamantine", equip="off_hand")])
    assert armor_class(s1, data)[1] == armor_class(s0, data)[1] + 2


def test_adamantine_arrows_loaded(data):
    def build(material):
        arrows = _inst("arrow", material_id=material, count=20)
        bow = _inst("short_bow", equip="main_hand", loaded_ammo_id=arrows.instance_id)
        return _spec([bow, arrows])
    plain = _weapon_profile(attack_profiles(build(None), data))
    adam = _weapon_profile(attack_profiles(build("adamantine"), data))
    assert adam.to_hit_ascending == plain.to_hit_ascending + 1
    assert adam.damage == plain.damage
    assert adam.loaded_ammo_name == "Adamantine Arrow"


def test_mithral_two_handed_sword_weight_halves(data):
    base = equipment_weight_cn(_spec([_inst("two_handed_sword")], ruleset=RuleSet(encumbrance="detailed")), data)
    mith = equipment_weight_cn(_spec([_inst("two_handed_sword", material_id="mithral")],
                                     ruleset=RuleSet(encumbrance="detailed")), data)
    assert mith == int(base * 0.5)
