"""On-sheet dice over HTTP (aose/web/roll_routes.py): the sheet's figures
roll on the server and come back as tray dice; in a campaign a roll can go
to everyone or to the referee alone (aose/campaigns/rolls.py)."""
import json
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.web.app import create_app
from aose.paths import game_dir
from tests.test_campaign_routes import hosted  # noqa: F401
from tests.test_party_stash_routes import party, sheet

ROOT = Path(__file__).resolve().parents[1]
SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}
READOUT = re.compile(r"^(?P<label>[^:]+): (?P<notation>\S+) → (?P<total>-?\d+)")


@pytest.fixture
def local(tmp_path):
    (tmp_path / "characters").mkdir()
    shutil.copy(ROOT / "examples" / "thorin.json", tmp_path / "characters" / "thorin.json")
    (tmp_path / "examples").mkdir()
    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=tmp_path / "settings.json")
    return TestClient(app, follow_redirects=False)


def _roll(client, character_id, stamp=None, **form):
    return client.post(f"/character/{character_id}/roll", data={**(stamp or {}), **form}, headers=SPA)


def test_ability_check_rolls_against_the_sheets_score(local):
    score = next(a["score"] for a in local.get("/character/thorin", headers=SPA).json()
                 ["data"]["sheet"]["abilities"] if a["ability"] == "STR")
    body = _roll(local, "thorin", kind="ability", key="STR").json()
    assert body["redirect"] == "/character/thorin"
    die = body["dice"][0]["value"]
    assert body["dice"] == [{"sides": 20, "value": die}]
    passed = die == 1 or (die != 20 and die <= score)
    verdict = "success" if passed else "failure"
    assert body["rolled"].startswith(f"STR check: 1d20 → {die} — {verdict}")


def test_save_attack_and_damage_use_the_sheets_figures(local):
    sheet_ = local.get("/character/thorin", headers=SPA).json()["data"]["sheet"]
    save = sheet_["saves"][0]
    body = _roll(local, "thorin", kind="save", key=save["name"], modifier="2").json()
    die = body["dice"][0]["value"]
    assert READOUT.match(body["rolled"])["total"] == str(die + 2)
    assert f"(needs {save['modified']})" in body["rolled"]

    atk = sheet_["attacks"][0]
    body = _roll(local, "thorin", kind="attack", key="0").json()
    die = body["dice"][0]["value"]
    flat = sheet_["thac0"] - atk["to_hit_thac0"]
    assert body["rolled"].startswith(f"{atk['name']} attack: 1d20{flat:+d} → {die + flat}")
    if die not in (1, 20):
        assert body["rolled"].endswith(f"hits AC {sheet_['thac0'] - die - flat}")

    body = _roll(local, "thorin", kind="damage", key="0").json()
    assert body["rolled"].startswith(f"{atk['name']} damage: {atk['damage']} → ")
    assert int(READOUT.match(body["rolled"])["total"]) >= 1


def test_a_weapon_roll_follows_its_weapon_not_a_stale_row(local):
    atk = local.get("/character/thorin", headers=SPA).json()["data"]["sheet"]["attacks"][0]
    # the page that was pressed showed the weapon at row 3; the sheet has one row now
    body = _roll(local, "thorin", kind="attack", key="3", weapon=atk["weapon_id"]).json()
    assert body["rolled"].startswith(f"{atk['name']} attack: ")
    refused = _roll(local, "thorin", kind="attack", key="0", weapon="no_such_weapon")
    assert refused.status_code == 400 and "no longer in hand" in refused.json()["detail"]


def test_dice_box_rolls_any_mix(local):
    body = _roll(local, "thorin", kind="dice", expr="2d6+1d8+2").json()
    faces = [d["value"] for d in body["dice"]]
    assert [d["sides"] for d in body["dice"]] == [6, 6, 8]
    assert READOUT.match(body["rolled"])["total"] == str(sum(faces) + 2)


@pytest.mark.parametrize("form", [{"kind": "sneeze"}, {"kind": "ability", "key": "LUCK"},
                                  {"kind": "attack", "key": "7"}, {"kind": "dice", "expr": "1d7"},
                                  {"kind": "save", "key": "death", "modifier": "99"},
                                  {"kind": "save", "key": "death", "visibility": "everyone"}])
def test_bad_rolls_are_refused(local, form):
    assert _roll(local, "thorin", **form).status_code == 400


def test_outside_a_campaign_every_roll_is_the_rollers_own(local):
    body = _roll(local, "thorin", kind="ability", key="DEX", visibility="referee").json()
    assert body["dice"] and "rolled" in body and "notice" not in body
    assert local.get("/character/thorin", headers=SPA).json()["data"]["roll_campaign"] is None


# ── in a campaign ───────────────────────────────────────────────────────────

def _log(client, cid):
    response = client.get(f"/campaigns/{cid}/rolls", headers=SPA)
    assert response.status_code == 200, response.text
    return response.json()["data"]["rolls"]


