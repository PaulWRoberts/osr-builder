"""Kits from pack data (1b Task 3): parts, rolls and the assembled kit."""
import ast
import inspect

import pytest

from aose.data.loader import GameData, _validate_kits
from aose.engine import quick_equipment as qe
from aose.models.kit import GoldStep, ItemsStep, KitData, KitTable, RollStep
from aose.paths import game_dir
from tests.kit_helpers import Dice, part

DATA = GameData.load(game_dir("ose"))
ARMOUR = KitTable.model_validate({"rows": [
    {"span": 2, "text": "None"},
    {"span": 2, "grants": [{"armor": "leather_armor"}]},
    {"span": 2, "grants": [{"armor": "leather_armor"}, {"shield": "shield"}]}]})


def test_ose_parts_follow_the_pack_steps():
    assert [p.key for p in qe.kit_parts(DATA, "fighter")] == [
        "pack.basic", "pack.gold", "class.fighter.armour", "class.fighter.weapons", "pack.gear"]
    assert [p.key for p in qe.kit_parts(DATA, "wood_elf")][2] == "class.wood_elf.heuristic"
    assert [p.key for p in qe.kit_parts(DATA, None)] == ["pack.basic", "pack.gold", "pack.gear"]
    assert [qe.part_name(p) for p in qe.kit_parts(DATA, "fighter")] == [
        "Basic equipment", "Starting gold", "Armour", "Weapons", "Adventuring gear"]


def test_roll_step_uses_spans_die_modifier_and_the_shield_rule():
    plain = RollStep(step="roll", id="armour", table="armour")
    got = qe.roll_part(part(plain, armour=ARMOUR), DATA, rng=Dice(5))
    assert [p.row for p in got.picks] == [3]
    assert [g.item_id for g in got.grants] == ["leather_armor", "shield"]
    knightly = RollStep(step="roll", id="armour", table="armour", die="1d4", modifier=2,
                        ignore_shields=True)
    assert [g.item_id for g in qe.roll_part(part(knightly, armour=ARMOUR), DATA,
                                            rng=Dice(4)).grants] == ["leather_armor"]
    assert [p.row for p in qe.roll_part(part(knightly, armour=ARMOUR), DATA,
                                        rng=Dice(1)).picks] == [2]


def test_items_step_rolls_its_counts_in_order():
    step = ItemsStep.model_validate({"step": "items", "id": "basic", "items": [
        {"id": "torch", "n": "1d6"}, {"id": "waterskin"}, {"id": "iron_rations", "n": "1d6"}]})
    got = qe.roll_part(part(step), DATA, rng=Dice(4, 2))
    assert [(g.item_id, g.n) for g in got.grants] == [("torch", 4), ("waterskin", 1), ("iron_rations", 2)]
    assert qe.needs_roll(part(step))
    assert not qe.needs_roll(part(ItemsStep(step="items", id="x", items=[{"id": "dagger"}])))


def test_gold_step():
    gold = GoldStep(step="gold", id="gold", dice="3d6")
    assert qe.roll_part(part(gold), DATA, rng=Dice(3, 4, 5)).gold == 12


def test_assemble_equips_armour_a_melee_main_hand_and_the_shield():
    grants = [{"armor": "chain_mail"}, {"shield": "shield"}, {"id": "short_bow"},
              {"ammo": "arrow", "n": 20}, {"id": "sword"}]
    kit = qe.assemble([qe.PartResult(grants=grants, gold=9)], DATA)
    assert kit.equips == {"armor": "chain_mail", "main_hand": "sword", "off_hand": "shield"}
    assert kit.ammo == [{"base_id": "arrow", "count": 20}] and kit.gold == 9
    two_handed = qe.assemble([qe.PartResult(grants=[{"id": "polearm"}, {"shield": "shield"}])], DATA)
    assert "off_hand" not in two_handed.equips and "shield" in two_handed.inventory


def test_the_silver_dagger_row_is_a_silver_dagger():
    row = DATA.quick_equipment.tables["general"].rows[7]
    kit = qe.assemble([qe.PartResult(grants=row.grants)], DATA)
    assert [(e.id, e.material) for e in kit.inventory] == [("dagger", "silver")]


@pytest.mark.parametrize("kit, match", [
    ({"steps": [{"step": "items", "id": "b", "items": [{"id": "no_such_item"}]}]}, "no_such_item"),
    ({"steps": [{"step": "roll", "id": "r", "table": "nope"}]}, "nope"),
    ({"steps": [{"step": "items", "id": "b", "items": [{"armor": "sword"}]}]}, "not armour"),
    ({"steps": [{"step": "class"}], "classes": {"no_such_class": []}}, "no_such_class"),
    ({"steps": [{"step": "items", "id": "b", "items": []}], "classes": {"fighter": []}}, "step: class"),
    ({"steps": [{"step": "roll", "id": "r", "table": "t", "die": "lots"}],
      "tables": {"t": [[{"id": "torch"}]]}}, "die 'lots' is not dice"),
    ({"steps": [{"step": "note", "id": "n", "die": "d100"}]}, "die 'd100' is not dice"),
    ({"steps": [{"step": "class"}],
      "classes": {"fighter": [{"step": "roll", "id": "a", "table": "t", "die": "1d"}]},
      "tables": {"t": [[{"id": "torch"}]]}}, "die '1d' is not dice"),
])
def test_kit_data_is_checked_at_load(kit, match):
    with pytest.raises(ValueError, match=match):
        _validate_kits(KitData.model_validate(kit), DATA.items, DATA.classes, DATA.races)


def test_the_engine_names_no_item_or_table():
    tree = ast.parse(inspect.getsource(qe))
    strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not strings & (set(DATA.items) | set(DATA.quick_equipment.tables))
