"""Expertise points (CC1 p29): what a class has earned and spent, spending one
point at a time, and the campaign sheet's picker following the GM's policy."""
import pytest

from aose.characters.storage import load_character, new_character_id, save_character
from aose.data.loader import GameData
from aose.engine.energy_drain import energy_drain
from aose.engine.level_choices import all_capacities, skill_capacities
from aose.engine.skills import skills_detail, spend_point
from aose.models import CharacterSpec, ClassEntry, RuleSet
from tests.settings_helpers import SPA, ose_data
from tests.test_talent_levelup import client  # noqa: F401
from tests.twin import FIXTURE_PACK, TWIN_ID

ABILS = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 14, "CON": 10, "CHA": 10}
EIGHT = ["climb_sheer_surfaces", "find_remove_traps", "hear_noise", "hide_in_shadows",
         "move_silently", "open_locks", "pick_pockets", "read_languages"]


def _thief(level=1, on=True, points=None, classes=None):
    return CharacterSpec(name="Nim", abilities=ABILS, race_id="human", alignment="neutral",
                         classes=classes or [ClassEntry(class_id="thief", level=level)],
                         ruleset=RuleSet(d6_thief_skills=on), expertise_points=points or {})


def _skill_caps(spec, data=None):
    return [c for c in all_capacities(spec, data or ose_data()) if c.kind == "skills"]


def test_capacity_counts_the_class_level():
    cap, = skill_capacities(_thief(level=3, points={"thief": {"open_locks": 2}}), ose_data())
    assert (cap.kind, cap.group_id, cap.label) == ("skills", "thief", "Thief skill expertise")
    assert (cap.earned, cap.spent, cap.remaining) == (8, 2, 6)


def test_no_capacity_without_the_rule_or_for_other_classes():
    assert skill_capacities(_thief(on=False), ose_data()) == []
    assert skill_capacities(_thief(classes=[ClassEntry(class_id="acrobat", level=3)]), ose_data()) == []


def test_multiclass_thief_earns_by_its_thief_level():
    spec = _thief(classes=[ClassEntry(class_id="fighter", level=5), ClassEntry(class_id="thief", level=1)])
    cap, = skill_capacities(spec, ose_data())
    assert (cap.group_id, cap.earned) == ("thief", 4)


def test_table_only_class_has_no_capacity():
    fx = GameData.load(FIXTURE_PACK)
    rules = lambda on: RuleSet(game=TWIN_ID, **{**fx.game.pinned_rules, "variable_weapon_damage": on})
    spec = CharacterSpec(name="Wren", abilities=ABILS, race_id="fx_kin", alignment="neutral",
                         classes=[ClassEntry(class_id="fx_prowler", level=3)], ruleset=rules(False))
    assert skill_capacities(spec, fx) == []
    spec.ruleset = rules(True)
    cap, = skill_capacities(spec, fx)
    assert (cap.earned, cap.remaining) == (8, 8)


def test_spending_raises_the_skill_and_the_capacity_falls():
    spec = _thief()
    spend_point(spec, ose_data(), "thief", "open_locks")
    spend_point(spec, ose_data(), "thief", "open_locks")
    assert spec.expertise_points == {"thief": {"open_locks": 2}}
    assert _skill_caps(spec)[0].remaining == 2


@pytest.mark.parametrize("class_id,skill_id,why", [
    ("magic_user", "open_locks", "No skill points"),
    ("thief", "swim", "Unknown skill"),
    ("thief", "climb_sheer_surfaces", "already at its best"),
])
def test_spend_refuses(class_id, skill_id, why):
    spec = _thief(level=3, points={"thief": {"climb_sheer_surfaces": 4}})
    with pytest.raises(ValueError, match=why):
        spend_point(spec, ose_data(), class_id, skill_id)
    assert spec.expertise_points == {"thief": {"climb_sheer_surfaces": 4}}


def test_spend_refuses_with_nothing_left():
    spec = _thief(points={"thief": {"open_locks": 4}})
    with pytest.raises(ValueError, match="No skill points"):
        spend_point(spec, ose_data(), "thief", "hear_noise")


