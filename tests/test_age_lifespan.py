"""Age and lifespan (PB p30): starting age on the Identity step, a secret
lifespan rolled at creation, an editable age on the sheet."""
import json

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, load_draft, save_character, save_draft
from aose.data.loader import GameData
from aose.engine.age import age_table, lifespan_shown, roll_lifespan, roll_starting_age
from aose.models import RuleSet
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.conftest import set_strict
from tests.settings_helpers import use_ruleset
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}

PB_P30 = {
    "drow": ((100, "5d6"), (450, "4d100")),
    "duergar": ((40, "5d6"), (250, "2d100")),
    "dwarf": ((40, "5d6"), (250, "2d100")),
    "elf": ((100, "5d6"), (350, "4d100")),
    "gnome": ((60, "3d12"), (200, "3d100")),
    "half_elf": ((15, "1d6"), (125, "3d20")),
    "halfling": ((20, "3d4"), (100, "1d100")),
    "half_orc": ((15, "1d4"), (70, "2d20")),
    "human": ((15, "1d4"), (90, "2d20")),
    "svirfneblin": ((60, "3d12"), (200, "3d100")),
}
ON = RuleSet(age_lifespan=True)


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    def make(ruleset=None, strict=False):
        set_strict(monkeypatch, strict)
        settings_path = tmp_path / "settings.json"
        use_ruleset(settings_path, ruleset or RuleSet())
        (tmp_path / "examples").mkdir(exist_ok=True)
        app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                         drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                         settings_path=settings_path)
        client = TestClient(app, follow_redirects=False)
        client.drafts = tmp_path / "drafts"
        client.characters = tmp_path / "characters"
        return client
    return make


def _to_identity(client, race="human", cls="fighter"):
    draft_id = client.get("/wizard/new").headers["location"].split("/")[2]
    draft = load_draft(draft_id, client.drafts)
    draft["abilities"] = {"STR": 13, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 13}
    save_draft(draft_id, draft, client.drafts)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": race})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": cls})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    client.post(f"/wizard/{draft_id}/hp/roll")
    client.post(f"/wizard/{draft_id}/hp")
    assert load_draft(draft_id, client.drafts)["race_id"] == race
    return draft_id


def _identity(client, draft_id, **extra):
    return client.post(f"/wizard/{draft_id}/identity",
                       data={"name": "Brannoc", "alignment": "law", **extra})


def _finish(client, draft_id):
    client.get(f"/wizard/{draft_id}/equipment")
    client.post(f"/wizard/{draft_id}/equipment")
    response = client.post(f"/wizard/{draft_id}/finalize")
    assert response.status_code == 303, response.text
    return response.headers["location"].split("/")[-1]


def _identity_page(client, draft_id):
    return client.get(f"/wizard/{draft_id}/identity", headers=SPA).json()["data"]


def _sheet(client, character_id):
    return client.get(f"/character/{character_id}", headers=SPA).json()["data"]["sheet"]


# ── data and engine ────────────────────────────────────────────────────────

def test_race_table_matches_pb_p30(data):
    listed = {rid: race.age_lifespan for rid, race in data.races.items() if race.age_lifespan}
    assert set(listed) == set(PB_P30)
    for rid, ((sb, sd), (lb, ld)) in PB_P30.items():
        row = listed[rid]
        assert (row.starting.base, row.starting.dice, row.lifespan.base, row.lifespan.dice) == (sb, sd, lb, ld)


def test_age_table_needs_rule_and_listed_race(data):
    assert age_table(data.races["human"], RuleSet()) is None
    assert age_table(data.races["wood_elf"], ON) is None
    assert str(age_table(data.races["human"], ON).starting) == "15 + 1d4"


def test_rolls_stay_in_range(data):
    table = data.races["gnome"].age_lifespan
    for _ in range(50):
        assert 63 <= roll_starting_age(table) <= 96
        assert 203 <= roll_lifespan(table) <= 500


