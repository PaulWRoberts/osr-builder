"""Stronghold planner routes, the sheet payload, the print sheet and the
referee's campaign actions."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.engine import strongholds as sh
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.web.app import create_app
from tests.settings_helpers import use_ruleset
from tests.test_campaign_awards import character, data, error_status, party  # noqa: F401

from aose.paths import game_dir

DATA_DIR = game_dir("ose")
ABILITIES = {"STR": 12, "INT": 12, "WIS": 14, "DEX": 12, "CON": 12, "CHA": 10}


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
        name="Brother Anselm", abilities=dict(ABILITIES), race_id="human", alignment="law",
        classes=[ClassEntry(class_id="cleric", level=9, hp_rolls=[6] * 9)]), c._dir)
    return c


def sheet(client):
    return client.get("/character/c", headers={"X-AOSE-SPA": "1"}).json()["data"]["sheet"]


def new_plan(client, **form):
    assert client.post("/character/c/stronghold/new", data={"name": "Abbey", **form}).status_code == 303
    return load_character("c", client._dir).strongholds[-1].instance_id


def test_plan_lines_settings_and_the_sheet(client):
    sid = new_plan(client)
    base = f"/character/c/stronghold/{sid}"
    for form in ({"kind": "structure", "structure_id": "barbican", "count": "1"},
                 {"kind": "structure", "structure_id": "bastion", "count": "2"},
                 {"kind": "run", "structure_id": "wall_castle", "length_ft": "200", "height_ft": "20"},
                 {"kind": "delving", "sections": "200"}):
        assert client.post(base + "/line/add", data=form).status_code == 303
    # Refused sizes and kinds are a 400 and change nothing.
    assert client.post(base + "/line/add", data={"kind": "tower", "diameter_ft": "20", "height_ft": "50"}).status_code == 400
    assert client.post(base + "/line/add", data={"kind": "delving", "sections": "lots"}).status_code == 400
    assert client.post(base + "/line/add", data={"kind": "dragon"}).status_code == 400
    assert client.post(base + "/settings", data={"fields": ["in_favour"], "in_favour": "true"}).status_code == 303
    card = sheet(client)["strongholds"]["cards"][0]
    assert card["estimate"]["value_gp"] == 206_250 and card["estimate"]["price_gp"] == 103_125
    assert len(card["lines"]) == 4

    keep = card["lines"][1]["line_id"]
    assert client.post(f"{base}/line/{keep}/update", data={"count": "1"}).status_code == 303
    assert client.post(f"{base}/line/{keep}/update", data={"count": "0"}).status_code == 400
    assert sheet(client)["strongholds"]["cards"][0]["estimate"]["structures_gp"] == 156_000
    assert client.post(f"{base}/line/{keep}/remove").status_code == 303
    # An unticked box in the named fields clears; settings not named are kept.
    assert client.post(base + "/settings", data={"fields": ["in_favour", "name"], "name": "Priory"}).status_code == 303
    st = load_character("c", client._dir).strongholds[0]
    assert st.name == "Priory" and not st.in_favour and st.site == "wilderness" and len(st.lines) == 3

    assert client.post(base + "/record").status_code == 303
    assert client.post(base + "/line/add", data={"kind": "delving", "sections": "1"}).status_code == 400
    assert client.post(base + "/settings", data={"fields": ["site"], "site": "town"}).status_code == 400
    assert load_character("c", client._dir).strongholds[0].status == "complete"
    html = client.get("/character/c/print").text
    assert "Priory" in html
    assert client.post(base + "/remove").status_code == 303
    assert load_character("c", client._dir).strongholds == []


def test_strict_mode_leaves_record_waive_and_removal_to_the_referee(client, monkeypatch):
    sid = new_plan(client)
    base = f"/character/c/stronghold/{sid}"
    monkeypatch.setattr("aose.web.routes.character_strict", lambda request, cid: True)
    # Planning stays open to the owner.
    assert client.post(base + "/line/add", data={"kind": "structure", "structure_id": "keep"}).status_code == 303
    assert client.post(base + "/settings", data={"fields": ["engineers_waived"], "engineers_waived": "true"}).status_code == 400
    assert client.post(base + "/record").status_code == 400
    spec = load_character("c", client._dir)
    sh.record_built(spec, sid)
    save_character("c", spec, client._dir)
    assert client.post(base + "/remove").status_code == 400
    assert client.post(base + "/settings", data={"fields": ["notes"], "notes": "Ours now"}).status_code == 303
    assert load_character("c", client._dir).strongholds[0].notes == "Ours now"


def _plan_for_alice(database, data):
    with database.transaction() as conn:
        row = conn.execute("SELECT spec FROM characters WHERE id='char-alice'").fetchone()
        spec = CharacterSpec.model_validate_json(row["spec"])
        st = sh.new_plan(spec, "Hill fort")
        sh.add_line(spec, st.instance_id, {"kind": "structure", "structure_id": "keep"}, data)
        spec.strongholds[0].notes = "secret tunnel"
        conn.execute("UPDATE characters SET spec=? WHERE id='char-alice'", (spec.model_dump_json(),))
        return st.instance_id


def test_referee_stronghold_actions_with_receipts(party, data):
    database, service = party
    sid = _plan_for_alice(database, data)
    _, revision = character(database)
    error_status(lambda: service.stronghold("camp", "alice", "pc-alice", sid, "record", revision, "op-0"), 403)
    receipt = service.stronghold("camp", "ref", "pc-alice", sid, "waive", revision, "op-1", waived=True)
    assert receipt["kind"] == "stronghold"
    detail = receipt["recipients"][0]["details"]["strongholds"][0]
    assert detail["before"]["engineers_waived"] is False and detail["after"]["engineers_waived"] is True
    assert "secret tunnel" not in str(receipt)
    spec, revision = character(database)
    assert spec.strongholds[0].engineers_waived
    error_status(lambda: service.stronghold("camp", "ref", "pc-alice", sid, "waive", revision, "op-2"), 400)
    error_status(lambda: service.stronghold("camp", "ref", "pc-alice", sid, "waive", revision, "op-2b", waived=True), 400)
    error_status(lambda: service.stronghold("camp", "ref", "pc-alice", "nope", "record", revision, "op-3"), 400)
    error_status(lambda: service.stronghold("camp", "ref", "pc-alice", sid, "fly", revision, "op-4"), 400)
    service.stronghold("camp", "ref", "pc-alice", sid, "record", revision, "op-5", reason="Granted by the duke")
    spec, revision = character(database)
    assert spec.strongholds[0].status == "complete"
    # A retry with the same operation id returns the same receipt.
    again = service.stronghold("camp", "ref", "pc-alice", sid, "record", revision, "op-5")
    assert again["id"] == service.stronghold("camp", "ref", "pc-alice", sid, "record", revision, "op-5")["id"]
    error_status(lambda: service.stronghold("camp", "ref", "pc-alice", sid, "record", revision, "op-6"), 400)
    service.stronghold("camp", "ref", "pc-alice", sid, "remove", revision, "op-7")
    assert character(database)[0].strongholds == []
    mine = service.receipt(receipt["id"], "alice")
    assert mine["recipients"][0]["details"]["strongholds"]


def _fund(client, gp):
    from aose.models import CoinStack
    spec = load_character("c", client._dir)
    spec.coins = [CoinStack(denom="gp", count=gp)]
    save_character("c", spec, client._dir)


def test_owner_builds_month_by_month(client):
    _fund(client, 2_000)
    sid = new_plan(client)
    base = f"/character/c/stronghold/{sid}"
    client.post(base + "/line/add", data={"kind": "structure", "structure_id": "civilian_stone"})
    client.post(base + "/settings", data={"fields": ["interior"], "interior": "none"})
    card = sheet(client)["strongholds"]["cards"][0]
    assert card["begin"]["price_gp"] == 3_000 and not card["begin"]["affordable"]
    assert client.post(base + "/begin", data={"hire_engineers": "true"}).status_code == 400
    _fund(client, 5_000)
    assert client.post(base + "/begin", data={"hire_engineers": "true", "delivery_months": "1"}).status_code == 303
    card = sheet(client)["strongholds"]["cards"][0]
    assert card["status"] == "building" and card["progress"]["engineers_hired"] == 1
    assert client.post(base + "/advance", data={"at": "0:0:1:1"}).status_code == 303      # delivery
    assert client.post(base + "/advance", data={"at": "0:0:1:1"}).status_code == 400      # a double click
    assert client.post(base + "/remove").status_code == 400                               # abandon first
    assert client.post(base + "/advance", data={"at": "1:0:1:1"}).status_code == 303      # 6 days: done
    spec = load_character("c", client._dir)
    assert spec.strongholds[0].status == "complete" and spec.specialists == []
    assert sum(c.count for c in spec.coins if c.denom == "gp") == 5_000 - 3_000 - 750
    assert sheet(client)["strongholds"]["cards"][0]["construction"]["wages_paid_gp"] == 750


def test_strict_mode_construction_waits_for_the_referee(client, monkeypatch):
    _fund(client, 5_000)
    sid = new_plan(client)
    base = f"/character/c/stronghold/{sid}"
    client.post(base + "/line/add", data={"kind": "structure", "structure_id": "civilian_stone"})
    monkeypatch.setattr("aose.web.routes.character_strict", lambda request, cid: True)
    assert client.post(base + "/begin", data={"hire_engineers": "true"}).status_code == 400
    assert client.post(base + "/buy").status_code == 400
    spec = load_character("c", client._dir)
    from aose.engine import strongholds as engine
    data = client.app.state.games.get("ose")
    engine.approve(spec, sid, data, by="Ref", engineers_waived=True, delivery_months=2)
    save_character("c", spec, client._dir)

    def refused(route, **form):
        r = client.post(f"{base}/{route}", data=form)
        assert r.status_code == 400 and "Strict Mode" in r.text, (route, r.text)

    refused("withdraw")                                        # approved: only the referee withdraws
    assert client.post(base + "/line/add", data={"kind": "delving", "sections": "1"}).status_code == 400
    assert client.post(base + "/buy").status_code == 400        # approved to build, not to buy
    assert client.post(base + "/begin").status_code == 303
    refused("delivery", delivery_months="1")                   # building: the referee's calls
    refused("waiver", waived="false")
    refused("abandon")
    assert client.post(base + "/advance").status_code == 303   # the owner may advance
    assert client.post(base + "/advance").status_code == 303
    assert client.post(base + "/advance").status_code == 303
    spec = load_character("c", client._dir)
    st = spec.strongholds[0]
    assert st.status == "complete" and st.construction.wages_paid_gp == 0 and spec.specialists == []
