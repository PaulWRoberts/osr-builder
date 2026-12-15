import random

from aose.characters.storage import load_character, save_character
from aose.engine.retainers import generate_monster_retainer, generate_retainer, promote_to_class
from aose.engine.skills import spread_unspent
from aose.models import CharacterSpec, ClassEntry, Retainer, RuleSet
from tests.settings_helpers import ose_data
from tests.test_talent_levelup import client  # noqa: F401

ABILS = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 14, "CON": 10, "CHA": 10}
EIGHT = ["climb_sheer_surfaces", "find_remove_traps", "hear_noise", "hide_in_shadows",
         "move_silently", "open_locks", "pick_pockets", "read_languages"]
CC1 = RuleSet(d6_thief_skills=True)


def _spec(class_id="thief", level=1, rules=CC1, points=None, **kw):
    return CharacterSpec(name="Nim", abilities=ABILS, race_id="human", alignment="neutral",
                         classes=[ClassEntry(class_id=class_id, level=level, hp_rolls=[3] * level, **kw)],
                         ruleset=rules, expertise_points=points or {})


def test_spread_round_robins_in_block_order():
    spec = _spec()
    spread_unspent(spec, ose_data())
    assert spec.expertise_points == {"thief": {s: 1 for s in EIGHT[:4]}}


def test_spread_tops_up_the_least_trained_first():
    spec = _spec(level=2, points={"thief": {"climb_sheer_surfaces": 4}})
    spread_unspent(spec, ose_data())
    assert spec.expertise_points["thief"] == {"climb_sheer_surfaces": 4, "find_remove_traps": 1,
                                              "hear_noise": 1}


def test_spread_does_nothing_without_the_rule():
    spec = _spec(level=3, rules=RuleSet())
    spread_unspent(spec, ose_data())
    assert spec.expertise_points == {}


def test_hired_thief_spends_its_points():
    hirer = _spec("fighter", level=3)
    hired = generate_retainer(name="Mira", class_ids=["thief"], level=3, race_id="human",
                              alignment="neutral", hiring_spec=hirer, data=ose_data(),
                              rng=random.Random(1))
    assert hired.spec.expertise_points == {"thief": {s: 1 for s in EIGHT}}


def test_promoted_human_spends_its_starting_points():
    human = generate_monster_retainer(name="Boy", monster_id="normal_human", alignment="neutral",
                                      hiring_spec=_spec("fighter", level=3), data=ose_data(),
                                      rng=random.Random(2))
    promote_to_class(human, "thief", ose_data(), rng=random.Random(2))
    assert human.spec.expertise_points == {"thief": {s: 1 for s in EIGHT[:4]}}


def test_retainer_level_up_spends_the_new_points(client):  # noqa: F811
    mira = _spec(xp=1200, points={"thief": {s: 1 for s in EIGHT[:4]}})
    save_character("finn", _spec("fighter", level=3).model_copy(
        update={"retainers": [Retainer(id="r1", spec=mira, loyalty=7)]}), client._characters_dir)
    r = client.post("/character/finn/retainer/r1/levelup", data={"class_id": "thief"})
    assert r.status_code == 303
    after = load_character("finn", client._characters_dir).retainers[0].spec
    assert after.classes[0].level == 2
    assert after.expertise_points == {"thief": {s: 1 for s in EIGHT[:6]}}
