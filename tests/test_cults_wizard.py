"""Faith section on the HP & Skills wizard page: which cults are offered, the
worshipper alignment shown on each, and how the pick narrows Identity."""

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, load_draft, save_draft
from aose.data.loader import GameData
from aose.models import RuleSet
from aose.web import wizard
from aose.web.app import create_app
from aose.sheet.faith import cult_card
from tests.conftest import set_strict
from tests.settings_helpers import use_ruleset
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}
CULTS_ON = RuleSet(content_sources=["ose_demonic_grimoire", "carcass_crawler_4"],
                   cults_demonic_grimoire=True, cults_carcass_crawler_4=True)


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    def make(ruleset=None, strict=False):
        set_strict(monkeypatch, strict)
        settings_path = tmp_path / "settings.json"
        use_ruleset(settings_path, ruleset or CULTS_ON)
        (tmp_path / "examples").mkdir(exist_ok=True)
        app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                         drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                         settings_path=settings_path)
        client = TestClient(app, follow_redirects=False)
        client.drafts = tmp_path / "drafts"
        client.characters = tmp_path / "characters"
        return client
    return make


def _to_class_setup(client, cls="cleric"):
    draft_id = client.get("/wizard/new").headers["location"].split("/")[2]
    draft = load_draft(draft_id, client.drafts)
    draft["abilities"] = {"STR": 13, "INT": 11, "WIS": 14, "DEX": 13, "CON": 14, "CHA": 13}
    save_draft(draft_id, draft, client.drafts)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "human"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": cls})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    client.post(f"/wizard/{draft_id}/hp/roll")
    return draft_id


def _setup_page(client, draft_id):
    return client.get(f"/wizard/{draft_id}/class_setup", headers=SPA).json()["data"]


def _card(page, cult_id):
    return next(c for group in page["faith_cults"] for c in group["cults"] if c["id"] == cult_id)


def test_faith_shown_for_level1_cleric_when_rule_on(make_client):
    client = make_client()
    page = _setup_page(client, _to_class_setup(client))
    assert page["show_faith"] is True
    names = [g["source_name"] for g in page["faith_cults"]]
    assert names == ["Demonic Grimoire", "Issue 4"]
    assert page["faith_selected"] is None


def test_faith_hidden_when_no_cult_rule(make_client):
    client = make_client(RuleSet(content_sources=["ose_demonic_grimoire"]))
    assert _setup_page(client, _to_class_setup(client))["show_faith"] is False


@pytest.mark.parametrize("cls", ["fighter", "acolyte"])
def test_faith_hidden_for_non_clerical(make_client, cls):
    client = make_client(RuleSet(content_sources=["ose_demonic_grimoire", "carcass_crawler_4", "carcass_crawler_1"],
                                 cults_demonic_grimoire=True, cults_carcass_crawler_4=True))
    assert _setup_page(client, _to_class_setup(client, cls))["show_faith"] is False


def test_blocked_card_reason_for_paladin(data):
    paladin = [data.classes["paladin"]]
    assert "Lawful" in cult_card(data.cults["klath_karnath"], data, paladin)["blocked"]
    assert cult_card(data.cults["austerus"], data, paladin)["blocked"] is None


def test_cards_show_alignment_and_detail(data):
    card = cult_card(data.cults["austerus"], data, [data.classes["cleric"]])
    assert card["alignments_label"] == "Lawful or Neutral"
    assert cult_card(data.cults["moumb"], data, [])["alignments_label"] == "Any"
    assert [m["level"] for m in card["marks"]] == [1, 2, 3, 4, 5]
    order = next(s for s in card["spells"] if s["name"] == "Order")
    assert order["level"] == 2 and order["replaces_name"] == "Speak with Animals"
    assert order["detail"]["description"]
    avaraz = cult_card(data.cults["avaraz"], data, [data.classes["cleric"]])
    assert avaraz["cleric_weapons_label"] == "Dagger, Javelin, Spear, Staff"


