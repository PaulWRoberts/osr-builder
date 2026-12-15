"""Grant rolls: a roll at each Level gained whose result adds a pick to one of
the class's choice groups (the enchanter's Rune Granted roll, DPB), with a
referee modifier of -2 to +2. Proved on the fixture pack's ``fx_charmer``
grant roll ``fx_favour`` (2d6 from Level 2, +1 from Level 3: <=2 nothing,
<=7 a ``fx_charms`` pick, else a ``fx_greater`` pick)."""
import random
import shutil
from unittest.mock import patch

import pytest
import yaml
from fastapi.testclient import TestClient

from aose.characters.storage import load_character, new_character_id, save_character
from aose.data.loader import GameData
from aose.engine.grant_rolls import (GrantRollError, granted_picks, level_bonus, pending,
                                     result_for, roll_grant)
from aose.engine.level_choices import all_capacities, grant_roll_capacities, talent_capacities
from aose.models import Ability, CharacterSpec, ClassEntry, RuleSet
from aose.paths import game_dir
from aose.sheet.view import build_sheet
from tests.twin import EXAMPLES_DIR, FIXTURE_PACK, TWIN_ID, fixture_games
from aose.web.app import create_app

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 13}


@pytest.fixture(scope="module")
def fx():
    return GameData.load(FIXTURE_PACK)


@pytest.fixture(scope="module")
def ose():
    return GameData.load(game_dir("ose"))


@pytest.fixture
def tmp_fixture_pack(tmp_path):
    pack = tmp_path / "pack"
    shutil.copytree(FIXTURE_PACK, pack)
    return pack


def charmer(fx, level):
    return CharacterSpec(
        name="Wisp", race_id="fx_fey", alignment="neutral", abilities=ABILITIES,
        ruleset=RuleSet(game=TWIN_ID, **fx.game.pinned_rules),
        classes=[ClassEntry(class_id="fx_charmer", level=level, hp_rolls=[3] * level)],
        feature_choices={"fx_charms": ["fx_glow"]},
    )


def roll_with_total(spec, fx, roll_id, total, modifier=0):
    """Roll ``roll_id`` with the dice fixed so the stored total is ``total``."""
    gr = fx.classes["fx_charmer"].grant_rolls[0]
    lvl = next(lvl for _c, r, lvl in pending(spec, fx) if r.id == roll_id)
    face = total - level_bonus(gr, lvl) - modifier
    with patch("aose.engine.grant_rolls.roll_dice", return_value=face):
        return roll_grant(spec, fx, roll_id, modifier=modifier)


def test_one_roll_pending_per_level_gained(fx):
    assert pending(charmer(fx, 1), fx) == []
    assert [lvl for _c, _r, lvl in pending(charmer(fx, 3), fx)] == [2, 3]


def test_a_no_rune_result_spends_the_roll(fx):
    s = charmer(fx, 2)
    assert roll_with_total(s, fx, "fx_favour", 2) == (2, 2)
    assert s.grant_rolls == {"fx_favour": {2: 2}}
    assert pending(s, fx) == []
    assert granted_picks(s, fx, "fx_charms") == 0 and granted_picks(s, fx, "fx_greater") == 0


def test_level_bonus_and_bands(fx):
    r = fx.classes["fx_charmer"].grant_rolls[0]
    assert (level_bonus(r, 2), level_bonus(r, 3)) == (0, 1)
    assert [result_for(r, t).group for t in (2, 3, 7, 8, 12)] == [
        None, "fx_charms", "fx_charms", "fx_greater", "fx_greater"]


def test_the_roll_adds_the_level_bonus_and_modifier(fx):
    s = charmer(fx, 3)
    s.grant_rolls = {"fx_favour": {2: 5}}
    with patch("aose.engine.grant_rolls.roll_dice", return_value=6):
        assert roll_grant(s, fx, "fx_favour", modifier=-2) == (3, 6 + 1 - 2)
    assert s.grant_rolls == {"fx_favour": {2: 5, 3: 5}}
    with pytest.raises(GrantRollError):
        roll_grant(s, fx, "fx_favour")                      # nothing left


def test_granted_picks_follow_the_current_level(fx):
    s = charmer(fx, 3)
    s.grant_rolls = {"fx_favour": {2: 9, 3: 4}}
    caps = {c.group_id: c for c in talent_capacities(s, fx)}
    assert (caps["fx_greater"].earned, caps["fx_charms"].earned) == (1, 3 + 1)
    s.classes[0].level = 2
    caps = {c.group_id: c for c in talent_capacities(s, fx)}
    assert (caps["fx_charms"].earned, caps["fx_greater"].earned) == (2, 1)


def test_no_greater_capacity_offered_before_a_roll_grants_one(fx):
    s = charmer(fx, 1)
    assert {c.group_id: c.earned for c in talent_capacities(s, fx)}["fx_greater"] == 0
    assert "fx_greater" not in {c.group_id for c in all_capacities(s, fx)}


def test_grant_roll_capacity(fx):
    s = charmer(fx, 3)
    (cap,) = grant_roll_capacities(s, fx)
    assert (cap.kind, cap.group_id, cap.label, cap.earned, cap.spent) == (
        "grant_roll", "fx_favour", "Fey Favour", 2, 0)
    roll_with_total(s, fx, "fx_favour", 5)
    (cap,) = grant_roll_capacities(s, fx)
    assert (cap.spent, cap.remaining) == (1, 1)
    assert grant_roll_capacities(charmer(fx, 1), fx)[0].earned == 0


