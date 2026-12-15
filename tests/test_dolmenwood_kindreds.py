"""The six Dolmenwood kindreds, imported from the Dolmenwood Player's Book
(book pp32-55; plan 2a Task 7). Spot values are checked against the book, and
the sheet values come through ``build_sheet``.

Dolmenwood has no classes until Task 11, so the sheet tests borrow OSE's
fighter (the kindred's traits are what is under test, not the class)."""
import copy

import pytest

from aose.data.games import Games, pinned_spec
from aose.engine.languages import LanguageError, validate_languages
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet
from tests._itemhelp import coerce_equipment

KINDREDS = {"breggle", "elf", "grimalkin", "human", "mossling", "woodgrue"}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


@pytest.fixture(scope="module")
def dw_with_fighter(games, dw):
    data = copy.copy(dw)
    data.classes = {"fighter": games.get("ose").classes["fighter"]}
    return data


def _sheet(data, race_id, level=1, **kw):
    base = dict(
        name="T",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id=race_id,
        classes=[ClassEntry(class_id="fighter", level=level, hp_rolls=[8] * level)],
        alignment="neutral",
        ruleset=RuleSet(game="dolmenwood"),
    )
    base.update(kw)
    coerce_equipment(base)
    return build_sheet(pinned_spec(CharacterSpec(**base), data), data)


def _feature(dw, race_id, feature_id):
    return next(f for f in dw.races[race_id].features if f.id == feature_id)


# --- the pack ---------------------------------------------------------------

def test_six_kindreds_with_size_and_type(dw):
    assert {r.id: (r.size, r.creature_type) for r in dw.races.values()} == {
        "breggle": ("medium", "Mortal"), "elf": ("medium", "Fairy"),
        "grimalkin": ("small", "Fairy"), "human": ("medium", "Mortal"),
        "mossling": ("small", "Mortal"), "woodgrue": ("small", "Demi-fey")}
    assert all(r.source == "dpb" and r.is_core for r in dw.races.values())


def test_human_is_the_default_kindred(dw):
    assert dw.default_race_id == "human"


def test_kindred_languages_and_liturgic_bar(dw):
    assert {rid: r.languages for rid, r in dw.races.items()} == {
        "breggle": ["woldish", "gaffe", "caprice"],
        "elf": ["woldish", "sylvan", "high_elfish"],
        "grimalkin": ["woldish", "mewl"],
        "human": ["woldish"],
        "mossling": ["woldish", "mulch"],
        "woodgrue": ["woldish", "sylvan"]}
    assert {r.id for r in dw.races.values() if "liturgic" in r.barred_languages} == {
        "elf", "grimalkin", "woodgrue"}
    # DW p27: a fairy can't learn Liturgic, a mortal can.
    with pytest.raises(LanguageError, match="Liturgic"):
        validate_languages(["liturgic"], dw.races["elf"], None, 18, dw.languages)
    validate_languages(["liturgic"], dw.races["breggle"], None, 18, dw.languages)


def test_ages(dw):
    def ages(rid):
        a = dw.races[rid].age_lifespan
        return str(a.starting), (str(a.lifespan) if a.lifespan else None)
    assert ages("breggle") == ("15 + 2d10", "50 + 2d20")
    assert ages("elf") == ("1d100 × 10", None)
    assert ages("grimalkin") == ("1d100 × 10", None)
    assert ages("human") == ("15 + 2d10", "50 + 2d20")
    assert ages("mossling") == ("50 + 3d6", "200 + 5d8 × 10")
    assert ages("woodgrue") == ("50 + 3d6", "300 + 2d100")


def test_no_kindred_has_ability_modifiers(dw):
    for race in dw.races.values():
        assert not race.ability_modifiers and not race.ability_requirements, race.id


def test_small_kindreds_bar_large_weapons(dw):
    barred = {rid for rid, r in dw.races.items()
              if any("large" in ((f.mechanical or {}).get("prohibited_weapon_sizes") or [])
                     for f in r.features)}
    assert barred == {rid for rid, r in dw.races.items() if r.size == "small"} == {
        "grimalkin", "mossling", "woodgrue"}


# --- traits through the sheet -----------------------------------------------

def test_breggle_horns_gaze_and_fur(dw, dw_with_fighter):
    def horns(level):
        sheet = _sheet(dw_with_fighter, "breggle", level)
        return next(a.damage for a in sheet.attacks if a.name == "Horns")

    # Breggle Advancement (DW p33).
    assert [horns(lv) for lv in (1, 2, 3, 5, 6, 9, 10, 12)] == [
        "1d4", "1d4", "1d4+1", "1d4+1", "1d6", "1d6+1", "1d6+2", "1d6+2"]

    def gaze_uses(level):
        sheet = _sheet(dw_with_fighter, "breggle", level)
        return next((i.max_uses for i in sheet.innate_abilities if i.id == "gaze"), None)

    assert [gaze_uses(lv) for lv in (3, 4, 5, 6, 8, 10)] == [None, 1, 1, 2, 3, 4]
    assert "Gaze" not in {f.name for f in _sheet(dw_with_fighter, "breggle", 3).race_features}

    # Fur: +1 AC unarmoured (or in Light armour); a human has none.
    assert _sheet(dw_with_fighter, "breggle").ac_ascending == 11
    assert _sheet(dw_with_fighter, "human").ac_ascending == 10


def test_elf_skills_and_magic_resistance(dw, dw_with_fighter):
    sheet = _sheet(dw_with_fighter, "elf")
    targets = {s.id: s.target for s in sheet.skills}
    assert targets == {"listen": 5, "search": 5, "survival": 6}
    # +2 Magic Resistance: against magic only, so never in the headline.
    human = {s.name: s.modified for s in _sheet(dw_with_fighter, "human").saves}
    for save in sheet.saves:
        assert save.modified == human[save.name]
        assert any(line.source == "Magic Resistance" and line.bonus == 2 and line.conditional
                   for line in save.lines)
    beauty = _feature(dw, "elf", "unearthly_beauty").granted_modifiers
    assert [(m.target, m.value, m.condition) for m in beauty] == [("ability:CHA", 2, "vs_mortals")]


def test_small_kindred_skills_and_mossling_resilience(dw_with_fighter):
    def targets(rid):
        return {s.id: s.target for s in _sheet(dw_with_fighter, rid).skills}
    assert targets("grimalkin")["listen"] == 5 and targets("woodgrue")["listen"] == 5
    # Survival 5 only when foraging: the headline stays 6.
    assert targets("mossling")["survival"] == 6

    mossling = _sheet(dw_with_fighter, "mossling")
    human = {s.name: s.modified for s in _sheet(dw_with_fighter, "human").saves}
    assert {s.name: s.modified for s in mossling.saves} == {k: v - 2 for k, v in human.items()}
    assert [(s.bonus, s.vs) for s in mossling.situational_saves] == [
        (2, "fungal spores and poison")]
    assert mossling.race_size == "Small" and mossling.race_creature_type == "Mortal"


def test_human_spirited(dw, dw_with_fighter):
    assert [(m.target, m.op, m.value) for m in _feature(dw, "human", "spirited").granted_modifiers] == [
        ("xp_bonus", "add", 10)]
    adv = _sheet(dw_with_fighter, "human").advancement[0]
    assert adv.xp_bonus_pct == 10
    assert _sheet(dw_with_fighter, "breggle").advancement[0].xp_bonus_pct == 0
