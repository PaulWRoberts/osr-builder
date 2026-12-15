"""Rules regressions from the supplied Demonic Grimoire pp. 118–127 excerpt."""
from pathlib import Path
import random

import pytest

from aose.data.loader import GameData
from aose.engine.feature_choices import roll_choice
from aose.engine.innate import innate_abilities, spend_innate, reset_innate
from aose.engine import spells
from aose.engine.sources import class_available, race_available, class_level_cap
from aose.models import Ability, CharacterSpec, ClassEntry, RuleSet, FeatureChoice
from tests.content_helpers import sources_except
from aose.paths import game_dir


@pytest.fixture(scope="module")
def data():
    return GameData.load(game_dir("ose"))


def spec(cid, level=1, race="human", **kwargs):
    return CharacterSpec(name="Demonic test", abilities={a: 13 for a in Ability},
                         alignment="chaos", race_id=race,
                         classes=[ClassEntry(class_id=cid, level=level, hp_rolls=[4])],
                         **kwargs)


def test_weighted_distinct_rolls():
    group = FeatureChoice.model_validate(dict(id="g", name="G", pick=1, options=[
        dict(id="rare", name="Rare", roll_weight=1),
        dict(id="common", name="Common", roll_weight=99)]))
    rng = random.Random(42)
    rare = sum(roll_choice(group, rng) == ["rare"] for _ in range(2000))
    assert 5 < rare < 45
    assert set(roll_choice(group, rng, pick=2)) == {"rare", "common"}


def test_source_and_separate_tiefling(data):
    assert data.sources["ose_demonic_grimoire"].name == "Old-School Essentials Demonic Grimoire"
    assert data.classes["tiefling"].source == "carcass_crawler_3"
    cls = data.classes["tiefling_demonic_grimoire"]
    race = data.races[cls.race_locked]
    assert data.classes["tiefling"].name == "Tiefling (Carcass Crawler)"
    assert cls.name == race.name == "Tiefling"   # supplements sit closer to core
    on = ["ose_demonic_grimoire"]
    assert class_available(cls, RuleSet(demihumans="demihuman_classes", content_sources=on))
    assert not class_available(cls, RuleSet(demihumans="race_and_class", content_sources=on))
    disabled = RuleSet(content_sources=sources_except("ose_demonic_grimoire"))
    assert not race_available(race, disabled)
    for cid in ("chaos_knight", "cultist", "demon_hunter"):
        assert not class_available(data.classes[cid], disabled)
    assert class_level_cap(race, "chaos_knight", RuleSet()) == 8
    assert class_level_cap(race, "illusionist", RuleSet()) == 10
    assert "cultist" not in race.allowed_classes  # not listed in the supplied table


@pytest.mark.parametrize("level,cap", [(1,1),(4,1),(5,2),(9,2),(10,3),(14,3)])
def test_hellish_strike_daily_cap(data, level, cap):
    pc = spec("chaos_knight", level)
    ab = next(a for a in innate_abilities(pc, data) if a.id == "hellish_strike")
    assert ab.max_uses == cap
    spent = spend_innate(pc, "hellish_strike", data)
    assert next(a for a in innate_abilities(spent, data) if a.id == ab.id).remaining == cap - 1
    assert reset_innate(spent).innate_uses == {}


@pytest.mark.parametrize("level", [4,5,6,7])
def test_demon_hunter_restricted_spells(data, level):
    cls = data.classes["demon_hunter"]
    entry = ClassEntry(class_id=cls.id, level=level)
    assert {s.id for s in spells.learnable_spells(entry, cls, data)} == {
        "magic_user_detect_magic", "magic_user_read_magic"}
    with pytest.raises(spells.SpellError):
        spells.learn(entry, cls, data, RuleSet(), "magic_user_magic_missile")
    entry.spellbook = ["magic_user_magic_missile"]
    with pytest.raises(spells.SpellError):
        spells.assign_slot(entry, cls, data, 1, "magic_user_magic_missile")
    entry.level = 8
    assert spells.assign_slot(entry, cls, data, 1, "magic_user_magic_missile").slots


def test_heritage_tables_and_no_double_grants(data):
    cid = "tiefling_demonic_grimoire"
    cls = data.classes[cid]
    assert cls.feature_choices == data.races[cid].feature_choices
    for group in cls.feature_choices:
        assert group.pick == 2
        assert group.roll_dice == "d100"
        assert sum(o.roll_weight for o in group.options) == 100
    gifts = next(g for g in cls.feature_choices if g.id == "demonic_gifts")
    daily = [o.id for o in gifts.options if o.daily_uses][:2]
    pc = spec(cid, race=cid, feature_choices={gifts.id: daily})
    assert len(innate_abilities(pc, data)) == 2


def test_progression_and_slots(data):
    assert data.classes["chaos_knight"].progression[9].spell_slots == {1: 1}
    assert not data.classes["demon_hunter"].progression[3].spell_slots
    assert data.classes["cultist"].progression[5].spell_slots == {1:2,2:2,3:1,4:1}
    assert data.classes["cultist"].progression[14].saves["death"] == 6
    assert data.classes["tiefling_demonic_grimoire"].progression[10].xp_required == 360000


def test_hunter_scroll_use_starts_at_four(data):
    from aose.engine.spell_sources import new_spell_source, can_cast_scroll
    scroll = new_spell_source("scroll", "arcane", ["magic_user_magic_missile"], data)
    scroll.unlocked = True
    assert not can_cast_scroll(scroll, spec("demon_hunter", 3), data)
    assert can_cast_scroll(scroll, spec("demon_hunter", 4), data)