def test_lifespan_roll_puts_no_dice_in_the_tray(data):
    from aose.engine.dice import tray
    with tray() as rolled:
        roll_lifespan(data.races["human"].age_lifespan)
    assert list(rolled) == [] and rolled.rolls == []


def test_lifespan_shown_only_to_referee_under_strict(data):
    from aose.models import CharacterSpec, ClassEntry
    spec = CharacterSpec(name="X", abilities={a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                         race_id="human", alignment="law", ruleset=ON, age=17, lifespan=104,
                         classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[5])])
    human = data.races["human"]
    assert lifespan_shown(spec, human, strict=False, reveal=False) == 104
    assert lifespan_shown(spec, human, strict=True, reveal=False) is None
    assert lifespan_shown(spec, human, strict=True, reveal=True) == 104
    off = spec.model_copy(update={"ruleset": RuleSet()})
    assert lifespan_shown(off, human, strict=False, reveal=True) is None
    sheet = build_sheet(spec, data, strict=True)
    assert (sheet.age, sheet.lifespan) == (17, None)
    assert build_sheet(spec, data, strict=True, reveal=True).lifespan == 104
    old = build_sheet(spec.model_copy(update={"age": 104}), data)
    assert old.lifespan_reached is True and old.death_state == "alive"


def test_campaign_projection_carries_age_fields():
    from aose.campaigns.projection import CHARACTER_FIELDS, RULE_FIELDS
    assert {"age", "lifespan"} <= set(CHARACTER_FIELDS)
    assert "age_lifespan" in RULE_FIELDS


# ── wizard, rule off ───────────────────────────────────────────────────────

def test_rule_off_age_is_optional_and_typed(make_client):
    client = make_client()
    draft_id = _to_identity(client)
    page = _identity_page(client, draft_id)
    assert page["age_roll"] is None and page["age"] is None
    assert client.post(f"/wizard/{draft_id}/identity/age-roll").status_code == 400
    assert _identity(client, draft_id, age="abc").status_code == 400
    assert _identity(client, draft_id, age="").status_code == 303
    assert "age" not in load_draft(draft_id, client.drafts)
    assert _identity(client, draft_id, age="23").status_code == 303
    spec = load_character(_finish(client, draft_id), client.characters)
    assert (spec.age, spec.lifespan) == (23, None)


def test_rule_on_unlisted_race_types_its_age(make_client):
    client = make_client(RuleSet(age_lifespan=True, content_sources=["carcass_crawler_2"]))
    draft_id = _to_identity(client, race="wood_elf")
    assert _identity_page(client, draft_id)["age_roll"] is None
    assert _identity(client, draft_id, age="140").status_code == 303
    spec = load_character(_finish(client, draft_id), client.characters)
    assert (spec.age, spec.lifespan) == (140, None)


# ── wizard, rule on ────────────────────────────────────────────────────────

def test_rule_on_player_rolls_age_and_lifespan_separately(make_client):
    client = make_client(ON)
    draft_id = _to_identity(client)
    page = _identity_page(client, draft_id)
    assert page["age_roll"] == {"formula": "15 + 1d4", "lifespan_formula": "90 + 2d20", "lifespan": None,
                                "rolled": False, "locked": False, "strict": False}
    assert _identity(client, draft_id, age="30").status_code == 400      # must roll first
    assert client.post(f"/wizard/{draft_id}/identity/age-roll",
                       data={"name": "Brannoc"}).status_code == 303
    draft = load_draft(draft_id, client.drafts)
    assert 16 <= draft["age"] <= 19 and draft["name"] == "Brannoc"
    assert "lifespan" not in draft                                       # its own roll
    assert _identity(client, draft_id).status_code == 400                # lifespan not rolled yet
    assert client.post(f"/wizard/{draft_id}/identity/lifespan-roll",
                       data={"name": "Brannoc", "age": "18"}).status_code == 303
    draft = load_draft(draft_id, client.drafts)
    assert 92 <= draft["lifespan"] <= 130 and draft["age"] == 18
    roll = _identity_page(client, draft_id)["age_roll"]
    assert roll["rolled"] is True and roll["lifespan"] == draft["lifespan"]
    client.post(f"/wizard/{draft_id}/identity/age-roll")                 # re-rolling age keeps lifespan
    draft = load_draft(draft_id, client.drafts)
    assert 16 <= draft["age"] <= 19 and 92 <= draft["lifespan"] <= 130
    assert draft["lifespan"] == roll["lifespan"]
    assert _identity(client, draft_id).status_code == 303
    character_id = _finish(client, draft_id)
    spec = load_character(character_id, client.characters)
    assert (spec.age, spec.lifespan) == (draft["age"], draft["lifespan"])    # the player's roll
    assert _sheet(client, character_id)["lifespan"] == spec.lifespan