def test_public_rolls_reach_the_log_for_everyone(hosted):
    app, clients = hosted
    cid, ids = party(app)
    data, stamp = sheet(clients["bob"], ids["bob"])
    assert data["roll_campaign"]["id"] == cid
    body = _roll(clients["bob"], ids["bob"], stamp, kind="save", key="death", visibility="public").json()
    die = body["dice"][0]["value"]
    for viewer in ("alice", "bob", "eve"):
        [entry] = _log(clients[viewer], cid)
        assert (entry["character"], entry["roller"], entry["visibility"]) == ("Thorin", "Bob", "public")
        assert entry["dice"] == [die] and entry["label"].startswith("Save vs Death")


def test_referee_only_rolls_are_hidden_even_from_the_roller(hosted):
    app, clients = hosted
    cid, ids = party(app)
    _, stamp = sheet(clients["bob"], ids["bob"])
    body = _roll(clients["bob"], ids["bob"], stamp, kind="ability", key="WIS", visibility="referee").json()
    assert "dice" not in body and "rolled" not in body
    assert body["notice"] == "WIS check: rolled for the referee's eyes only."
    [entry] = _log(clients["alice"], cid)
    assert entry["visibility"] == "referee" and entry["label"] == "WIS check" and entry["outcome"]
    assert _log(clients["bob"], cid) == [] and _log(clients["eve"], cid) == []


def test_rolls_for_the_roller_alone_are_not_kept(hosted):
    app, clients = hosted
    cid, ids = party(app)
    _, stamp = sheet(clients["bob"], ids["bob"])
    body = _roll(clients["bob"], ids["bob"], stamp, kind="dice", expr="1d20", visibility="self").json()
    assert body["dice"]
    assert _log(clients["alice"], cid) == []


def test_live_events_go_to_whoever_may_see_the_roll(hosted, monkeypatch):
    from aose.web import live
    app, clients = hosted
    cid, ids = party(app)
    sent = []
    monkeypatch.setattr(live, "publish_after_commit",
                        lambda database, hub, deliveries: sent.extend(deliveries))
    _, stamp = sheet(clients["bob"], ids["bob"])
    _roll(clients["bob"], ids["bob"], stamp, kind="ability", key="STR", visibility="public")
    assert {uid for uid, _ in sent} == {"uid-alice", "uid-bob", "uid-eve"}
    assert all(e["kind"] == "roll" and e["campaign"] == cid and e["text"].startswith("Thorin rolled STR check")
               for _, e in sent)
    assert [e["mine"] for uid, e in sent if uid == "uid-bob"] == [True]
    sent.clear()
    _, stamp = sheet(clients["bob"], ids["bob"])
    _roll(clients["bob"], ids["bob"], stamp, kind="ability", key="STR", visibility="referee")
    assert [uid for uid, _ in sent] == ["uid-alice"]
    assert sent[0][1]["text"].endswith("(for your eyes only)")


def test_strangers_cannot_read_a_campaigns_rolls(hosted):
    app, clients = hosted
    from aose.campaigns.service import CampaignService
    from tests.conftest import create_campaign_as
    other = create_campaign_as(CampaignService(app.state.database), "uid-alice", "Elsewhere", "Referee")["id"]
    response = clients["bob"].get(f"/campaigns/{other}/rolls", headers=SPA)
    assert response.status_code == 404


def test_a_class_table_skill_rolls_d_percent_against_the_sheet(tmp_path):
    raw = json.loads((ROOT / "examples" / "thorin.json").read_text())
    raw["classes"] = [{"class_id": "thief", "level": 2, "xp": 0, "hp_rolls": [3, 3]}]
    (tmp_path / "characters").mkdir()
    (tmp_path / "characters" / "thorin.json").write_text(json.dumps(raw))
    client = TestClient(create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                                   drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                                   settings_path=tmp_path / "settings.json"), follow_redirects=False)
    (table,) = client.get("/character/thorin", headers=SPA).json()["data"]["sheet"]["skill_tables"]
    cs = next(c for c in table["cells"] if c["short"] == "CS")
    assert cs["chance"] == 88  # PB p66, 2nd level
    body = _roll(client, "thorin", kind="table", key="thief:climb_sheer_surfaces").json()
    (die,) = body["dice"]
    assert die["sides"] == 100
    verdict = "success" if die["value"] <= 88 else "failure"
    assert body["rolled"].startswith(f"Climb sheer surfaces: 1d100 → {die['value']} — {verdict}")
    assert _roll(client, "thorin", kind="table", key="thief:nope").status_code in (400, 422)


def test_each_visibility_keeps_its_own_newest_rolls(hosted, monkeypatch):
    from aose.campaigns import rolls
    app, clients = hosted
    cid, _ = party(app)
    monkeypatch.setattr(rolls, "KEEP", 2)
    log = rolls.RollLogService(app.state.database)
    for n, visibility in enumerate(["public", "public", "referee", "referee", "referee", "referee"]):
        log.record_referee(cid, "uid-alice", f"Goblin {n}", visibility,
                           {"label": f"Goblin {n}: claw attack", "notation": "1d20", "dice": [n + 1],
                            "total": n + 1, "outcome": ""})
    # four referee-only rolls leave the table's two public ones in place
    kept = [(r["character"], r["visibility"]) for r in _log(clients["alice"], cid)]
    assert kept == [("Goblin 5", "referee"), ("Goblin 4", "referee"),
                    ("Goblin 1", "public"), ("Goblin 0", "public")]
