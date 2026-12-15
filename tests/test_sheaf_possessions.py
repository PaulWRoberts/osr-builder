"""Sheet III · Possessions: the quiet C5 ledger (ux-report §2 item 1)."""
import re

from fastapi.testclient import TestClient

from aose.characters.storage import save_character
from aose.models import (AnimalInstance, CharacterSpec, ClassEntry, CoinStack,
                         ContainerInstance, ItemInstance)
from aose.models.ruleset import RuleSet
from aose.models.storage import StorageLocation
from aose.web.app import create_app
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
CARRIED = StorageLocation(kind="carried")


def _spec(encumbrance="detailed", **kw):
    return CharacterSpec(
        name="Ledger", race_id="human",
        abilities={"STR": 13, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        alignment="neutral", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        ruleset=RuleSet(encumbrance=encumbrance),
        items=[
            ItemInstance(instance_id="sw", catalog_id="sword", equip="main_hand"),
            ItemInstance(instance_id="dg", catalog_id="dagger", count=3),
            ItemInstance(instance_id="tc", catalog_id="torch", count=6,
                         location=StorageLocation(kind="container", id="bp")),
        ],
        containers=[ContainerInstance(instance_id="bp", catalog_id="backpack", location=CARRIED)],
        coins=[CoinStack(denom="gp", count=25, location=CARRIED),
               CoinStack(denom="sp", count=10, location=StorageLocation(kind="stashed"))],
        animals=[AnimalInstance(instance_id="mu", catalog_id="mule", name="Biscuit")],
        **kw,
    )


def _sheet3(tmp_path, spec):
    chars = tmp_path / "characters"
    chars.mkdir(exist_ok=True)
    save_character("ledger", spec, chars)
    app = create_app(data_dir=DATA_DIR, characters_dir=chars,
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=tmp_path / "settings.json")
    html = TestClient(app, follow_redirects=False).get("/character/ledger").text
    start = html.index('id="sheet-3"')
    nxt = html.find('<section class="leaf', start)
    return html, html[start:nxt if nxt > 0 else len(html)]


def _equipment(sheet3):
    return sheet3[sheet3.index("inv-accordion"):sheet3.index("Other Possessions")]


def test_worn_and_wielded_header_and_no_armour(tmp_path):
    _, s3 = _sheet3(tmp_path, _spec())
    eq = _equipment(s3)
    assert "Worn &amp; wielded" in eq
    assert re.search(r'inv-pane-summary[^"]*">cn<', eq)
    assert '<li class="empty">no armour</li>' in eq


def test_unarmed_is_not_a_possession(tmp_path):
    html, s3 = _sheet3(tmp_path, _spec())
    assert "Unarmed" not in _equipment(s3)
    assert "Unarmed" in html          # it stays on Sheet I's weapon table


def test_quantity_is_a_rubric_times(tmp_path):
    _, s3 = _sheet3(tmp_path, _spec())
    eq = _equipment(s3)
    assert '<span class="x">×3</span>' in eq
    assert '<span class="x">×6</span>' in eq       # inside the backpack


def test_carried_coins_live_only_in_the_purse(tmp_path):
    _, s3 = _sheet3(tmp_path, _spec())
    # the purse coin is the one trigger for the carried-gp overlay
    assert s3.count('data-modal="modal-coin-carried--gp"') == 1
    # coins elsewhere still list under their location
    assert 'data-modal="modal-coin-stashed--sp"' in _equipment(s3)


def test_empty_carrier_still_listed_with_its_card(tmp_path):
    # An animal or vehicle keeps its section when it carries nothing (its card
    # says "listed under its name"), with a ☞ that opens that card.
    html, s3 = _sheet3(tmp_path, _spec())
    eq = _equipment(s3)
    assert re.search(r'data-pane-kind="animal".*?Biscuit</span>\s*<button[^>]*data-modal="modal-companion-mu"', eq, re.S)
    assert 'data-pane-kind="stashed"' in eq          # stashed has the silver
    assert re.search(r'<option[^>]*data-kind="animal"[^>]*>Biscuit', html)


def test_empty_person_location_hidden(tmp_path):
    spec = _spec()
    spec.coins = [c for c in spec.coins if c.location.kind != "stashed"]
    spec.items = [i for i in spec.items if i.location.kind != "stashed"]
    _, s3 = _sheet3(tmp_path, spec)
    assert 'data-pane-kind="stashed"' not in _equipment(s3)


def test_location_header_reads_carried_count(tmp_path):
    _, s3 = _sheet3(tmp_path, _spec())
    eq = _equipment(s3)
    assert re.search(r'Carried</span>\s*<span class="inv-pane-summary">\d+ items?</span>', eq)


def test_glyphs_come_from_item_category(tmp_path):
    _, s3 = _sheet3(tmp_path, _spec())
    eq = _equipment(s3)
    assert "/static/icons/backpack.svg" in eq        # container
    assert "lantern-flame" not in eq                  # no light-source category in data


def test_item_glyph_mapping_is_data_driven():
    from aose.data.loader import GameData
    from aose.sheet.view import item_glyph
    data = GameData.load(DATA_DIR)
    assert item_glyph(data.items["backpack"]) == "backpack"
    assert item_glyph(data.items["sword"]) is None
    staves = [i for i in data.items.values() if i.category == "magic_rods_staves_wands"]
    assert staves and all(item_glyph(i) == "wizard-staff" for i in staves)


def test_detailed_encumbrance_ticks_and_state(tmp_path):
    from aose.engine.encumbrance import MAX_LOAD
    _, s3 = _sheet3(tmp_path, _spec("detailed"))
    enc = s3[s3.index('class="enc'):]
    enc = enc[:enc.index("</button>")]
    for cn in (400, 600, 800):
        assert f"left:{round(cn / MAX_LOAD * 1000) / 10:g}%" in enc
    assert re.search(r"cn carried — <i>[^<]*′</i>", enc)


def test_basic_encumbrance_names_treasure_state_and_draws_no_ticks(tmp_path):
    _, s3 = _sheet3(tmp_path, _spec("basic"))
    enc = s3[s3.index('class="enc'):]
    enc = enc[:enc.index("</button>")]
    assert "<b style" not in enc
    assert "— <i>without treasure</i>" in enc