def test_post_cult_stores_and_narrows_alignments(make_client):
    client = make_client()
    draft_id = _to_class_setup(client)
    r = client.post(f"/wizard/{draft_id}/cult", data={"cult_id": "klath_karnath"})
    assert r.status_code == 303
    draft = load_draft(draft_id, client.drafts)
    assert draft["cult"] == "klath_karnath"
    page = _setup_page(client, draft_id)
    assert page["faith_selected"] == "klath_karnath"
    data = client.app.state.games.get("ose")
    assert {o["id"] for o in wizard._identity_alignment_options(draft, data)} == {"neutral", "chaos"}
    client.post(f"/wizard/{draft_id}/cult", data={"cult_id": ""})
    assert "cult" not in load_draft(draft_id, client.drafts)


def test_post_cult_rejects_unavailable(make_client):
    client = make_client()
    draft_id = _to_class_setup(client)
    assert client.post(f"/wizard/{draft_id}/cult", data={"cult_id": "barg"}).status_code == 400


def test_cult_pick_clears_incompatible_alignment(make_client):
    client = make_client()
    draft_id = _to_class_setup(client)
    draft = load_draft(draft_id, client.drafts)
    draft["alignment"] = "law"
    save_draft(draft_id, draft, client.drafts)
    client.post(f"/wizard/{draft_id}/cult", data={"cult_id": "avaraz"})
    assert "alignment" not in load_draft(draft_id, client.drafts)


def test_class_change_drops_cult():
    draft = {"cult": "avaraz", "class_id": "cleric"}
    wizard._clear_after_class(draft)
    assert "cult" not in draft


def test_rule_off_drops_cult(data):
    draft = {"cult": "avaraz", "ruleset": CULTS_ON.model_dump()}
    off = CULTS_ON.model_copy(update={"cults_demonic_grimoire": False})
    wizard._apply_rule_changes(draft, CULTS_ON, off, data)
    assert "cult" not in draft


def test_faith_never_blocks_next(make_client):
    client = make_client()
    draft_id = _to_class_setup(client)
    client.post(f"/wizard/{draft_id}/hp")
    assert wizard._class_setup_complete(load_draft(draft_id, client.drafts))


def test_finalised_spec_carries_cult_and_weapons(make_client):
    client = make_client()
    draft_id = _to_class_setup(client)
    client.post(f"/wizard/{draft_id}/cult", data={"cult_id": "avaraz"})
    client.post(f"/wizard/{draft_id}/hp")
    client.post(f"/wizard/{draft_id}/identity", data={"name": "Vel", "alignment": "chaos"})
    data = client.app.state.games.get("ose")
    draft = load_draft(draft_id, client.drafts)
    from aose.engine.acquire import wizard_context
    ctx = wizard_context(
        wizard._ruleset_of(draft), wizard._class_ids(draft), data, cult=wizard._draft_cult(draft, data))
    assert "spear" in ctx.allowed_weapons.listed and "mace" not in ctx.allowed_weapons.listed
    client.get(f"/wizard/{draft_id}/equipment")
    client.post(f"/wizard/{draft_id}/equipment")
    r = client.post(f"/wizard/{draft_id}/finalize")
    assert r.status_code == 303, r.text
    spec = load_character(r.headers["location"].split("/")[-1], client.characters)
    assert spec.cult == "avaraz"


def test_identity_rejects_alignment_outside_cult(make_client):
    client = make_client()
    draft_id = _to_class_setup(client)
    client.post(f"/wizard/{draft_id}/cult", data={"cult_id": "avaraz"})
    client.post(f"/wizard/{draft_id}/hp")
    page = client.get(f"/wizard/{draft_id}/identity", headers=SPA).json()["data"]
    assert [a["id"] for a in page["alignments"]] == ["chaos"]
    assert "Chaotic" in page["faith_note"]
    r = client.post(f"/wizard/{draft_id}/identity", data={"name": "Vel", "alignment": "law"})
    assert r.status_code == 400


def test_class_setup_page_renders_faith_picker(make_client):
    client = make_client()
    html = client.get(f"/wizard/{_to_class_setup(client)}/class_setup").text
    assert "Worshippers:" in html and "Lawful or Neutral" in html
    assert 'action="/wizard/' in html and '/cult"' in html
