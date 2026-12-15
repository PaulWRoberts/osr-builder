"""The breggle and elf kindred-classes (3b Task 10, DPB pp180-183). A
kindred-class ignores the kindred's traits and has only its own (p180), so
each class carries its own grants (race-as-class: the class's stat block is
self-contained). Dolmenwood pins ``demihumans: both`` (A68), so a player
reaches them through the method step's kindred-class path."""
import pytest
from fastapi.testclient import TestClient

from aose.characters.drafts import load_draft, save_draft
from aose.data.games import Games, pinned_spec
from aose.engine.feature_choices import effective_pick
from aose.engine.features import feature_modifiers, feature_weapons, iter_reached
from aose.engine.innate import innate_abilities
from aose.engine.level_choices import talent_capacities
from aose.engine.skills import skills_detail
from aose.engine.quick_equipment import kit_parts
from aose.engine.spells import memorizable_slots
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 13, "INT": 13, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 13}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


def kindred_class_char(dw, kindred, level=1, **extra):
    return pinned_spec(CharacterSpec(
        name="Kin", race_id=kindred, alignment="neutral", abilities=dict(ABILITIES),
        ruleset=RuleSet(game="dolmenwood"), race_method="demihuman_class",
        classes=[ClassEntry(class_id=kindred, level=level, hp_rolls=[4] * level)], **extra), dw)


def memorizable_slots_at(dw, cid, lvl):
    return memorizable_slots(ClassEntry(class_id=cid, level=lvl), dw.classes[cid], dw,
                             RuleSet(game="dolmenwood"))


def group(owner, group_id):
    return next(g for g in owner.feature_choices if g.id == group_id)


def reached_names(spec, dw):
    return [f.name for f, _l, _src in iter_reached(spec, dw)]


# --- both ---------------------------------------------------------------


def test_kindred_classes_are_race_locked(dw):
    for k in ("breggle", "elf"):
        cls = dw.classes[k]
        assert cls.race_locked == k and cls.max_level == 15 and cls.hit_die == "1d6"
        assert (cls.weapons_allowed, cls.armor_allowed, cls.shields_allowed) == ("all", "all", True)
    assert [a.value for a in dw.classes["breggle"].prime_requisites] == ["INT", "STR"]
    assert [a.value for a in dw.classes["elf"].prime_requisites] == ["CHA", "STR"]
    assert (dw.classes["breggle"].name_level, dw.classes["breggle"].hp_after_name_level) == (10, 2)
    assert (dw.classes["elf"].name_level, dw.classes["elf"].hp_after_name_level) == (10, 1)


def test_kindred_class_has_only_its_own_traits(dw):
    s = kindred_class_char(dw, "elf", level=1)
    names = reached_names(s, dw)
    assert "Magic Resistance" not in names and "Unearthly Beauty" in names
    assert len(names) == len(set(names))      # no kindred trait doubles a class one
    groups = {c.group_id for c in talent_capacities(s, dw)}
    assert groups >= {"glamours", "lesser_runes"} and "kindred_glamour" not in groups


def test_kindred_classes_offered_only_when_chosen(games, tmp_path):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    client = TestClient(app, follow_redirects=False)

    def at_class(method):
        draft_id = client.get("/wizard/new?game=dolmenwood").headers["location"].strip("/").split("/")[1]
        draft = load_draft(draft_id, tmp_path / "drafts")
        draft["abilities"] = dict(ABILITIES)
        save_draft(draft_id, draft, tmp_path / "drafts")
        assert client.post(f"/wizard/{draft_id}/abilities", data={}).status_code == 303
        r = client.post(f"/wizard/{draft_id}/method", data={"race_method": method})
        assert r.status_code == 303
        if method == "race_and_class":
            assert client.post(f"/wizard/{draft_id}/race", data={"race_id": "breggle"}).status_code == 303
        offered = client.get(f"/wizard/{draft_id}/class", headers=SPA).json()["data"]["classes"]
        return draft_id, {c["id"] for c in offered}

    folded, offered = at_class("demihuman_class")
    assert {"breggle", "elf"} <= offered
    assert client.post(f"/wizard/{folded}/class", data={"class_id": "elf"}).status_code == 303
    draft = load_draft(folded, tmp_path / "drafts")
    assert (draft["race_id"], draft["class_id"]) == ("elf", "elf")
    _separate, offered = at_class("race_and_class")
    assert not {"breggle", "elf"} & offered


# --- the breggle kindred-class (DPB pp180-181) ----------------------------


def test_breggle_advancement(dw):
    p = dw.classes["breggle"].progression
    assert [p[n].xp_required for n in (2, 4, 10, 15)] == [2000, 8000, 380000, 980000]
    assert [19 - p[n].thac0 for n in (1, 3, 9, 15)] == [1, 2, 6, 10]
    assert p[1].saves == {"death": 12, "wands": 13, "paralysis": 14, "breath": 15, "spells": 16}
    assert p[15].saves == {"death": 3, "wands": 4, "paralysis": 5, "breath": 6, "spells": 7}


