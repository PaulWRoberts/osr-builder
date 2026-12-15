"""Ship weaponry on the vessel card, the inventory pane and the item pop-up."""

from aose.data.loader import GameData
from aose.engine.detail import item_card
from aose.models import CharacterSpec, ClassEntry, ItemInstance, VehicleInstance
from aose.models.storage import StorageLocation
from aose.sheet.companions_view import companions_block
from aose.sheet.view import build_sheet
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))
HOLD = StorageLocation(kind="vehicle", id="v1")


def _spec(vessel, items=(), **vehicle):
    return CharacterSpec(
        name="Captain",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="neutral",
        items=list(items),
        vehicles=[VehicleInstance(instance_id="v1", catalog_id=vessel,
                                  hull_max=vehicle.pop("hull_max", 80), **vehicle)],
    )


def _card(spec):
    return companions_block(spec, DATA).vehicles[0]


def test_longship_card_shows_mounted_catapult():
    spec = _spec("longship", weapons=["catapult"],
                 items=[ItemInstance(instance_id="c1", catalog_id="catapult")])
    card = _card(spec)
    [row] = card.weapons
    assert (row.row_id, row.catalog_id, row.built_in) == ("v1_w0_catapult", "catapult", False)
    assert [(r.crew, r.thac0, r.fires_every_rounds) for r in row.crew_table] == [
        (2, 19, 10), (3, 19, 8), (4, 17, 5)]
    assert row.range == "150–300 yards"
    assert card.weapon_slots == [("catapult", 1, 1)]
    assert card.weapon_options == []            # the one slot is full
    assert card.cargo_used == 10000
    assert card.required_crew == "Captain, 75 crew (60 when rowing only)"
    assert card.holds == 1                      # Sell/Release stay disabled


def test_weapon_options_list_fitting_weapons_in_pack_or_hold():
    spec = _spec("galley_large", items=[
        ItemInstance(instance_id="c1", catalog_id="catapult"),
        ItemInstance(instance_id="r1", catalog_id="ram_galley_large", location=HOLD),
        ItemInstance(instance_id="r2", catalog_id="ram_galley_small"),
        ItemInstance(instance_id="c2", catalog_id="catapult",
                     location=StorageLocation(kind="stashed")),
    ])
    card = _card(spec)
    assert sorted(card.weapon_options) == [("c1", "Catapult", "pack"),
                                           ("r1", "Ram, large galley", "hold")]
    assert card.weapon_slots == [("ram", 0, 1), ("catapult", 0, 2)]


def test_war_galley_lists_built_in_ram():
    card = _card(_spec("galley_war", hull_max=150))
    [ram] = card.weapons
    assert ram.built_in and ram.row_id is None
    assert (ram.damage_vs_ships, ram.damage_vs_monsters) == ("(1d6+5) × 10", "6d6")
    assert card.weapon_slots == [("ram", 1, 1), ("catapult", 0, 3)]


def test_unarmed_vessel_has_no_weaponry():
    card = _card(_spec("sailing_ship_large"))
    assert card.weapons == [] and card.weapon_slots == [] and card.weapon_options == []


def test_raft_card_sections_and_price():
    card = _card(_spec("raft_professional", hull_max=15, sections=3))
    assert (card.per_section, card.sections, card.max_sections) == (True, 3, 12)
    assert card.section_cost_gp == 100
    assert card.cost_gp == 300
    assert card.cargo_capacity == 30000


def test_inventory_pane_shows_mounted_weapons_as_equipped():
    spec = _spec("longship", weapons=["catapult"])
    sheet = build_sheet(spec, DATA)
    group = next(g for g in sheet.inventory_groups if g.kind == "vehicle")
    assert group.caps.has_equipped and group.has_equipped
    assert [r.instance_id for r in group.equipped] == ["v1_w0_catapult"]
    assert [(w.slot, w.item_id, w.catalog_id) for w in group.equipped_worn] == [
        ("catapult", "v1_w0_catapult", "catapult")]


def test_unarmed_vessel_pane_has_no_equipped_section():
    sheet = build_sheet(_spec("sailing_ship_large"), DATA)
    group = next(g for g in sheet.inventory_groups if g.kind == "vehicle")
    assert not group.caps.has_equipped


def test_catapult_detail_card():
    stats = {s.label: s.value for s in item_card(DATA.items["catapult"]).stats}
    assert stats["Type"] == "Ship Weapon (catapult)"
    assert stats["Range"] == "150–300 yards"
    assert stats["2 crew"] == "THAC0 19 [+0], fires every 10 rounds"
    assert stats["4 crew"] == "THAC0 17 [+2], fires every 5 rounds"
    assert "longship" in stats["Fits"].lower()
    ram = {s.label: s.value for s in item_card(DATA.items["ram_galley_small"]).stats}
    assert ram["THAC0"] == "19 [+0]"
    assert ram["Damage"] == "(1d4+4) × 10 hull vs ships; 3d8 hp vs monsters"


def test_vessel_detail_card_shows_sections_and_weaponry():
    raft = {s.label: s.value for s in item_card(DATA.items["raft_professional"]).stats}
    assert raft["Cargo"] == "10000 cn per 10′ × 10′ section"
    assert raft["Sections"] == "1–12"
    war = {s.label: s.value for s in item_card(DATA.items["galley_war"]).stats}
    assert war["Weaponry"] == "1 ram, 3 catapults (ram built in)"


# ── SSR markup ──────────────────────────────────────────────────────────────

def _sheet_html(tmp_path, spec):
    from fastapi.testclient import TestClient
    from aose.characters import save_character
    from aose.web.app import create_app
    examples = tmp_path / "examples"
    examples.mkdir()
    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=examples,
                     settings_path=tmp_path / "settings.json")
    save_character("cap", spec, tmp_path / "characters")
    return TestClient(app, follow_redirects=False).get("/character/cap").text


def test_sheet_markup_mount_and_weaponry(tmp_path):
    spec = _spec("galley_large", hull_max=120, weapons=["catapult"],
                 items=[ItemInstance(instance_id="c1", catalog_id="catapult")])
    html = _sheet_html(tmp_path, spec)
    assert "Weaponry" in html
    assert "Catapults 1/2" in html
    assert 'action="/character/cap/vehicle/v1/weapon"' in html
    assert "Mount on Galley, large" in html
    assert 'id="modal-item-vehicle-v1-eq-v1_w0_catapult"' in html     # the Unequip modal
    assert 'data-modal="modal-item-vehicle-v1-eq-v1_w0_catapult"' in html


def test_sheet_markup_raft_sections(tmp_path):
    spec = _spec("raft_professional", hull_max=10, sections=2)
    html = _sheet_html(tmp_path, spec)
    assert 'action="/character/cap/vehicle/v1/sections"' in html
    assert "100 gp per added section" in html


def test_non_ship_weapon_ids_on_a_vessel_are_skipped_but_keep_indexes():
    spec = _spec("galley_large", hull_max=120, weapons=["sword", "catapult"])
    card = _card(spec)
    assert [r.row_id for r in card.weapons] == ["v1_w1_catapult"]
    group = next(g for g in build_sheet(spec, DATA).inventory_groups if g.kind == "vehicle")
    assert [r.instance_id for r in group.equipped] == ["v1_w1_catapult"]


def test_sheet_markup_raft_resize_button(tmp_path):
    html = _sheet_html(tmp_path, _spec("raft_professional", hull_max=10, sections=2))
    assert "data-reset-refused" in html and ">Resize<" in html
