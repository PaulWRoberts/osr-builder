import pytest
from pydantic import ValidationError

from aose.models.character_class import CharClass
from aose.models.kit import (ChooseStep, GoldStep, ItemsStep, KitData, KitGrant, KitSpec,
                             KitTable, NoteStep, PlaceholderStep, RollStep)
from aose.models.race import Race


def test_tables_and_rows_take_bare_lists():
    table = KitTable.model_validate([[{"id": "crowbar"}], []])
    assert [len(r.grants) for r in table.rows] == [1, 0]
    assert table.faces() == 2 and table.dice() == "1d2"


def test_spans_map_faces_to_rows():
    table = KitTable.model_validate({"die": "1d6", "rows": [
        {"span": 2, "text": "None"}, {"span": 2, "grants": [{"armor": "leather_armor"}]},
        {"span": 2, "grants": [{"armor": "chain_mail"}]}]})
    assert table.faces() == 6 and table.dice() == "1d6"
    assert [table.row_at(f) for f in (0, 1, 2, 3, 4, 5, 6, 9)] == [1, 1, 1, 2, 2, 3, 3, 3]


def test_a_grant_gives_exactly_one_thing():
    assert KitGrant(id="torch", n="1d6").item_id == "torch"
    assert KitGrant(shield="shield").item_id == "shield"
    for bad in ({}, {"id": "sword", "armor": "chain_mail"}, {"id": "torch", "n": 0},
                {"id": "torch", "n": "lots"}):
        with pytest.raises(ValidationError):
            KitGrant.model_validate(bad)


def test_steps_parse_by_kind():
    spec = KitSpec.model_validate([
        {"step": "items", "id": "basic", "items": [{"id": "backpack"}]},
        {"step": "gold", "id": "gold", "dice": "3d6"},
        {"step": "class"},
        {"step": "roll", "id": "gear", "table": "adventuring_gear", "rolls": 2},
        {"step": "choose", "id": "picks", "table": "adventuring_gear", "picks": 4, "up_to": True},
        {"step": "note", "id": "trinket", "die": "1d100", "page": "DW p34"},
        {"step": "race"},
    ])
    assert [type(s) for s in spec.steps] == [ItemsStep, GoldStep, PlaceholderStep, RollStep,
                                             ChooseStep, NoteStep, PlaceholderStep]


def test_bad_steps_are_refused():
    for bad in ({"step": "gold", "id": "g", "dice": "lots"},
                {"step": "note", "id": "t"},
                {"step": "roll", "id": "r", "table": "t", "rolls": 0},
                {"step": "heuristic", "id": "h"},
                {"step": "shop", "id": "s"}):
        with pytest.raises(ValidationError):
            KitSpec.model_validate([bad])


def test_kit_data_defaults_to_no_kit():
    kit = KitData()
    assert kit.steps == [] and kit.classes == {} and kit.heuristic is None


def test_classes_and_races_may_carry_a_kit():
    assert CharClass.model_fields["kit"].default is None
    assert Race.model_fields["kit"].default is None