def test_breggle_kindred_class_casts_from_level_4(dw):
    assert dw.classes["breggle"].spell_lists == ["arcane"]
    assert dw.classes["breggle"].starting_spell_books is None
    assert memorizable_slots_at(dw, "breggle", 3) == {} and memorizable_slots_at(dw, "breggle", 4) == {1: 1}
    assert memorizable_slots_at(dw, "breggle", 6) == {1: 2, 2: 1}
    assert memorizable_slots_at(dw, "breggle", 15) == {1: 4, 2: 4, 3: 3, 4: 3, 5: 2}


def test_breggle_gaze_uses(dw):
    def gaze(level):
        return {a.id: a.max_uses for a in innate_abilities(kindred_class_char(dw, "breggle", level), dw)}.get("gaze")
    assert gaze(3) is None                           # longhorn status comes at Level 4
    assert [gaze(n) for n in (4, 6, 8, 10, 13, 15)] == [1, 2, 3, 4, 5, 5]
    assert "Using Magic Items" not in reached_names(kindred_class_char(dw, "breggle", 3), dw)


def test_breggle_fur_and_horns(dw):
    s1 = kindred_class_char(dw, "breggle", 1)
    fur = [m for m in feature_modifiers(s1, dw) if m.target == "ac"]
    assert [(m.op, m.value, m.condition) for m in fur] == [("add", 1, "unarmored_or_light")]
    horns = lambda lvl: dict(feature_weapons(kindred_class_char(dw, "breggle", lvl), dw))["horns"]["damage"]
    assert [horns(n) for n in (1, 3, 6, 9, 10, 15)] == ["1d4", "1d4+1", "1d6", "1d6+1", "1d6+2", "1d6+2"]


def test_breggle_research_from_level_4(dw):
    r = dw.classes["breggle"].research
    assert (r.from_level, r.page) == (4, "DPB p180")


# --- the elf kindred-class (DPB pp182-183) --------------------------------


def test_elf_advancement(dw):
    p = dw.classes["elf"].progression
    assert [p[n].xp_required for n in (2, 5, 9, 15)] == [3500, 28000, 450000, 1470000]
    assert p[1].saves == {"death": 11, "wands": 12, "paralysis": 13, "breath": 16, "spells": 14}
    assert p[15].saves == {"death": 2, "wands": 3, "paralysis": 4, "breath": 7, "spells": 5}


def test_elf_glamours_and_runes_as_the_enchanters(dw):
    elf = dw.classes["elf"]
    g = group(elf, "glamours")
    assert (g.roll_dice, g.options_from) == ("d20", "glamours")
    assert [effective_pick(g, n) for n in range(1, 16)] == [1, 2, 3, 3, 4, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10]
    lesser = group(elf, "lesser_runes")
    assert (lesser.pick_by_level, lesser.roll_dice, lesser.options_from) == ({1: 1}, "d6", "lesser_runes")
    for t in ("greater_runes", "mighty_runes"):
        assert (group(elf, t).pick, group(elf, t).roll_dice, group(elf, t).options_from) == (0, "d6", t)
    (roll,) = elf.grant_rolls
    assert (roll.id, roll.dice, roll.from_level, roll.level_bonus) == ("rune_granted", "2d6", 2, {3: 1, 6: 2, 10: 3})
    assert [(r.max, r.group) for r in roll.results] == [
        (2, None), (7, "lesser_runes"), (11, "greater_runes"), (None, "mighty_runes")]


def test_elf_skills(dw):
    def targets(level):
        return {r.id: r.target for r in skills_detail(kindred_class_char(dw, "elf", level), dw)}
    assert {k: targets(1)[k] for k in ("detect_magic", "listen", "search")} == {
        "detect_magic": 5, "listen": 5, "search": 5}
    assert [targets(n)["detect_magic"] for n in (4, 5, 7, 9, 15)] == [5, 4, 3, 2, 2]


def test_elf_unearthly_beauty(dw):
    mods = [m for m in feature_modifiers(kindred_class_char(dw, "elf"), dw) if m.target == "ability:CHA"]
    assert [(m.op, m.value, m.condition) for m in mods] == [("add", 2, "vs_mortals")]
    assert not [m for m in feature_modifiers(kindred_class_char(dw, "elf"), dw)
                if m.target.startswith("save:")]   # no Magic Resistance: the saves table holds it


# --- kits (Call 19: armour and weapons; the trinket stays the kindred's) ---


def test_kindred_class_kits(dw):
    for k in ("breggle", "elf"):
        kit = dw.classes[k].kit
        assert [s.id for s in kit.steps] == ["armour", "weapons"]
        assert len(kit.tables["armour"].rows) == 6
    assert [r.text for r in dw.classes["breggle"].kit.tables["weapons"].rows] == [
        "Dagger", "Longsword", "Mace", "Shortbow + 20 arrows", "Shortsword", "Spear"]
    assert [(r.text, r.span) for r in dw.classes["elf"].kit.tables["weapons"].rows] == [
        ("Dagger", 1), ("Longsword", 2), ("Shortbow + 20 arrows", 2), ("Shortsword", 1)]
    for k in ("breggle", "elf"):
        keys = [p.key for p in kit_parts(dw, k, k)]
        assert f"class.{k}.armour" in keys and f"race.{k}.trinket" in keys
