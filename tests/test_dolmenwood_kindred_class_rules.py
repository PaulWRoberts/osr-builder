"""Kindred-classes in Dolmenwood's creation rules (3b Task 6, decision A68):
Dolmenwood pins OSE's ``demihumans: both``, so each player picks kindred and
class, or a kindred-class, in the method step, worded in the game's terms."""
import pytest
from fastapi.testclient import TestClient

from aose.characters.drafts import load_draft, save_draft
from aose.data.games import Games
from aose.engine.presets import builtin_presets
from aose.paths import DATA_ROOT
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture
def client(tmp_path, games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    client = TestClient(app, follow_redirects=False)
    client.tmp = tmp_path
    return client


def at_method(client, game, rules=None) -> str:
    """A new draft in ``game`` with its abilities confirmed (and ``rules`` set)."""
    draft_id = client.get(f"/wizard/new?game={game}").headers["location"].strip("/").split("/")[1]
    drafts = client.tmp / "drafts"
    draft = load_draft(draft_id, drafts)
    draft["abilities"] = dict(ABILITIES)
    draft["ruleset"].update(rules or {})
    save_draft(draft_id, draft, drafts)
    r = client.post(f"/wizard/{draft_id}/abilities", data={})
    assert r.status_code == 303 and r.headers["location"].endswith("/method"), r.headers
    return draft_id


def method_options(client, game, rules=None) -> list[dict]:
    draft_id = at_method(client, game, rules)
    return client.get(f"/wizard/{draft_id}/method", headers=SPA).json()["data"]["methods"]


def test_dolmenwood_pins_both_methods(games):
    dw = games.get("dolmenwood")
    assert dw.game.pinned_rules["demihumans"] == "both"
    assert builtin_presets(dw)[0].ruleset.demihumans == "both"


def test_method_step_uses_game_terms(client):
    dw = method_options(client, "dolmenwood")
    assert [m["name"] for m in dw] == ["Kindred and class", "Kindred-Class"]
    assert dw[1]["summary"].startswith("Some players prefer the option of a simple archetype")   # DPB p180
    ose = method_options(client, "ose", rules={"demihumans": "both"})
    assert [m["name"] for m in ose] == ["Race and class", "Demihuman class"]
    assert ose[1]["summary"] == "An archetypal demihuman class such as dwarf or elf."
    html = client.get(f"/wizard/{at_method(client, 'dolmenwood')}/method").text
    assert "How to Play Non-human Kindreds" in html
    assert "a kindred-class, which is both your kindred and your class" in html


def test_a_bad_method_names_the_kindred_class(client):
    draft_id = at_method(client, "dolmenwood")
    r = client.post(f"/wizard/{draft_id}/method", data={"race_method": "nonsense"})
    assert r.status_code == 400
    assert r.json()["detail"] == "Choose kindred and class, or a kindred-class."


def test_each_path_reaches_its_step(client):
    """Kindred and class goes on to the kindred step; a kindred-class folds the
    kindred into the class step (until the kindred-classes arrive, the classes
    on offer are those that need no kindred, played by a human)."""
    separate = at_method(client, "dolmenwood")
    r = client.post(f"/wizard/{separate}/method", data={"race_method": "race_and_class"})
    assert r.headers["location"].endswith("/race")
    folded = at_method(client, "dolmenwood")
    r = client.post(f"/wizard/{folded}/method", data={"race_method": "demihuman_class"})
    assert r.headers["location"].endswith("/class")
    assert client.get(f"/wizard/{folded}/class", headers=SPA).json()["data"]["race_as_class_mode"]
    assert client.post(f"/wizard/{folded}/class", data={"class_id": "fighter"}).status_code == 303
    draft = load_draft(folded, client.tmp / "drafts")
    assert (draft["race_method"], draft["race_id"]) == ("demihuman_class", "human")


def test_a_kindred_class_under_kindred_and_class_is_refused_in_the_games_terms(client):
    """3b fix wave M6: Dolmenwood has no "Separate Kindred & Class" toggle; the
    refusal names the method step's own choice, "Kindred-class" (A68)."""
    draft_id = at_method(client, "dolmenwood")
    client.post(f"/wizard/{draft_id}/method", data={"race_method": "race_and_class"})
    assert client.post(f"/wizard/{draft_id}/race", data={"race_id": "grimalkin"}).status_code == 303
    r = client.post(f"/wizard/{draft_id}/class", data={"class_id": "grimalkin"})
    assert r.status_code == 400
    assert r.json()["detail"] == "Grimalkin is a kindred-class: choose kindred-class in the method step to play one."
