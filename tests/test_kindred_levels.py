"""Kindred traits gained or scaled by Level, light-armour AC grants and race
XP bonuses (Dolmenwood Player's Book p33 breggle, p45 human; plan 2a Task 6).

The kindreds are built in the test from OSE's data: the Dolmenwood kindreds
arrive with Task 7's import."""
import copy

import pytest

from aose.data.loader import GameData, _validate_race_weapons
from aose.engine.armor_class import armor_class, armor_class_detail
from aose.engine.features import (character_level, feature_weapons, iter_reached,
                                  resolve_value)
from aose.engine.innate import innate_abilities
from aose.engine.leveling import class_advancement, grant_xp, xp_adjustment_pct
from aose.engine.magic import effective_abilities
from aose.engine.states import offered_states
from aose.models import CharacterSpec, ClassEntry
from aose.models.race import Race
from aose.paths import game_dir
from aose.sheet.view import build_sheet
from tests._itemhelp import coerce_equipment

OSE = GameData.load(game_dir("ose"))

# Breggle advancement (DPB p33): horn damage by Level, gaze from Level 4.
HORNS = {1: "1d4", 3: "1d4+1", 6: "1d6", 9: "1d6+1", 10: "1d6+2"}
BREGGLE = Race(
    id="test_goatfolk", name="Goatfolk", size="medium", creature_type="Mortal",
    features=[
        {"id": "fur", "name": "Fur", "text": "+1 AC unarmoured or in Light armour (DPB p33).",
         "granted_modifiers": [{"target": "ac", "op": "add", "value": 1,
                                "condition": "unarmored_or_light"}]},
        {"id": "gaze", "name": "Gaze", "text": "Charm (DPB p33).", "gained_at_level": 4,
         "daily_uses": {"per_day_by_level": {4: 1, 6: 2, 8: 3, 10: 4}}},
        {"id": "horns", "name": "Horns", "text": "Melee attack (DPB p33).",
         "mechanical": {"weapon": {"name": "Horns", "damage_by_level": HORNS, "melee": True}}},
    ],
)
# Spirited (DPB p45): +10% XP on top of the prime modifier.
SPIRITED = Race(
    id="test_spirited", name="Spirited folk",
    features=[{"id": "spirited", "name": "Spirited", "text": "+10% XP (DPB p45).",
               "granted_modifiers": [{"target": "xp_bonus", "op": "add", "value": 10}]}],
)


@pytest.fixture(scope="module")
def data():
    d = copy.copy(OSE)
    d.races = {**OSE.races, BREGGLE.id: BREGGLE, SPIRITED.id: SPIRITED}
    return d


