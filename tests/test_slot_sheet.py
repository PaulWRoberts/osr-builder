from fastapi.testclient import TestClient

from aose.characters import save_character
from aose.characters.storage import load_character
from aose.engine.slots import SlotFill, carried_load, slot_movement
from aose.paths import game_dir
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.slot_helpers import dw, hero, inside, item, morgan, ose, pack
from tests.twin import EXAMPLES_DIR


def _backpack(sheet):
    carried = next(g for g in sheet.inventory_groups if g.kind == "carried")
    return next(c for c in carried.containers if c.instance_id == "morgan-pack")


def test_slot_sheet_for_morgan():
    data = ose()
    sheet = build_sheet(morgan(data), data)
    se = sheet.slot_encumbrance
    assert (se.equipped, se.packed, se.equipped_band, se.packed_band, se.band) == (6, 4, 2, 0, 2)
    assert (se.equipped_bands, se.packed_bands, se.str_shift) == ([3, 5, 7, 9], [10, 12, 14, 16], 0)
    assert (se.movement, se.encounter) == ([120, 90, 60, 30], [40, 30, 20, 10])   # review M6
    assert sheet.movement_base == 60
    assert sheet.carried_weight_cn is None and sheet.encumbrance_table is None
    assert sheet.current_weight_band is None
    assert sheet.encumbrance_description == (
        "Movement is set by the items you carry: equipped and packed items are counted "
        "separately, and the slower band applies.")
    assert _backpack(sheet).slot_fill == SlotFill(used=4, capacity=None)


def test_dw_sheet_uses_its_own_terms_and_capacity():
    data = dw()
    sheet = build_sheet(morgan(data), data)
    assert sheet.encumbrance_description.startswith("Speed is set by the items you carry: equipped and stowed")
    assert _backpack(sheet).slot_fill == SlotFill(used=4, capacity=10)


def test_no_slot_keys_outside_slot_mode():
    data = ose()
    dumped = build_sheet(morgan(data, encumbrance="detailed"), data).model_dump(mode="json")
    assert "slot_encumbrance" not in dumped
    assert all("slot_fill" not in c for g in dumped["inventory_groups"] for c in g["containers"])


def test_switching_thorin_to_slots_and_back():          # Review Focus 2
    data = ose()
    # The bundled thorin carries nothing, so give him gear to count.
    thorin = load_character("thorin", EXAMPLES_DIR).model_copy(update={
        "items": [item("crowbar"), item("rope_50ft", at=inside("bp"))],
        "containers": [pack("backpack", "bp")]})
    before = build_sheet(thorin, data).model_dump(mode="json")
    slotted = thorin.model_copy(update={"ruleset": thorin.ruleset.model_copy(update={"encumbrance": "slots"})})
    sheet, load = build_sheet(slotted, data), carried_load(slotted, data)
    assert (sheet.slot_encumbrance.equipped, sheet.slot_encumbrance.packed) == (load.equipped, load.packed)
    assert load.equipped + load.packed > 0
    assert sheet.movement_base == slot_movement(slotted, data)
    back = slotted.model_copy(update={"ruleset": thorin.ruleset})
    assert build_sheet(back, data).model_dump(mode="json") == before


def test_over_the_limit_cannot_move():                  # Review Focus 2
    data = ose()
    sheet = build_sheet(hero(data, items=[item("crowbar", 10)]), data)
    assert sheet.movement_base == 0 and sheet.slot_encumbrance.band is None


def test_print_sheet_has_the_slot_row(tmp_path):
    (tmp_path / "examples").mkdir()
    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=tmp_path / "settings.json")
    save_character("morgan", morgan(ose()), tmp_path / "characters")
    html = TestClient(app).get("/character/morgan/print").text
    assert "6/9 · 4/16 items" in html
    assert "<strong>Backpack</strong> (4 items)" in html and "/400 cn)" not in html   # review M6