def test_drained_thief_keeps_points_and_owes_nothing():
    points = {"thief": {"open_locks": 4, "climb_sheer_surfaces": 4}}          # all 8 of level 3
    spec = _thief(classes=[ClassEntry(class_id="thief", level=3, xp=2400, hp_rolls=[3, 2, 4])],
                  points=points)
    energy_drain(spec, ose_data(), 1, "new_min")
    assert spec.classes[0].level == 2 and spec.expertise_points == points
    assert _skill_caps(spec) == []
    rows = {r.id: r.display for r in skills_detail(spec, ose_data())}
    assert rows["open_locks"] == rows["climb_sheer_surfaces"] == "5-in-6"
    with pytest.raises(ValueError, match="No skill points"):
        spend_point(spec, ose_data(), "thief", "hear_noise")
    spec.classes[0].level = 3
    assert _skill_caps(spec) == []          # regaining the level grants nothing new
    spec.classes[0].level = 4
    assert _skill_caps(spec)[0].remaining == 2


def test_capacity_stops_when_every_skill_is_at_its_best():
    spec = _thief(level=16, points={"thief": {s: 4 for s in EIGHT}})
    cap, = skill_capacities(spec, ose_data())
    assert (cap.earned, cap.remaining) == (32, 0)
    assert _skill_caps(spec) == []


def _save(client, spec):
    cid = new_character_id()
    save_character(cid, spec, client._characters_dir)
    return cid


def test_route_spends_one_point(client):
    cid = _save(client, _thief())
    r = client.post(f"/character/{cid}/skills/spend",
                    data={"class_id": "thief", "skill_id": "open_locks"})
    assert r.status_code == 303
    assert load_character(cid, client._characters_dir).expertise_points == {"thief": {"open_locks": 1}}


@pytest.mark.parametrize("spec", [_thief(on=False), _thief(points={"thief": {"open_locks": 4}})])
def test_route_refuses_without_points(client, spec):
    cid = _save(client, spec)
    r = client.post(f"/character/{cid}/skills/spend",
                    data={"class_id": "thief", "skill_id": "hear_noise"})
    assert r.status_code == 400
    assert load_character(cid, client._characters_dir).expertise_points == spec.expertise_points


@pytest.mark.parametrize("kind,spec,rule", [
    ("talent", CharacterSpec(name="Tal", abilities=ABILS, race_id="human", alignment="neutral",
                             classes=[ClassEntry(class_id="fighter", level=5)],
                             ruleset=RuleSet(combat_talents=True),
                             feature_choices={"combat_talents": ["cleave"]}), "combat_talents"),
    ("skills", _thief(), "d6_thief_skills"),
])
def test_campaign_sheet_picker_follows_the_gm_policy(client, monkeypatch, kind, spec, rule):
    """The character's effective rules keep its rule (prior choices stay
    playable), but the new-choice picker follows the GM's canonical policy:
    with the rule off there, the sheet offers no capacity of that kind."""
    cid = _save(client, spec)

    def offered(policy):
        assignment = {"character_id": cid, "id": "a1", "campaign_id": "c1", "peer_shared": 0,
                      "name": "The Black March", "campaign_ruleset": policy.model_dump_json()}
        monkeypatch.setattr("aose.web.routes._campaign_assignments", lambda request: {cid: assignment})
        r = client.get(f"/character/{cid}", headers=SPA)
        assert r.status_code == 200
        return [c["kind"] for c in r.json()["data"]["sheet"]["level_choices"] if c["kind"] == kind]

    assert offered(RuleSet(**{rule: True})) == [kind]
    assert offered(RuleSet()) == []


def test_spend_route_follows_the_gm_policy(client, monkeypatch):  # 1c review M1, Ruling A54
    """With the campaign's canonical rules off, a stale page or a forged POST
    spends nothing, as talents and proficiencies already refuse."""
    cid = _save(client, _thief())

    def spend(policy):
        assignment = {"character_id": cid, "id": "a1", "campaign_id": "c1", "peer_shared": 0,
                      "name": "The Black March", "campaign_ruleset": policy.model_dump_json()}
        monkeypatch.setattr("aose.web.routes._campaign_assignments", lambda request: {cid: assignment})
        return client.post(f"/character/{cid}/skills/spend",
                           data={"class_id": "thief", "skill_id": "open_locks"})

    r = spend(RuleSet())
    assert r.status_code == 400 and "campaign" in r.json()["detail"]
    assert load_character(cid, client._characters_dir).expertise_points == {}
    assert spend(RuleSet(d6_thief_skills=True)).status_code == 303
    assert load_character(cid, client._characters_dir).expertise_points == {"thief": {"open_locks": 1}}
