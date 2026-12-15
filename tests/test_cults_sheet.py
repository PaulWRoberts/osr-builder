"""The sheet's Faith: the worshipped cult, the marks of servitude earned so
far, cult notes on spells, and joining or changing faith in play."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.loader import GameData
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.models.character import SpellSlot
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from aose.web.settings_routes import source_adds
from tests.conftest import set_strict
from tests.settings_helpers import use_ruleset
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}
DG = "ose_demonic_grimoire"
ON = RuleSet(content_sources=[DG, "carcass_crawler_4"],
             cults_demonic_grimoire=True, cults_carcass_crawler_4=True)


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def spec(level=4, cult="avaraz", alignment="chaos", ruleset=ON, class_id="cleric", slots=()):
    return CharacterSpec(
        name="Vel", race_id="human", alignment=alignment,
        abilities={s: 12 for s in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        classes=[ClassEntry(class_id=class_id, level=level, hp_rolls=[4] * level,
                            slots=list(slots))],
        ruleset=ruleset, cult=cult)


@pytest.fixture
def client(tmp_path, monkeypatch):
    set_strict(monkeypatch, False)
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, ON)
    (tmp_path / "examples").mkdir(exist_ok=True)
    app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=settings_path)
    c = TestClient(app, follow_redirects=False)
    c.characters = tmp_path / "characters"
    return c


def _save(client, s):
    cid = uuid4().hex
    save_character(cid, s, client.characters)
    return cid


def test_sheet_faith_and_marks(data):
    sheet = build_sheet(spec(level=4), data)
    assert sheet.faith.card["name"] == "Avaraz"
    assert [m["level"] for m in sheet.faith.marks_earned] == [1, 2]
    assert sheet.faith.marks_earned[0]["text"] == "Chill skin."


def test_sheet_no_faith_without_cult(data):
    sheet = build_sheet(spec(cult=None), data)
    assert sheet.faith is None
    assert sheet.faith_offer is True
    assert any(c["id"] == "avaraz" for g in sheet.faith_options for c in g["cults"])
    assert build_sheet(spec(cult=None, class_id="fighter"), data).faith_offer is False


def test_sheet_renders_with_inactive_cult_slot(data):
    slot = SpellSlot(level=1, spell_id="avaraz_frozen_heart")
    off = ON.model_copy(update={"cults_demonic_grimoire": False})
    sheet = build_sheet(spec(level=2, ruleset=off, slots=[slot]), data)
    assert sheet.faith is None


def test_spell_rows_name_cult(data):
    sheet = build_sheet(spec(level=2), data)
    divine = next(b for b in sheet.spells if b.caster_type == "divine")
    frozen = next(s for s in divine.known if s.id == "avaraz_frozen_heart")
    assert frozen.cult_name == "Avaraz" and frozen.replaces_name == "Purify Food and Water"


def test_sheet_join_cult_route(client):
    cid = _save(client, spec(cult=None))
    r = client.post(f"/character/{cid}/cult", data={"cult_id": "avaraz"})
    assert r.status_code == 303
    assert load_character(cid, client.characters).cult == "avaraz"
    client.post(f"/character/{cid}/cult", data={"cult_id": ""})
    assert load_character(cid, client.characters).cult is None


def test_sheet_join_rejects_wrong_alignment(client):
    cid = _save(client, spec(cult=None, alignment="law"))
    assert client.post(f"/character/{cid}/cult", data={"cult_id": "avaraz"}).status_code == 400


def test_strict_blocks_changing_cult(client, monkeypatch):
    set_strict(monkeypatch, True)
    cid = _save(client, spec(cult="avaraz"))
    assert client.post(f"/character/{cid}/cult", data={"cult_id": ""}).status_code == 400
    fresh = _save(client, spec(cult=None))
    assert client.post(f"/character/{fresh}/cult", data={"cult_id": "avaraz"}).status_code == 303


def test_sheet_page_shows_faith(client):
    cid = _save(client, spec())
    html = client.get(f"/character/{cid}").text
    assert "Avaraz" in html and "Chill skin." in html and "modal-faith" in html


def test_source_adds_leaves_cults_to_their_rule(data):
    hint = source_adds(data, DG)
    assert "cult" not in hint
    assert "cult" not in source_adds(data, "carcass_crawler_4")
    assert "cult" not in source_adds(data, "carcass_crawler_6")
    cult_spells = sum(1 for s in data.spells.values() if s.source == DG and s.cult)
    plain = sum(1 for s in data.spells.values() if s.source == DG and not s.cult)
    assert cult_spells and (f"{plain} spells" in hint or plain == 0)


def test_strict_sheet_hides_change_form(data):
    assert build_sheet(spec(), data, strict=True).faith_offer is False
    assert build_sheet(spec(cult=None), data, strict=True).faith_offer is True


def test_print_sheet_shows_faith(client):
    cid = _save(client, spec())
    html = client.get(f"/character/{cid}/print").text
    assert "Faith" in html and "Chill skin." in html


def test_enabled_rule_labels_are_unique(data):
    """The sheet keys its rule list by label: two books' rules must not share one."""
    from aose.sheet.view import _enabled_optional_rules
    every = RuleSet(content_sources=list(data.sources),
                    **{f: True for f, info in RuleSet.model_fields.items() if info.annotation is bool})
    labels = _enabled_optional_rules(every, data)
    assert len(labels) == len(set(labels)), [l for l in labels if labels.count(l) > 1]