def test_modifier_out_of_range_is_refused(fx):
    s = charmer(fx, 2)
    for bad in (-3, 3):
        with pytest.raises(GrantRollError, match="-2 to \\+2"):
            roll_grant(s, fx, "fx_favour", rng=random.Random(1), modifier=bad)
    assert s.grant_rolls == {}
    level, total = roll_grant(s, fx, "fx_favour", rng=random.Random(1), modifier=2)
    assert level == 2 and 4 <= total <= 14


def test_spec_round_trips_grant_rolls(fx):
    s = charmer(fx, 3)
    s.grant_rolls = {"fx_favour": {2: 9}}
    back = CharacterSpec.model_validate_json(s.model_dump_json())
    assert back.grant_rolls == {"fx_favour": {2: 9}}


# --- the route -------------------------------------------------------------------

@pytest.fixture
def fx_client(tmp_path, tmp_path_factory):
    app = create_app(games=fixture_games(tmp_path_factory.mktemp("packs")),
                     characters_dir=tmp_path / "characters", drafts_dir=tmp_path / "drafts",
                     settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters = tmp_path / "characters"
    return c


def test_grant_roll_route(fx_client, fx):
    cid = new_character_id()
    save_character(cid, charmer(fx, 2), fx_client.characters)
    sheet = fx_client.get(f"/character/{cid}", headers=SPA).json()["data"]["sheet"]
    cap = next(c for c in sheet["level_choices"] if c["kind"] == "grant_roll")
    assert (cap["group_id"], cap["remaining"]) == ("fx_favour", 1)
    assert "grant_roll_results" not in sheet

    with patch("aose.engine.grant_rolls.roll_dice", return_value=8):
        r = fx_client.post(f"/character/{cid}/grant-roll", data={"roll_id": "fx_favour", "modifier": "1"})
    assert r.status_code == 303
    assert load_character(cid, fx_client.characters).grant_rolls == {"fx_favour": {2: 9}}
    sheet = fx_client.get(f"/character/{cid}", headers=SPA).json()["data"]["sheet"]
    assert sheet["grant_roll_results"] == [
        {"name": "Fey Favour", "level": 2, "total": 9, "text": "One greater charm."}]
    caps = {c["group_id"]: c for c in sheet["level_choices"]}
    assert "fx_favour" not in caps and caps["fx_greater"]["remaining"] == 1
    assert [o["id"] for o in sheet["talent_options"]["fx_greater"]] == ["fx_bloom", "fx_gale"]

    assert fx_client.post(f"/character/{cid}/grant-roll",
                          data={"roll_id": "fx_favour"}).status_code == 400   # none left
    assert fx_client.post(f"/character/{cid}/grant-roll",
                          data={"roll_id": "fx_favour", "modifier": "5"}).status_code == 400


def test_the_sheet_offers_the_roll_with_a_referee_modifier(fx_client, fx):
    cid = new_character_id()
    save_character(cid, charmer(fx, 3), fx_client.characters)
    html = fx_client.get(f"/character/{cid}").text
    assert "Fey Favour (2 to roll)" in html and 'aria-label="Referee modifier"' in html


def test_strict_mode_locks_the_referee_modifier_at_zero(fx_client, fx, monkeypatch):
    """A83: under Strict Mode the referee sets the modifier (DPB p92), so the
    player rolls at 0: a non-zero modifier is refused and the select is gone."""
    from tests.conftest import set_strict
    set_strict(monkeypatch)
    cid = new_character_id()
    save_character(cid, charmer(fx, 3), fx_client.characters)
    html = fx_client.get(f"/character/{cid}").text
    assert "Fey Favour (2 to roll)" in html and 'aria-label="Referee modifier"' not in html
    with patch("aose.engine.grant_rolls.roll_dice", return_value=5):
        r = fx_client.post(f"/character/{cid}/grant-roll", data={"roll_id": "fx_favour", "modifier": "2"})
        assert r.status_code == 400 and "The referee sets the modifier (Strict Mode)." in r.text
        assert load_character(cid, fx_client.characters).grant_rolls == {}
        r = fx_client.post(f"/character/{cid}/grant-roll", data={"roll_id": "fx_favour", "modifier": "0"})
    assert r.status_code == 303
    assert load_character(cid, fx_client.characters).grant_rolls == {"fx_favour": {2: 5}}


# --- the loader ------------------------------------------------------------------

def _edit_roll(pack, change):
    path = pack / "classes" / "fx_charmer.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(doc)
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


@pytest.mark.parametrize("change, match", [
    (lambda d: d["grant_rolls"][0]["results"][1].update(group="fx_nowhere"), "unknown choice group"),
    (lambda d: d["feature_choices"][1].update(pick=1), "pick_by_level or pick: 0"),
    (lambda d: d["grant_rolls"][0]["results"][1].update(max=2), "ascend"),
    (lambda d: d["grant_rolls"][0]["results"][0].pop("max"), "only the last"),
])
def test_loader_rejects_bad_grant_rolls(tmp_fixture_pack, change, match):
    _edit_roll(tmp_fixture_pack, change)
    with pytest.raises(ValueError, match=match):
        GameData.load(tmp_fixture_pack)


def test_ose_dumps_have_no_grant_keys(ose):
    spec = CharacterSpec(name="Hero", abilities={a: 10 for a in Ability}, race_id="human",
                         alignment="neutral", classes=[ClassEntry(class_id="fighter", level=3, hp_rolls=[8, 5, 4])])
    assert "grant_rolls" not in spec.model_dump(mode="json")
    sheet = build_sheet(spec, ose).model_dump(mode="json")
    assert "grant_roll_results" not in sheet
    assert not [c for c in sheet["level_choices"] if c["kind"] == "grant_roll"]
