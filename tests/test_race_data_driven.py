"""Race behaviour comes from race data, never from a race id: the HP best-of
roll (Human's Blessed) and the default race."""

import pytest

from aose.data.loader import GameData
from aose.engine.features import hp_best_of
from aose.models import RuleSet
from aose.models.race import Race, RaceFeature
from aose.paths import game_dir


@pytest.fixture(scope="module")
def data():
    return GameData.load(game_dir("ose"))


def _race(**mechanical):
    return Race(id="giantkin", name="Giantkin", features=[
        RaceFeature(id="hardy", name="Hardy", text="Roll HP thrice, keep the best.",
                    mechanical={"hit_point_rolls": 3, "take": "best", **mechanical})])


def test_any_race_feature_grants_best_of_hp():
    assert hp_best_of(_race(), RuleSet(), "race_and_class", race_as_class=False) == (3, "Hardy")


def test_best_of_hp_follows_the_features_rule():
    race = _race(requires_rule="human_racial_abilities")
    off = RuleSet(human_racial_abilities=False)
    on = RuleSet(human_racial_abilities=True)
    assert hp_best_of(race, off, "race_and_class", race_as_class=False) == (1, None)
    assert hp_best_of(race, on, "race_and_class", race_as_class=False) == (3, "Hardy")
    # a race-and-class-only rule is never in play for a demihuman-class character
    assert hp_best_of(race, on, "demihuman_class", race_as_class=False) == (1, None)


def test_race_as_class_never_gets_race_hp_best_of():
    assert hp_best_of(_race(), RuleSet(), "demihuman_class", race_as_class=True) == (1, None)


def test_human_blessed_comes_from_its_data(data):
    on = RuleSet(human_racial_abilities=True)
    assert hp_best_of(data.races["human"], on, "race_and_class",
                      race_as_class=False) == (2, "Blessed")
    assert hp_best_of(data.races["elf"], on, "race_and_class",
                      race_as_class=False) == (1, None)


def test_default_race_is_the_one_flagged_in_data(data):
    assert [rid for rid, r in data.races.items() if r.default] == [data.default_race_id]
    assert data.default_race_id == "human"


# ── Blessed at level-up (PB p30: "including at 1st level") ──────────────────

ABILITIES = {"STR": 15, "INT": 13, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}


def _fighter(race_id, ruleset, race_method="race_and_class"):
    from aose.models import CharacterSpec, ClassEntry
    return CharacterSpec(name="Hob", abilities=ABILITIES, race_id=race_id, alignment="law",
                         classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8], xp=2500)],
                         ruleset=ruleset, race_method=race_method)


def _dice(monkeypatch, values):
    seq = iter(values)
    monkeypatch.setattr("aose.engine.leveling.roll_hp", lambda hit_die, rng=None, **_: next(seq))


def test_blessed_level_up_rolls_twice_and_keeps_the_best(data, monkeypatch):
    from aose.engine.leveling import confirm_level_up, roll_pending_hp
    spec = _fighter("human", RuleSet(human_racial_abilities=True))
    _dice(monkeypatch, [2, 7])
    assert roll_pending_hp(spec, data, "fighter") == 7
    assert spec.pending_level_up_dice == {"fighter": [2, 7]}
    assert confirm_level_up(spec, data, "fighter") == 7
    assert spec.classes[0].hp_rolls == [8, 7] and spec.pending_level_up_dice == {}


@pytest.mark.parametrize("race_id, ruleset", [
    ("human", RuleSet(human_racial_abilities=False)),   # rule off
    ("elf", RuleSet(human_racial_abilities=True)),      # no such feature
])
def test_level_up_rolls_once_without_blessed(data, monkeypatch, race_id, ruleset):
    from aose.engine.leveling import roll_pending_hp
    spec = _fighter(race_id, ruleset)
    _dice(monkeypatch, [2])
    assert roll_pending_hp(spec, data, "fighter") == 2
    assert spec.pending_level_up_dice == {}


def test_level_up_modal_shows_blessed_dice(data, monkeypatch):
    from aose.engine.leveling import cancel_pending_level_up, roll_pending_hp
    from aose.sheet.view import build_sheet
    spec = _fighter("human", RuleSet(human_racial_abilities=True))
    _dice(monkeypatch, [5, 3])
    roll_pending_hp(spec, data, "fighter")
    modal = next(m for m in build_sheet(spec, data).level_up_modals if m.class_id == "fighter")
    assert (modal.hp_best_of, modal.pending, modal.pending_dice) == ("Blessed", 5, [5, 3])
    cancel_pending_level_up(spec, "fighter")
    assert spec.pending_level_up_dice == {}