def _spec(race_id, level=1, str_score=10, **kw):
    base = dict(
        name="T",
        abilities={"STR": str_score, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id=race_id,
        classes=[ClassEntry(class_id="fighter", level=level, hp_rolls=[8] * level)],
        alignment="neutral",
    )
    base.update(kw)
    coerce_equipment(base)
    return CharacterSpec(**base)


def test_character_level_is_the_highest_class_level():
    spec = _spec("human", 3)
    assert character_level(spec) == 3
    spec.classes.append(ClassEntry(class_id="magic_user", level=5, hp_rolls=[4] * 5))
    assert character_level(spec) == 5
    assert character_level(spec.model_copy(update={"classes": []})) is None


def test_horns_damage_follows_the_character_level(data):
    def horn_damage(level):
        return dict(feature_weapons(_spec(BREGGLE.id, level), data))["horns"]["damage"]
    assert horn_damage(1) == "1d4" and horn_damage(2) == "1d4"
    assert horn_damage(3) == "1d4+1" and horn_damage(7) == "1d6"
    assert horn_damage(9) == "1d6+1" and horn_damage(12) == "1d6+2"
    assert "damage_by_level" not in dict(feature_weapons(_spec(BREGGLE.id, 5), data))["horns"]


def test_race_feature_waits_for_its_level(data):
    def uses_at(level):
        spec = _spec(BREGGLE.id, level)
        rows = {a.id: a.max_uses for a in innate_abilities(spec, data)}
        return rows.get("gaze")
    assert uses_at(3) is None and uses_at(4) == 1 and uses_at(6) == 2
    assert uses_at(9) == 3 and uses_at(10) == 4
    names = lambda level: [f["name"] for f in build_sheet(_spec(BREGGLE.id, level), data)
                           .model_dump()["race_features"]]
    assert "Gaze" not in names(3) and "Gaze" in names(4)


def test_a_draft_before_its_class_reads_level_one(data):
    spec = _spec(BREGGLE.id).model_copy(update={"classes": []})   # unvalidated, as a draft
    reached = [f.id for f, level, _ in iter_reached(spec, data) if level == 1]
    assert reached == ["fur", "horns"]


def test_fur_counts_unarmoured_and_in_light_armour_only(data):
    def ac_with(race_id, armour=None):
        kw = {"equipped": {"armor": armour}} if armour else {}
        return armor_class(_spec(race_id, **kw), data)[1]      # ascending
    assert ac_with(BREGGLE.id) == ac_with("human") + 1
    assert ac_with(BREGGLE.id, "leather_armor") == ac_with("human", "leather_armor") + 1
    assert ac_with(BREGGLE.id, "chain_mail") == ac_with("human", "chain_mail")
    lines = armor_class_detail(_spec(BREGGLE.id, equipped={"armor": "leather_armor"}), data).lines
    assert any(line.source == "Fur" and not line.conditional for line in lines)


def test_spirited_adds_to_the_prime_modifier(data):
    spec = _spec(SPIRITED.id, str_score=13)                  # fighter prime 13: +5%
    cls = data.classes["fighter"]
    assert xp_adjustment_pct(spec, data, cls) == 15
    assert class_advancement(spec, data, spec.classes[0]).xp_bonus_pct == 15
    grant_xp(spec, data, 1000)
    assert spec.classes[0].xp == 1150
    assert xp_adjustment_pct(_spec("human", str_score=13), data, cls) == 5


def test_no_ose_race_feature_reads_a_level():
    """Every OSE race feature resolves the same at Levels 1 and 14."""
    def race_view(race, level):
        spec = _spec(race.id, level)
        own = {f.id for f in race.features}
        eff = effective_abilities(spec, OSE)
        grants = [(f.id, g.target, resolve_value(g, level=lvl, eff=eff))
                  for f, lvl, src in iter_reached(spec, OSE) if src == race.name
                  for g in f.granted_modifiers]
        weapons = [w for w in feature_weapons(spec, OSE) if w[0] in own]
        uses = [(a.id, a.max_uses) for a in innate_abilities(spec, OSE) if a.id in own]
        states = [(o.state.id, o.bonus_hp_dice) for o in offered_states(spec, OSE)
                  if race.name in o.sources or set(o.sources) & {f.name for f in race.features}]
        return grants, weapons, uses, states
    for race in OSE.races.values():
        assert all(f.gained_at_level == 1 for f in race.features), race.id
        assert race_view(race, 1) == race_view(race, 14), race.id


@pytest.mark.parametrize("bands", [
    {2: "1d4"},                    # doesn't start at 1
    {1: "1d4", 3: "a lot"},        # not dice
    {1: "1d4", 3: "1d4-1"},        # not NdS(+N)
])
def test_loader_refuses_a_bad_damage_band(bands):
    race = Race(id="bad", name="Bad", features=[{
        "id": "horns", "name": "Horns", "text": "x",
        "mechanical": {"weapon": {"name": "Horns", "damage_by_level": bands}}}])
    with pytest.raises(ValueError, match="race bad: damage_by_level must start at 1"):
        _validate_race_weapons({"bad": race})
    _validate_race_weapons({BREGGLE.id: BREGGLE})