def test_non_strict_may_type_over_the_roll(make_client):
    client = make_client(ON)
    draft_id = _to_identity(client)
    client.post(f"/wizard/{draft_id}/identity/age-roll")
    client.post(f"/wizard/{draft_id}/identity/age-roll")          # re-roll allowed
    client.post(f"/wizard/{draft_id}/identity/lifespan-roll")
    client.post(f"/wizard/{draft_id}/identity/lifespan-roll")     # re-roll allowed
    assert _identity(client, draft_id, age="21").status_code == 303
    assert load_draft(draft_id, client.drafts)["age"] == 21


def test_strict_rolls_once_and_hides_lifespan(make_client):
    client = make_client(ON, strict=True)
    draft_id = _to_identity(client)
    roll = _identity_page(client, draft_id)["age_roll"]
    assert roll["strict"] is True and roll["lifespan_formula"] is None   # no lifespan roll offered
    assert client.post(f"/wizard/{draft_id}/identity/lifespan-roll").status_code == 400
    assert client.post(f"/wizard/{draft_id}/identity/age-roll").status_code == 303
    rolled = load_draft(draft_id, client.drafts)["age"]
    assert "lifespan" not in load_draft(draft_id, client.drafts)    # the draft reaches the browser
    assert _identity_page(client, draft_id)["age_roll"]["lifespan"] is None
    assert client.post(f"/wizard/{draft_id}/identity/age-roll").status_code == 400
    assert _identity_page(client, draft_id)["age_roll"]["locked"] is True
    assert _identity(client, draft_id, age="40").status_code == 303
    assert load_draft(draft_id, client.drafts)["age"] == rolled           # typed age ignored
    character_id = _finish(client, draft_id)
    assert load_character(character_id, client.characters).lifespan is not None
    sheet = _sheet(client, character_id)
    assert sheet["age"] == rolled and sheet["lifespan"] is None
    exported = json.loads(client.get(f"/character/{character_id}/export").text)
    assert exported["lifespan"] is None and exported["age"] == rolled


def test_each_roll_lands_in_the_tray(make_client):
    client = make_client(ON)
    draft_id = _to_identity(client)
    body = client.post(f"/wizard/{draft_id}/identity/age-roll", headers=SPA).json()
    assert body["rolled"].startswith("Starting age: 1d4 → ") and "Lifespan" not in body["rolled"]
    assert len(body["dice"]) == 1
    body = client.post(f"/wizard/{draft_id}/identity/lifespan-roll", headers=SPA).json()
    assert body["rolled"].startswith("Lifespan: 2d20 → ")
    assert len(body["dice"]) == 2


def test_strict_lifespan_roll_stays_out_of_the_tray(make_client):
    client = make_client(ON, strict=True)
    draft_id = _to_identity(client)
    body = client.post(f"/wizard/{draft_id}/identity/age-roll", headers=SPA).json()
    assert "Lifespan" not in body["rolled"] and len(body["dice"]) == 1


def test_race_change_clears_a_rolled_age(make_client):
    client = make_client(ON)
    draft_id = _to_identity(client)
    client.post(f"/wizard/{draft_id}/identity/age-roll")
    client.post(f"/wizard/{draft_id}/identity/lifespan-roll")
    assert {"age", "lifespan"} <= set(load_draft(draft_id, client.drafts))
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    draft = load_draft(draft_id, client.drafts)
    assert not {"age", "age_race", "lifespan", "lifespan_race"} & set(draft)


