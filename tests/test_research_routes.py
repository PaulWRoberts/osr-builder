"""The research routes (3r Task 4) and the sheet payload's ``research`` key."""
import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.paths import game_dir
from aose.web.app import create_app
from tests.test_research import L1_A, L2, caster, gp_at

SPA = {"X-AOSE-SPA": "1"}


@pytest.fixture
def client(tmp_path):
    app = create_app(
        data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
        drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
        settings_path=tmp_path / "settings.json",
    )
    (tmp_path / "examples").mkdir()
    c = TestClient(app, follow_redirects=False)
    c.characters = tmp_path / "characters"
    return c


def _save(client, spec, cid="caster1"):
    save_character(cid, spec, client.characters)
    return cid


def test_research_routes_round_trip(client, monkeypatch):
    cid = _save(client, caster(level=3, stashed_gp=3000))
    r = client.post(f"/character/{cid}/research/start",
                    data={"class_id": "magic_user", "spell_id": L2})
    assert r.status_code == 303 and r.headers["location"] == f"/character/{cid}"
    pid = load_character(cid, client.characters).research[0].id
    pay = lambda **form: client.post(f"/character/{cid}/research/{pid}/pay", data=form)  # noqa: E731
    assert pay(weeks_done="0").status_code == 303
    assert pay(weeks_done="0").status_code == 400                  # the same POST again
    assert pay(weeks="2", weeks_done="1").status_code == 303
    monkeypatch.setattr("aose.engine.research.roll", lambda dice, rng=None: 80)
    assert pay(weeks_done="3").status_code == 303
    spec = load_character(cid, client.characters)
    assert spec.classes[0].spellbook == [L2] and gp_at(spec, "stashed") == 1000
    assert spec.research[0].outcome == "succeeded" and spec.research[0].roll == 80
    assert client.post(f"/character/{cid}/research/nope/pay", data={}).status_code == 400
    assert client.post(f"/character/{cid}/research/{pid}/abandon").status_code == 400
    assert client.post(f"/character/{cid}/research/{pid}/dismiss").status_code == 303
    assert load_character(cid, client.characters).research == []


def test_rewrite_route(client):
    cid = _save(client, caster(level=3, stashed_gp=3000, spellbook=[L1_A, L2]))
    r = client.post(f"/character/{cid}/research/rewrite",
                    data={"class_id": "magic_user", "spell_ids": [L1_A, L2],
                          "book_name": "Recovered", "language": "Common"})
    assert r.status_code == 303
    p = load_character(cid, client.characters).research[0]
    assert (p.kind, p.weeks, p.gp) == ("rewrite", 3, 3000)
    assert client.post(f"/character/{cid}/research/{p.id}/pay",
                       data={"weeks": "3"}).status_code == 303
    spec = load_character(cid, client.characters)
    assert [e.spell_id for e in spec.spell_sources[0].entries] == [L1_A, L2]


def test_sheet_payload_has_research_only_for_researchers(client):
    fighter = _save(client, caster("fighter", 3), "fighter1")
    assert client.get(f"/character/{fighter}", headers=SPA).json()["data"]["research"] is None
    mu = _save(client, caster(level=3, stashed_gp=3000))
    panel = client.get(f"/character/{mu}", headers=SPA).json()["data"]["research"]
    assert panel["failure_text"] == "15%" and panel["in_campaign"] is False
    esp = next(o for o in panel["classes"][0]["spells"] if o["id"] == L2)
    assert (esp["weeks"], esp["gp"]) == (4, 2000)
