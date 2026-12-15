"""Sheets and export disguise unidentified magic; stats stay identical."""
from aose.engine.proficiency import ProfileAllowance, WeaponAllowance
import json

import pytest

from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry
from aose.models.character import ItemInstance, MagicItemInstance
from aose.sheet.view import build_sheet
from aose.paths import game_dir


@pytest.fixture(scope="module")
def data():
    return GameData.load(game_dir("ose"))


def armed_spec():
    return CharacterSpec(
        name="Ada", race_id="human", alignment="neutral",
        abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        classes=[ClassEntry(class_id="fighter", hp_rolls=[8])],
        items=[ItemInstance(instance_id="sw1", catalog_id="sword", enchantment_id="sword_plus_1",
                            equip="main_hand", identified=False),
               ItemInstance(instance_id="p1", catalog_id="potion_clairaudience", count=2,
                            identified=False)],
        magic_items=[
            MagicItemInstance(instance_id="ring1", catalog_id="ring_protection_plus_1",
                              equipped=True, identified=False),
            MagicItemInstance(instance_id="wand1", catalog_id="wand_cold", identified=False,
                              charges_max=10, charges_remaining=10)])


def test_sheet_stats_match_when_disguised(data):
    spec = armed_spec()
    hidden, shown = build_sheet(spec, data), build_sheet(spec, data, reveal=True)
    assert (hidden.ac_descending, hidden.ac_ascending) == (shown.ac_descending, shown.ac_ascending)
    assert [(s.name, s.modified) for s in hidden.saves] == [(s.name, s.modified) for s in shown.saves]
    assert [(a.to_hit_thac0, a.to_hit_ascending, a.damage) for a in hidden.attacks] == \
        [(a.to_hit_thac0, a.to_hit_ascending, a.damage) for a in shown.attacks]
    # The ring really does count: AC better than without it.
    bare = armed_spec()
    bare.magic_items = []
    assert hidden.ac_descending < build_sheet(bare, data).ac_descending


def test_sheet_payload_has_no_true_identity(data):
    payload = build_sheet(armed_spec(), data).model_dump_json()
    for secret in ("Ring of Protection", "ring_protection_plus_1", "sword_plus_1", "Sword +1",
                   "Wand of Cold", "wand_cold", "Clairaudience", "potion_clairaudience"):
        assert secret not in payload, secret
    for shown in ("Unidentified ring", "Unidentified Sword", "Unidentified wand", "Unidentified potion"):
        assert shown in payload, shown
    sheet = json.loads(payload)
    assert '"charges_max":10' not in payload and sheet


def test_reveal_shows_truth(data):
    payload = build_sheet(armed_spec(), data, reveal=True).model_dump_json()
    assert "Ring of Protection +1" in payload


def test_export_route_disguises(tmp_path):
    from fastapi.testclient import TestClient
    from aose.characters import save_character
    from aose.web.app import create_app
    examples = tmp_path / "examples"
    examples.mkdir()
    app = create_app(data_dir=game_dir("ose"),
                     characters_dir=tmp_path / "characters", drafts_dir=tmp_path / "drafts",
                     examples_dir=examples, settings_path=tmp_path / "settings.json")
    save_character("ada", armed_spec(), tmp_path / "characters")
    client = TestClient(app, follow_redirects=False)
    exported = client.get("/character/ada/export").text
    assert "ring_protection_plus_1" not in exported and "sword_plus_1" not in exported
    assert "Unidentified ring" in exported
    # The owner page also carries the full magic-item Add catalog by design,
    # so only its sheet payload must be disguised.
    page = client.get("/character/ada").text
    assert "Unidentified ring" in page and "Unidentified Sword" in page
    assert "Sword +1" not in page
    printed = client.get("/character/ada/print").text
    assert "Ring of Protection" not in printed


def test_unidentified_rows_hide_bonus_summary(data):
    """Bonuses apply to the totals, but the item row doesn't spell them out."""
    sheet = build_sheet(armed_spec(), data)
    rows = [m for g in sheet.inventory_groups
            for m in [*g.equipped_magic, *g.magic_items, *g.enchanted]
            if m.instance_id in ("ring1", "sw1")]
    assert {m.instance_id for m in rows} == {"ring1", "sw1"}
    assert all(m.modifier_summary == [] for m in rows)
    revealed = build_sheet(armed_spec(), data, reveal=True)
    assert any(m.modifier_summary for g in revealed.inventory_groups
               for m in [*g.equipped_magic, *g.magic_items, *g.enchanted] if m.instance_id == "ring1")


def test_rods_staves_wands_weigh_the_same_disguised(data):
    """Review #1: treasure weight comes from the id prefix; disguise must keep it."""
    from aose.engine import encumbrance
    from aose.engine.identify import disguise
    ids = [i.id for i in data.items.values() if i.category == "magic_rods_staves_wands"]
    assert ids
    for cid in ids:
        spec = armed_spec()
        spec.magic_items = [MagicItemInstance(instance_id="x", catalog_id=cid, identified=False)]
        spec.items = [ItemInstance(instance_id="p", catalog_id=cid, identified=False)] \
            if not getattr(data.items[cid], "equippable", False) and data.items[cid].max_charges is None \
            and not data.items[cid].charge_dice else []
        shown, overlay = disguise(spec, data)
        assert encumbrance.treasure_weight_cn(shown, overlay) == encumbrance.treasure_weight_cn(spec, data), cid
        assert encumbrance.carried_weight_cn(shown, overlay) == encumbrance.carried_weight_cn(spec, data), cid
        assert cid not in shown.model_dump_json()


def test_braces_in_appearance_do_not_break_the_sheet(data):
    """Review #2: the referee's text is spliced into a format template."""
    spec = armed_spec()
    spec.items[0].appearance = "a blade etched {runes} {0}"
    payload = build_sheet(spec, data).model_dump_json()
    assert "a blade etched {runes} {0} (unidentified)" in payload


def test_equip_errors_do_not_name_unidentified_items(data):
    """Review #3: a class-restricted equip attempt must not echo the real name."""
    from aose.engine.inventory_actions import equip_thing
    spec = armed_spec()
    spec.items[0].equip = None
    spec.items[0].enchantment_id = "sword_plus_1_vs_undead"
    with pytest.raises(ValueError) as error:
        equip_thing(spec, "enchanted", "sw1", data=data, allowed_weapons=WeaponAllowance((ProfileAllowance(frozenset({"dagger"})),)))
    assert "Sword +1" not in str(error.value) and "undead" not in str(error.value).lower()
    assert "Unidentified Sword" in str(error.value)
    with pytest.raises(ValueError) as error:
        equip_thing(spec, "magic", "wand1", data=data)
    assert "wand_cold" not in str(error.value) and "Cold" not in str(error.value)