def test_restricted_copy_choices(data):
    from aose.engine.spell_sources import new_spell_source, copyable_spell_ids
    source = new_spell_source("spellbook", "arcane", [
        "magic_user_magic_missile", "magic_user_detect_magic"], data)
    source.unlocked = True
    cls = data.classes["demon_hunter"]
    entry = ClassEntry(class_id=cls.id, level=4)
    assert copyable_spell_ids(source, entry, cls, data, RuleSet(advanced_spell_books=True)) == {
        "magic_user_detect_magic"}


@pytest.mark.parametrize("level,bonus", [(1,1),(4,2),(9,3)])
def test_hunter_conditional_bonuses_and_language(data, level, bonus):
    from aose.engine.features import feature_modifiers
    from aose.engine.languages import granted_languages
    from aose.engine.saves import situational_save_bonuses
    pc = spec("demon_hunter", level)
    modifiers = feature_modifiers(pc, data)
    assert {(m.target, m.value, m.condition) for m in modifiers if m.target in ("attack","damage")} == {
        ("attack",bonus,"vs demons"),("damage",bonus,"vs demons")}
    assert granted_languages(pc, data) == ["demonic"]
    assert any(b.bonus == 2 for b in situational_save_bonuses(pc, data))


def test_tiefling_xp_bonus_uses_thirteen(data):
    from aose.engine.leveling import prime_req_bonus_pct
    pc = spec("tiefling_demonic_grimoire", race="tiefling_demonic_grimoire")
    assert prime_req_bonus_pct(data.classes[pc.classes[0].class_id], pc.abilities) == 10


def test_cultist_weapon_permissions(data):
    from aose.engine.proficiency import allowed_weapon_ids
    assert allowed_weapon_ids([data.classes["cultist"]], data, RuleSet()).listed == {"dagger", "garotte", "staff"}


def test_cultist_offers_garotte_for_remaining_proficiency(data):
    from aose.sheet.view import build_sheet
    pc = spec("cultist", ruleset=RuleSet(weapon_proficiency=True),
              weapon_proficiencies=["dagger", "staff"])
    sheet = build_sheet(pc, data)
    capacity = next(c for c in sheet.level_choices if c.kind == "proficiency")
    assert (capacity.earned, capacity.spent, capacity.remaining) == (3, 2, 1)
    assert [w["id"] for w in sheet.proficiency_weapon_options] == ["garotte"]


def test_cultist_can_finish_proficiencies_with_available_weapons(tmp_path):
    from fastapi.testclient import TestClient
    from aose.web.app import create_app
    from aose.characters import save_draft, load_draft
    root = Path(__file__).parent.parent
    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=tmp_path / "examples", seed_from_examples=False)
    client = TestClient(app, follow_redirects=False)
    save_draft("cultist", dict(
        ruleset=RuleSet(weapon_proficiency=True).model_dump(),
        abilities={a.value: 13 for a in Ability}, race_id="human", class_id="cultist",
    ), tmp_path / "drafts")
    response = client.post("/wizard/cultist/proficiencies", data={"weapon":["dagger", "garotte", "staff"]})
    assert response.status_code == 303
    assert load_draft("cultist", tmp_path / "drafts")["proficiencies"]["weapons"] == ["dagger", "garotte", "staff"]


def test_wizard_and_sheet_flows(data, tmp_path):
    from fastapi.testclient import TestClient
    from aose.web.app import create_app
    from aose.characters import save_character, save_draft, load_draft
    root = Path(__file__).parent.parent
    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=tmp_path / "examples", seed_from_examples=False)
    client = TestClient(app, follow_redirects=False)
    cid = "tiefling_demonic_grimoire"
    for split in (False, True):
        draft_id = "split" if split else "basic"
        save_draft(draft_id, dict(
            ruleset=RuleSet(demihumans="race_and_class" if split else "demihuman_classes").model_dump(),
            abilities={a.value: 13 for a in Ability}, abilities_confirmed=True,
            race_id=cid, class_id="fighter" if split else cid,
            ability_adjustments={}, hp_roll=4,
        ), tmp_path / "drafts")
        response = client.get(f"/wizard/{draft_id}/class_setup")
        assert response.status_code == 200
        assert "Demonic Gifts" in response.text
        for group in ("demonic_gifts", "demonic_appearance"):
            response = client.post(f"/wizard/{draft_id}/feature-choices/roll", data={"group_id":group})
            assert response.status_code == 303
            chosen = load_draft(draft_id, tmp_path / "drafts")["feature_choices"][group]
            assert len(set(chosen)) == 2
    for class_id in ("chaos_knight", "cultist", "demon_hunter", cid):
        pc = spec(class_id, level=10, race=cid if class_id == cid else "human")
        if class_id == cid:
            pc.feature_choices = {"demonic_gifts":["dg_demonic_gifts_59","dg_demonic_gifts_85"]}
        save_character(class_id, pc, tmp_path / "characters")
        for suffix in ("", "/print"):
            response = client.get(f"/character/{class_id}{suffix}")
            assert response.status_code == 200
            assert data.classes[class_id].name in response.text
    assert "Old-School Essentials Demonic Grimoire" in client.get("/settings?new=1").text
