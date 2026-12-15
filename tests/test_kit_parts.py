"""Choose-or-roll picks, notes, and placing a kit (1b Task 4)."""
import pytest

from aose.data.loader import GameData
from aose.engine import quick_equipment as qe
from aose.models import CoinStack
from aose.models.kit import ChooseStep, KitTable, NoteStep
from aose.models.storage import StorageLocation
from aose.paths import game_dir
from tests.kit_helpers import Dice, kit_spec, part
from tests.twin import TWIN_ID, twin_games

DATA = GameData.load(game_dir("ose"))
CARRIED = StorageLocation(kind="carried")
GEAR = KitTable.model_validate([[{"id": "crowbar"}], [{"id": "rope_50ft"}], [{"id": "mirror_small"}]])
TRINKETS = KitTable.model_validate({"die": "1d100", "page": "DW p34", "rows": [
    {"span": 50, "text": "A bent nail"}, {"span": 50}]})
KIT = [{"id": "backpack"}, {"id": "tinder_box"}, {"id": "torch", "n": 3}, {"id": "waterskin"},
       {"armor": "chain_mail"}, {"id": "sword"}, {"id": "rope_50ft"}]


def _kit(*grants, gold=0, data=DATA):
    return qe.assemble([qe.PartResult(grants=list(grants), gold=gold)], data)


def test_choose_takes_chosen_and_rolled_picks_up_to_the_limit():
    p = part(ChooseStep(step="choose", id="gear", table="gear", picks=2, up_to=True), gear=GEAR)
    assert qe.part_complete(p, None)
    got = qe.roll_part(p, DATA, rng=Dice(3), prior=qe.choose_row(p, None, 2))
    assert [(k.row, k.rolled) for k in got.picks] == [(2, False), (3, True)]
    assert [g.item_id for g in got.grants] == ["rope_50ft", "mirror_small"]
    with pytest.raises(qe.KitError):
        qe.choose_row(p, got, 1)
    with pytest.raises(qe.KitError):
        qe.roll_part(p, DATA, rng=Dice(1), prior=got)
    assert [g.item_id for g in qe.drop_pick(p, got, 0).grants] == ["mirror_small"]


def test_a_choose_without_up_to_needs_every_pick():
    p = part(ChooseStep(step="choose", id="tools", table="gear"), gear=GEAR)
    assert not qe.part_complete(p, None)
    assert qe.part_complete(p, qe.choose_row(p, None, 1))
    with pytest.raises(qe.KitError):
        qe.choose_row(p, None, 4)


def test_a_note_is_a_number_a_page_and_free_text():
    p = part(NoteStep(step="note", id="trinket", name="Trinket", die="1d100", page="DW p34"))
    with pytest.raises(qe.KitError):
        qe.set_note(p, None, "A locket")
    got = qe.roll_part(p, DATA, rng=Dice(37))
    assert got.number == 37 and got.possessions == ["Trinket 37 (DW p34)"]
    got = qe.set_note(p, got, "  A tarnished locket ")
    assert got.possessions == ["Trinket 37 (DW p34): A tarnished locket"]
    with pytest.raises(qe.KitError):
        qe.set_note(p, got, "x" * 201)


def test_note_table_entries_are_optional():
    p = part(NoteStep(step="note", id="trinket", name="Trinket", table="trinkets"), trinkets=TRINKETS)
    assert qe.roll_part(p, DATA, rng=Dice(30)).possessions == ["Trinket 30 (DW p34): A bent nail"]
    blank = qe.roll_part(p, DATA, rng=Dice(80))
    assert blank.text == "" and blank.possessions == ["Trinket 80 (DW p34)"]


def test_place_kit_stows_into_the_kits_backpack_in_slot_mode():
    spec = kit_spec(encumbrance="slots")
    qe.place_kit(spec, _kit(*KIT, gold=11), DATA)
    [pack] = spec.containers
    assert pack.catalog_id == "backpack" and pack.location == CARRIED
    inside = StorageLocation(kind="container", id=pack.instance_id)
    where = {i.catalog_id: i.location for i in spec.items}
    assert {k for k, loc in where.items() if loc == inside} == {"tinder_box", "torch", "waterskin", "rope_50ft"}
    assert where["sword"] == CARRIED and where["chain_mail"] == CARRIED
    assert {i.catalog_id: i.equip for i in spec.items if i.equip} == {"chain_mail": "armor", "sword": "main_hand"}
    assert [(c.denom, c.count) for c in spec.coins] == [("gp", 11)]


def test_place_kit_outside_slot_mode_keeps_everything_carried():
    spec = kit_spec()
    qe.place_kit(spec, _kit(*KIT), DATA)
    assert [c.catalog_id for c in spec.containers] == ["backpack"]
    assert all(i.location == CARRIED for i in spec.items)
    assert next(i.count for i in spec.items if i.catalog_id == "torch") == 3


def test_place_kit_adds_to_carried_gold_and_possessions():
    spec = kit_spec()
    spec.coins = [CoinStack(denom="gp", count=5)]
    kit = _kit(gold=7)
    kit.possessions = ["Trinket 37 (DW p34)"]
    qe.place_kit(spec, kit, DATA)
    assert [(c.denom, c.count) for c in spec.coins] == [("gp", 12)]
    assert spec.other_possessions == ["Trinket 37 (DW p34)"]


def test_a_kit_sack_with_both_hands_full_lands_loose():
    twin = twin_games(dw_slots=True).get(TWIN_ID)
    spec = kit_spec(game=TWIN_ID, encumbrance="slots")
    qe.place_kit(spec, _kit({"id": "sword"}, {"shield": "shield"}, {"id": "sack_small"}, data=twin), twin)
    assert {i.catalog_id: i.equip for i in spec.items if i.equip} == {"sword": "main_hand", "shield": "off_hand"}
    assert "sack_small" in {i.catalog_id for i in spec.items} and not spec.containers


def test_a_subject_that_is_no_class_or_monster_gets_an_unequipped_fallback_dagger():
    kit = qe.roll_kit("no_such_subject", DATA)
    assert "dagger" in kit.inventory and kit.equips == {}


def test_roll_kit_rolls_a_choose_part_once_per_pick(monkeypatch):
    import random
    p = part(ChooseStep(step="choose", id="gear", table="gear", picks=2), gear=GEAR)
    monkeypatch.setattr(qe, "kit_parts", lambda data, class_id, race_id=None: [p])
    kit = qe.roll_kit("fighter", DATA, rng=random.Random(0))
    assert len(kit.inventory) == 2


def test_class_kit_is_the_defined_kit_never_the_heuristic():
    assert qe.class_kit(DATA, "fighter") is DATA.quick_equipment.classes["fighter"]
    assert qe.class_kit(DATA, "wood_elf") is None
    assert qe.class_kit(DATA, None) is None
