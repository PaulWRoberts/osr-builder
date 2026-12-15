"""SSR markup of the shared ShopPicker on the sheet drawer and the wizard step."""
import re

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_draft, save_character, save_draft
from aose.models import CharacterSpec, ClassEntry, CoinStack
from aose.web.app import create_app
from tests.wizard_helpers import drive_wizard_to_equipment, wizard_client
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
REMOVED = ("/equipment/buy", "/equipment/add", "/add-enchanted", "/spell-sources/add",
           "/gems/add", "/jewellery/add", "/possessions/add")


@pytest.fixture
def sheet_html(tmp_path):
    characters_dir = tmp_path / "characters"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    app = create_app(
        data_dir=DATA_DIR, characters_dir=characters_dir, drafts_dir=tmp_path / "drafts",
        examples_dir=examples_dir, settings_path=tmp_path / "settings.json")
    spec = CharacterSpec(
        name="Hero", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": 10}, race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral", coins=[CoinStack(denom="gp", count=100)])
    save_character("hero", spec, characters_dir)
    return TestClient(app, follow_redirects=False).get("/character/hero").text


@pytest.fixture
def wizard_html(tmp_path):
    client = wizard_client(tmp_path)
    draft_id = drive_wizard_to_equipment(client, tmp_path)
    draft = load_draft(draft_id, tmp_path / "drafts")
    draft["gold"] = 100
    save_draft(draft_id, draft, tmp_path / "drafts")
    return client.get(f"/wizard/{draft_id}/equipment").text


def _row(html, item_id):
    return re.search(rf'<tr[^>]*class="[^"]*shop-row[^"]*"[^>]*data-item="{item_id}".*?</tr>',
                     html, re.S).group(0)


def test_sheet_market_rows_have_one_button(sheet_html):
    assert "data-shop-category" in sheet_html
    row = _row(sheet_html, "arrow")
    assert 'data-pick="buy"' in row and 'data-pick="add"' not in row
    assert "×20" in row


def test_sheet_picker_has_both_intents_and_every_found_choice(sheet_html):
    assert 'data-intent="market"' in sheet_html and 'data-intent="found"' in sheet_html
    for choice in ("shop", "enchant", "scribe", "treasure", "note"):
        assert f'data-tab="{choice}"' in sheet_html
    assert "Add an enchanted item" in sheet_html
    assert 'id="ench-select"' in sheet_html


def test_sheet_treasure_choice_keeps_coin_form_and_gem_jewellery_forms(sheet_html):
    assert "/coins/add" in sheet_html
    assert ">Add gem<" in sheet_html and ">Add jewellery<" in sheet_html


def test_sheet_footer_shows_the_purse_and_the_way_out(sheet_html):
    foot = sheet_html[sheet_html.index('data-testid="shop-foot"'):]
    assert re.search(r'data-testid="shop-purse"><span class="k">Carried</span>\s*<b class="num wide">100 gp</b>', foot)
    assert "shop-done" in foot


def test_wizard_picker_buys_only_with_no_tab_bar(wizard_html):
    row = _row(wizard_html, "arrow")
    assert 'data-pick="buy"' in row and 'data-pick="add"' not in row
    assert 'data-tab=' not in wizard_html and 'data-intent=' not in wizard_html


@pytest.mark.parametrize("which", ["sheet_html", "wizard_html"])
def test_no_removed_route_urls_in_page(which, request):
    html = request.getfixturevalue(which)
    for url in REMOVED:
        assert url not in html, url


def test_sheet_buy_counts_every_carried_coin(tmp_path):
    """0 gp but 500 sp carried (worth 50 gp): a 30 gp mule can be bought."""
    import json
    characters_dir = tmp_path / "characters"
    (tmp_path / "examples").mkdir()
    app = create_app(
        data_dir=DATA_DIR, characters_dir=characters_dir, drafts_dir=tmp_path / "drafts",
        examples_dir=tmp_path / "examples", settings_path=tmp_path / "settings.json")
    spec = CharacterSpec(
        name="Hero", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": 10}, race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral", coins=[CoinStack(denom="sp", count=500)])
    save_character("hero", spec, characters_dir)
    client = TestClient(app, follow_redirects=False)
    html = client.get("/character/hero").text
    buy = re.search(r'<button[^>]*data-pick="buy"[^>]*data-item="mule"[^>]*>', _row(html, "mule")).group(0)
    assert "disabled" not in buy
    plate = re.search(r'<button[^>]*data-pick="buy"[^>]*data-item="plate_mail"[^>]*>',
                      _row(html, "plate_mail")).group(0)
    assert "disabled" in plate          # 60 gp: more than the purse holds
    r = client.post("/character/hero/acquire", data={
        "line": json.dumps({"kind": "catalog", "catalog_id": "mule", "count": 1}), "mode": "buy"})
    assert r.status_code == 303, r.text


def _category(html, category_id):
    return re.search(rf'<details[^>]*data-shop-category="{category_id}"[^>]*>.*?</summary>',
                     html, re.S).group(0)


def test_every_shop_category_folds_the_same_way(sheet_html):
    """Every category is a <details> with a count, so a closed one is never
    mistaken for an empty one; everyday categories start open, the rarely
    bought closed."""
    weapons, animals = _category(sheet_html, "weapons"), _category(sheet_html, "animals")
    for summary in (weapons, animals):
        assert 'shop-cat-group' in summary and 'class="shop-cat"' in summary
        assert re.search(r'class="shop-cat-count"><span class="num">\d+</span> items?<', summary)
    assert re.search(r'<details[^>]*\bopen\b', weapons)
    assert not re.search(r'<details[^>]*\bopen\b', animals)
    assert not re.search(r'<div class="shop-cat"', sheet_html)
