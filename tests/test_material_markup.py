"""Sheet markup for materials and weapon condition (real Svelte SSR in tests)."""
import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from aose.characters import save_character
from aose.models import (CharacterSpec, ClassEntry, CoinStack, ItemInstance,
                         Retainer, RuleSet)
from aose.web.app import create_app
from tests.content_helpers import ALL_SOURCES
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
RULES = RuleSet(weaker_materials=True, enhanced_materials=True, dominant_material="bronze",
                content_sources=ALL_SOURCES)


def _inst(cid, **kw):
    return ItemInstance(instance_id=uuid4().hex, catalog_id=cid, **kw)


def _spec(items=(), gp=100):
    return CharacterSpec(
        name="Hero", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": 10}, race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral", items=list(items), ruleset=RULES,
        coins=[CoinStack(denom="gp", count=gp)])


@pytest.fixture
def client(tmp_path):
    (tmp_path / "examples").mkdir()
    app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=tmp_path / "settings.json")
    c = TestClient(app, follow_redirects=False)
    c.characters_dir = tmp_path / "characters"
    return c


def _form(html, instance_id, op):
    """The condition form for ``instance_id`` posting ``op``: (action, button text)."""
    for m in re.finditer(r'<form method="post" action="([^"]+/condition)"[^>]*>(.*?)</form>', html, re.S):
        body = m.group(2)
        if f'value="{instance_id}"' in body and f'value="{op}"' in body:
            return m.group(1), re.sub(r"<[^>]+>", "", body).strip()
    return None


def test_shop_row_material_select_defaults_to_the_dominant_material(client):
    save_character("hero", _spec(), client.characters_dir)
    html = client.get("/character/hero").text
    row = re.search(r'<tr class="shop-row[^"]*"[^>]*data-item="sword".*?</tr>', html, re.S).group(0)
    select = re.search(r'<select class="material-select" data-material-for="sword".*?</select>', row, re.S)
    assert select
    assert re.search(r'<option value="bronze"[^>]*selected', select.group(0))
    assert '<span class="num">10</span> gp' in row


def test_condition_forms_post_to_the_owner_route(client):
    bent = _inst("sword", material_id="bronze", condition="bent")
    dead = _inst("spear", material_id="bronze", condition="destroyed")
    theirs = _inst("sword", material_id="bronze")
    pc = _spec([bent, dead])
    pc.retainers = [Retainer(id="r1", spec=_spec([theirs]), loyalty=7)]
    save_character("hero", pc, client.characters_dir)
    html = client.get("/character/hero").text

    action, label = _form(html, bent.instance_id, "damage")
    assert action == "/character/hero/inventory/condition" and label == "Break"
    action, label = _form(html, bent.instance_id, "repair")
    assert action == "/character/hero/inventory/condition"
    assert re.fullmatch(r"Repair \([\d.]+ gp\)", label)
    assert _form(html, theirs.instance_id, "damage") == (
        "/character/hero/retainer/r1/inventory/condition", "Bend")
    # destroyed: tagged and struck in the pane, no condition or equip forms
    assert _form(html, dead.instance_id, "damage") is None
    dead_row = re.search(r'<li class="clickable destroyed"[^>]*>.*?</li>', html, re.S).group(0)
    assert "Destroyed" in dead_row and "(destroyed)" not in dead_row
    modal = re.search(rf'id="modal-item-carried-{dead.instance_id}".*?</div>\s*</div>', html, re.S)
    assert modal and "Equip</button>" not in modal.group(0)


# ── an owned weapon's item card shows the weapon it is ─────────────────────

def _card(inst, ruleset=RULES):
    from aose.data.loader import GameData
    from aose.engine.shop import _build_row
    row = _build_row(inst.catalog_id, inst.count, GameData.load(DATA_DIR), inst=inst,
                     ruleset=ruleset)
    return {s.label: s.value for s in row.detail.stats}, row.detail.notes


def test_item_card_shows_condition_damage_material_weight_and_price():
    stats, notes = _card(_inst("sword", material_id="bronze", condition="bent"))
    assert stats["Damage"] == "1d6-1" and stats["Attack"] == "−1"
    assert [n.split(":")[0] for n in notes] == ["Bent"]
    assert stats["Cost"] == "10 gp" and stats["Weight"] == "60 cn"
    stats, _ = _card(_inst("sword", material_id="bronze", condition="broken"))
    assert stats["Damage"] == "½·1d6"
    stats, _ = _card(_inst("sword", material_id="mithral"))
    assert stats["Weight"] == "30 cn"
    stats, notes = _card(_inst("sword", material_id="adamantine"))
    assert stats["Cost"] == "5,000 gp" and stats["Attack"] == "+1"
    assert notes and notes[0].startswith("Adamantine:")
    stats, _ = _card(_inst("spear", material_id="bronze", condition="destroyed"))
    assert stats["Cost"] == "0 gp"


def test_shop_card_stays_the_catalog_item():
    from aose.data.loader import GameData
    from aose.engine import acquire
    data = GameData.load(DATA_DIR)
    ctx = acquire.wizard_context(RULES, ["fighter"], data)
    sword = next(i for c in acquire.catalog(data, ctx).shop for i in c.items if i.id == "sword")
    stats = {s.label: s.value for s in sword.detail.stats}
    assert stats["Damage"] == "1d6" and "Attack" not in stats and stats["Weight"] == "60 cn"


def test_worn_mithral_row_renders_half_weight(client):
    mail = _inst("chain_mail", material_id="mithral", equip="armor")
    save_character("hero", _spec([mail]), client.characters_dir)
    html = client.get("/character/hero").text
    row = re.search(rf'<li[^>]*data-modal="modal-item-equipped-{mail.instance_id}"[^>]*>.*?</li>',
                    html, re.S).group(0)
    assert "Mithral Chain Mail" in row and '<span class="w">200</span>' in row
