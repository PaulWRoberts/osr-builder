"""Item detail cards follow the rules in play and an item's real stats:
the Variable Weapon Damage die, and enchanted weapons/armour's composed stats."""
from uuid import uuid4

import pytest

from aose.data.loader import GameData
from aose.engine import identify
from aose.engine.shop import _build_row, shop_categories
from aose.models import CharacterSpec, ClassEntry, ItemInstance, RuleSet
from aose.sheet.view import build_sheet, enchanted_items_view
from tests.content_helpers import ALL_SOURCES
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
VARIABLE = RuleSet(variable_weapon_damage=True)
STANDARD = RuleSet()


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def _inst(cid, **kw):
    return ItemInstance(instance_id=uuid4().hex, catalog_id=cid, **kw)


def _stats(card) -> dict[str, str]:
    return {s.label: s.value for s in card.stats}


def _row_card(data, cid, ruleset, **kw):
    inst = _inst(cid, **kw)
    return _build_row(cid, 1, data, inst=inst, ruleset=ruleset).detail


# ── Variable Weapon Damage ────────────────────────────────────────────────────

def test_owned_card_uses_the_variable_die_when_the_rule_is_on(data):
    assert _stats(_row_card(data, "sword", VARIABLE))["Damage"] == "1d8"
    assert _stats(_row_card(data, "sword", STANDARD))["Damage"] == "1d6"


def test_two_handed_die_shows_only_under_variable_damage(data):
    on = _stats(_row_card(data, "bastard_sword", VARIABLE))
    assert on["Damage"] == "1d6+1" and on["Damage (2H)"] == "1d8+1"
    off = _stats(_row_card(data, "bastard_sword", STANDARD))
    assert off["Damage"] == "1d6" and "Damage (2H)" not in off


def test_variable_die_composes_with_condition(data):
    rules = RuleSet(variable_weapon_damage=True, weaker_materials=True,
                    content_sources=ALL_SOURCES)
    card = _row_card(data, "sword", rules, material_id="bronze", condition="bent")
    assert _stats(card)["Damage"] == "1d8-1"


def test_shop_card_follows_the_rule(data):
    def sword_damage(ruleset):
        for cat in shop_categories(data, ruleset):
            for row in cat.items:
                if row.id == "sword":
                    return _stats(row.detail)["Damage"]
    assert sword_damage(VARIABLE) == "1d8"
    assert sword_damage(STANDARD) == "1d6"


# ── Enchanted items ───────────────────────────────────────────────────────────

def _enchanted_card(data, inst, ruleset=STANDARD):
    [view] = enchanted_items_view([inst], data, ruleset=ruleset)
    return view.detail


def test_enchanted_weapon_card_shows_material_magic_weight_and_price(data):
    rules = RuleSet(enhanced_materials=True, content_sources=ALL_SOURCES)
    inst = _inst("sword", enchantment_id="sword_plus_1", material_id="adamantine")
    stats = _stats(_enchanted_card(data, inst, rules))
    assert stats["Type"] == "Weapon"
    assert stats["Damage"] == "1d6"
    assert stats["Attack"] == "+1"          # adamantine, separate from the magic bonus
    assert stats["Magic"] == "+1"
    assert stats["Weight"] == "60 cn"
    assert stats["Cost"] == "1,000 gp"      # adamantine sword; enchantment never priced


def test_enchanted_card_uses_the_variable_die(data):
    inst = _inst("sword", enchantment_id="sword_plus_1")
    assert _stats(_enchanted_card(data, inst, VARIABLE))["Damage"] == "1d8"


def test_enchanted_mithral_armour_card_is_half_weight(data):
    rules = RuleSet(enhanced_materials=True, content_sources=ALL_SOURCES)
    inst = _inst("chain_mail", enchantment_id="armour_plus_1", material_id="mithral")
    stats = _stats(_enchanted_card(data, inst, rules))
    assert stats["Type"] == "Armour"
    assert stats["Magic"] == "+1"
    assert stats["Weight"] == "200 cn"


def test_enchanted_card_carries_material_notes(data):
    inst = _inst("dagger", enchantment_id="generic_plus_1", material_id="silver")
    card = _enchanted_card(data, inst)
    assert any(n.startswith("Silver") for n in card.notes)


def test_unidentified_enchanted_card_shows_only_the_mundane_item(data):
    spec = CharacterSpec(
        name="Hero", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": 10}, race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        items=[_inst("sword", enchantment_id="sword_plus_1", material_id="silver",
                     identified=False)])
    shown, overlay = identify.disguise(spec, data)
    [view] = enchanted_items_view(shown.items, overlay, ruleset=shown.ruleset)
    stats = _stats(view.detail)
    assert view.name == "Unidentified Silver Sword"
    assert "Magic" not in stats
    assert stats["Damage"] == "1d6"
    assert stats["Cost"] == "100 gp"        # silver sword, nothing for the enchantment


def test_sheet_enchanted_rows_carry_cards(data):
    spec = CharacterSpec(
        name="Hero", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": 10}, race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral", ruleset=VARIABLE,
        items=[_inst("sword", enchantment_id="sword_plus_1")])
    sheet = build_sheet(spec, data)
    rows = [mi for mi in sheet.magic_items if mi.category == "enchanted"]
    assert rows and _stats(rows[0].detail)["Damage"] == "1d8"


def test_enchanted_item_modal_renders_its_card(tmp_path):
    import re

    from fastapi.testclient import TestClient

    from aose.characters import save_character
    from aose.web.app import create_app

    (tmp_path / "examples").mkdir()
    app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=tmp_path / "settings.json")
    client = TestClient(app, follow_redirects=False)
    inst = _inst("sword", enchantment_id="sword_plus_1", material_id="adamantine")
    spec = CharacterSpec(
        name="Hero", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": 10}, race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral", items=[inst],
        ruleset=RuleSet(enhanced_materials=True, content_sources=ALL_SOURCES))
    save_character("hero", spec, tmp_path / "characters")
    html = client.get("/character/hero").text
    modal = re.search(rf'id="modal-magic-{inst.instance_id}".*?</dialog>|'
                      rf'id="modal-magic-{inst.instance_id}".*?class="row-actions"', html, re.S)
    assert modal, "enchanted item modal missing"
    body = modal.group(0)
    assert "detail-stats" in body
    assert re.search(r"<dt>Magic</dt>\s*<dd>\+1</dd>", body)
    assert re.search(r"<dt>Attack</dt>\s*<dd>\+1</dd>", body)