def test_rule_toggle_on_drops_a_typed_age():
    from aose.web.wizard import _apply_rule_changes
    draft = {"abilities": {}, "age": 30}
    _apply_rule_changes(draft, RuleSet(), ON)
    assert "age" not in draft
    draft = {"abilities": {}, "age": 17, "age_race": "human"}
    _apply_rule_changes(draft, ON, RuleSet())
    assert draft["age"] == 17 and "age_race" not in draft


# ── sheet ──────────────────────────────────────────────────────────────────

def test_sheet_age_is_editable_but_lifespan_is_not(make_client):
    client = make_client(ON)
    draft_id = _to_identity(client)
    client.post(f"/wizard/{draft_id}/identity/age-roll")
    client.post(f"/wizard/{draft_id}/identity/lifespan-roll")
    _identity(client, draft_id)
    character_id = _finish(client, draft_id)
    lifespan = load_character(character_id, client.characters).lifespan
    assert client.post(f"/character/{character_id}/age", data={"age": "200"}).status_code == 303
    spec = load_character(character_id, client.characters)
    assert (spec.age, spec.lifespan, spec.death_state) == (200, lifespan, "alive")
    sheet = _sheet(client, character_id)
    assert sheet["lifespan_reached"] is True
    for bad in ("0", "x", "10000"):
        assert client.post(f"/character/{character_id}/age", data={"age": bad}).status_code == 400
    assert client.post(f"/character/{character_id}/age",
                       data={"age": "30", "lifespan": "999"}).status_code == 303
    assert load_character(character_id, client.characters).lifespan == lifespan
    assert client.post(f"/character/{character_id}/age", data={"age": ""}).status_code == 303
    assert load_character(character_id, client.characters).age is None


def test_sheet_age_round_trips_on_page(make_client):
    client = make_client()
    draft_id = _to_identity(client)
    _identity(client, draft_id, age="31")
    character_id = _finish(client, draft_id)
    html = client.get(f"/character/{character_id}").text
    assert "Age:" in html and "31" in html and "lifespan" not in html.lower().split("age:")[1][:200]
    assert "Age 31" in client.get(f"/character/{character_id}/print").text


# ── campaign: the referee alone sees it under Strict Mode ──────────────────

def test_campaign_referee_sees_lifespan_under_strict(referee_and_player):
    from aose.characters.database import HostedCharacters
    from tests.test_campaign_strict import _payload, _unchanged_rules_form
    app, clients, _, cid, thorin = referee_and_player
    alice, bob = clients["alice"], clients["bob"]

    def gm_rules(strict):
        form = _unchanged_rules_form(alice, cid)
        form["age_lifespan"] = "on"
        if strict:
            form["strict_mode"] = "on"
        assert alice.post(f"/campaigns/{cid}/rules", data=form).status_code == 303

    gm_rules(strict=False)
    owner = HostedCharacters(app.state.database, "uid-bob")
    spec = load_character(thorin, owner)
    assert spec.ruleset.age_lifespan and spec.race_id in PB_P30
    spec.age, spec.lifespan = 60, 321
    save_character(thorin, spec, owner)
    assert _payload(bob, f"/character/{thorin}")["data"]["sheet"]["lifespan"] == 321
    gm_rules(strict=True)
    assert _payload(bob, f"/character/{thorin}")["data"]["sheet"]["lifespan"] is None
    with app.state.database.connect() as conn:
        assignment = conn.execute("SELECT id FROM assignments WHERE character_id=?",
                                  (thorin,)).fetchone()["id"]
    url = f"/campaigns/{cid}/characters/{assignment}"
    assert "Lifespan 321" in alice.get(url).text
    assert "Lifespan" not in bob.get(url).text
    assert json.loads(bob.get(f"/character/{thorin}/export").text)["lifespan"] is None


from tests.test_campaign_strict import referee_and_player  # noqa: E402,F401
from tests.test_campaign_routes import hosted  # noqa: E402,F401
