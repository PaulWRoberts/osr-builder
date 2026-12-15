"""Hired specialist routes, the sheet payload, print, Strict Mode and the
referee's negotiated wage."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.engine import specialists as sp
from aose.models import CharacterSpec, ClassEntry, CoinStack, RuleSet
from aose.web.app import create_app
from tests.settings_helpers import use_ruleset
from tests.test_campaign_awards import character, data, error_status, party  # noqa: F401

from aose.paths import game_dir

DATA_DIR = game_dir("ose")


@pytest.fixture
def client(tmp_path):
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, RuleSet())
    (tmp_path / "examples").mkdir()
    app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=settings_path)
    c = TestClient(app, follow_redirects=False)
    c._dir = tmp_path / "characters"
    save_character("c", CharacterSpec(
        name="Lady Wyn", abilities={k: 12 for k in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        race_id="human", alignment="law", coins=[CoinStack(denom="gp", count=500)],
        classes=[ClassEntry(class_id="fighter", level=9, hp_rolls=[8] * 9)]), c._dir)
    return c


def sheet(client):
    return client.get("/character/c", headers={"X-AOSE-SPA": "1"}).json()["data"]["sheet"]


def hires(client):
    return load_character("c", client._dir).specialists


def test_hire_update_pay_and_dismiss(client):
    base = "/character/c/specialists"
    assert client.post(base + "/hire", data={"specialist_id": "armourer", "name": "Brann"}).status_code == 303
    boss = hires(client)[0].instance_id
    assert client.post(base + "/hire", data={"specialist_id": "assistant_armourer", "count": "2",
                                             "works_under": boss}).status_code == 303
    assert client.post(base + "/hire", data={"specialist_id": "blacksmith", "works_under": boss}).status_code == 303
    assert client.post(base + "/hire", data={"specialist_id": "gunsmith"}).status_code == 400   # rule off
    assert client.post(base + "/hire", data={"specialist_id": "animal_trainer"}).status_code == 400
    assert client.post(base + "/hire", data={"specialist_id": "sage", "count": "many"}).status_code == 400

    block = sheet(client)["specialists"]
    row = next(r for r in block["rows"] if r["instance_id"] == boss)
    assert row["output"]["products"][0] == "10 weapons" and row["helpers"]
    assert block["bill"]["total_gp"] == 155

    assert client.post(f"{base}/{boss}/update", data={"name": "Brann Ironhand", "wage_gp": "120",
                                                      "notes": "From Dolmvay"}).status_code == 303
    h = hires(client)[0]
    assert h.name == "Brann Ironhand" and h.wage_gp == 120 and h.notes == "From Dolmvay"
    assert client.post(base + "/pay-month").status_code == 303
    spec = load_character("c", client._dir)
    assert sum(c.count for c in spec.coins if c.denom == "gp") == 500 - 175
    assert "Brann Ironhand" in client.get("/character/c/print").text

    # Pay only a ticked subset; an empty subset is refused.
    assert client.post(base + "/pay-month", data={"subset": "1"}).status_code == 400
    assert client.post(base + "/pay-month", data={"subset": "1", "instance_id": boss}).status_code == 303
    assert hires(client)[0].months_paid == 2 and hires(client)[1].months_paid == 1

    caster = client.post(base + "/hire", data={"specialist_id": "spell_caster"})
    caster = hires(client)[-1].instance_id
    assert client.post(f"{base}/{caster}/pay-service", data={"gp": "100", "label": "Light"}).status_code == 303
    assert client.post(f"{base}/{caster}/pay-service", data={"gp": ""}).status_code == 400

    assert client.post(f"{base}/{boss}/dismiss").status_code == 303
    assert all(h.works_under is None for h in hires(client))
    helper = hires(client)[0].instance_id
    assert client.post(f"{base}/{helper}/dismiss", data={"count": "1"}).status_code == 303
    assert hires(client)[0].count == 1


def test_strict_mode_leaves_wages_to_the_referee(client, monkeypatch):
    base = "/character/c/specialists"
    monkeypatch.setattr("aose.web.routes.character_strict", lambda request, cid: True)
    assert client.post(base + "/hire", data={"specialist_id": "sage", "wage_gp": "100"}).status_code == 400
    assert client.post(base + "/hire", data={"specialist_id": "sage", "wage_gp": ""}).status_code == 303
    sage = hires(client)[0].instance_id
    assert client.post(f"{base}/{sage}/update", data={"wage_gp": "1"}).status_code == 400
    # Re-posting the wage already set is fine; so are name and notes.
    assert client.post(f"{base}/{sage}/update", data={"wage_gp": "", "name": "Old Mott"}).status_code == 303
    assert hires(client)[0].name == "Old Mott" and hires(client)[0].wage_gp is None


def test_project_engineers_stay_while_building(client, data):
    from aose.engine import strongholds
    spec = load_character("c", client._dir)
    keep = strongholds.new_plan(spec, "Keep").instance_id
    strongholds.add_line(spec, keep, {"kind": "other", "label": "Hall", "cost_gp": 300}, data)
    spec.coins[0].count = 5_000
    eng = sp.hire(spec, data, "engineer", project=keep, count=2).instance_id
    save_character("c", spec, client._dir)
    base = "/character/c/specialists"
    assert sheet(client)["specialists"]["bill"]["total_gp"] == 0        # the project pays them
    assert client.post(f"{base}/{eng}/dismiss", data={"count": "1"}).status_code == 303   # not building yet
    assert client.post("/character/c/stronghold/" + keep + "/begin").status_code == 303
    assert client.post(f"{base}/{eng}/dismiss").status_code == 400      # the build needs 1
    assert client.post(f"{base}/{eng}/update", data={"count": "2"}).status_code == 303   # more is fine
    assert client.post(f"{base}/{eng}/dismiss", data={"count": "1"}).status_code == 303
    assert client.post(f"{base}/{eng}/update", data={"count": "0"}).status_code == 400
    assert client.post(f"{base}/hire", data={"specialist_id": "sage", "project": keep}).status_code == 400


def test_strict_count_rise_on_a_negotiated_wage_and_spy_minimum(client, data, monkeypatch):
    spec = load_character("c", client._dir)
    sage = sp.hire(spec, data, "sage", wage_gp=10).instance_id
    spy = sp.hire(spec, data, "spy").instance_id
    save_character("c", spec, client._dir)
    monkeypatch.setattr("aose.web.routes.character_strict", lambda request, cid: True)
    base = "/character/c/specialists"
    assert client.post(f"{base}/{sage}/update", data={"count": "50"}).status_code == 400
    assert client.post(f"{base}/{spy}/pay-service", data={"gp": "1"}).status_code == 400
    assert client.post(f"{base}/{spy}/pay-service", data={"gp": "500"}).status_code == 303


def _hire_for_alice(database, data):
    with database.transaction() as conn:
        row = conn.execute("SELECT spec FROM characters WHERE id='char-alice'").fetchone()
        spec = CharacterSpec.model_validate_json(row["spec"])
        h = sp.hire(spec, data, "sage", name="Hulda")
        h.notes = "owes me a favour"
        conn.execute("UPDATE characters SET spec=? WHERE id='char-alice'", (spec.model_dump_json(),))
        return h.instance_id


def test_referee_sets_a_negotiated_wage_with_a_receipt(party, data):
    database, service = party
    iid = _hire_for_alice(database, data)
    _, revision = character(database)
    error_status(lambda: service.specialist("camp", "alice", "pc-alice", iid, revision, "op-0", wage_gp=10), 403)
    receipt = service.specialist("camp", "ref", "pc-alice", iid, revision, "op-1", wage_gp=1800, reason="Haggled")
    assert receipt["kind"] == "specialist"
    detail = receipt["recipients"][0]["details"]["specialists"][0]
    assert detail["before"]["wage_gp"] is None and detail["after"]["wage_gp"] == 1800
    assert "owes me a favour" not in str(receipt)
    spec, revision = character(database)
    assert spec.specialists[0].wage_gp == 1800
    error_status(lambda: service.specialist("camp", "ref", "pc-alice", "nope", revision, "op-2", wage_gp=1), 400)
    error_status(lambda: service.specialist("camp", "ref", "pc-alice", iid, revision, "op-3", wage_gp=-5), 400)
    error_status(lambda: service.specialist("camp", "ref", "pc-alice", iid, revision, "op-3b", wage_gp=1800), 400)
    service.specialist("camp", "ref", "pc-alice", iid, revision, "op-4")
    assert character(database)[0].specialists[0].wage_gp is None
    assert service.receipt(receipt["id"], "alice")["recipients"][0]["details"]["specialists"]
