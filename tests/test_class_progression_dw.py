"""Class progression a Dolmenwood class needs (2a Task 10): attack-bonus rows
stored as THAC0, flat hit points to a class's own top level (15, DW p65), and
repeatable talents (Slayer, Weapon specialist: "may be chosen multiple times",
DW p64).

Proved on the fixture pack plus ``fx_champion``, an in-test class with invented
numbers (no Dolmenwood content: Task 11 imports the real classes).
"""
import random
import shutil
from dataclasses import replace

import pytest
import yaml
from fastapi.testclient import TestClient

from aose.characters.storage import load_character, new_character_id, save_character
from aose.data.loader import GameData
from aose.engine.attacks import attack_profiles
from aose.engine.feature_choices import ChoiceError, roll_choice, validate_choice
from aose.engine.features import feature_modifiers
from aose.engine.hp import max_hp
from aose.models import CharacterSpec, ClassEntry, ItemInstance, RuleSet
from aose.models.character_class import ClassLevelData, HighLevelAdvancement
from aose.models.choice import FeatureChoice
from aose.web.app import create_app
from aose.web.wizard import _apply_rule_changes
from tests.twin import EXAMPLES_DIR, FIXTURE_PACK, TWIN_ID, fixture_games

SAVES = {"death": 12, "wands": 13, "paralysis": 14, "breath": 15, "spells": 16}
SPA = {"X-AOSE-SPA": "1"}
GROUP = "fx_talents"

# Invented attack bonuses for Levels 1..15 (a martial-looking curve).
ATTACK = [1, 1, 2, 3, 3, 4, 5, 5, 6, 7, 7, 8, 9, 9, 10]

CHAMPION = {
    "id": "fx_champion",
    "name": "Fixture Champion",
    "prime_requisites": ["STR"],
    "max_level": 15,
    "hit_die": "1d8",
    "name_level": 10,
    "hp_after_name_level": 2,
    "weapons_allowed": "all",
    "armor_allowed": "all",
    "shields_allowed": True,
    "progression": {
        lvl: {"xp_required": 0 if lvl == 1 else 1000 * 2 ** (lvl - 2),
              "attack": ATTACK[lvl - 1], "saves": SAVES}
        for lvl in range(1, 16)
    },
    "feature_choices": [{
        "id": GROUP,
        "name": "Fixture Talents",
        "pick_by_level": {2: 1, 6: 2, 10: 3, 14: 4},
        "options": [
            {"id": "fx_cleave", "name": "Cleave"},
            {"id": "fx_slayer", "name": "Slayer", "repeatable": True,
             "param": {"kind": "text", "label": "Enemy type"},
             "granted_modifiers": [
                 {"target": "attack", "op": "add", "value": 1, "condition": "vs {param}"},
                 {"target": "damage", "op": "add", "value": 1, "condition": "vs {param}"}]},
            {"id": "fx_specialist", "name": "Weapon specialist", "repeatable": True,
             "param": {"kind": "weapon", "label": "Weapon"}},
        ],
    }],
}


@pytest.fixture(scope="module")
def packs(tmp_path_factory):
    """OSE and the fixture pack, with ``fx_champion`` added to the fixture pack."""
    root = tmp_path_factory.mktemp("packs")
    shutil.copytree(FIXTURE_PACK, root / TWIN_ID)
    (root / TWIN_ID / "classes" / "fx_champion.yaml").write_text(
        yaml.safe_dump(CHAMPION, sort_keys=False), encoding="utf-8")
    fixture_games(root)       # copies OSE; proves the registry loads the pack
    return root


@pytest.fixture(scope="module")
def data(packs):
    return GameData.load(packs / TWIN_ID)


@pytest.fixture
def client(tmp_path, packs):
    app = create_app(games=fixture_games(packs), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters = tmp_path / "characters"
    return c


def _champion(data, *, level=6, picks=(), params=None, specialisations=(), rolls=None):
    rules = RuleSet(game=TWIN_ID, **data.game.pinned_rules)
    return CharacterSpec(
        name="Wren", race_id="fx_kin", alignment="neutral", ruleset=rules,
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        classes=[ClassEntry(class_id="fx_champion", level=level,
                            hp_rolls=rolls or [5] * min(level, 10))],
        items=[ItemInstance(instance_id="k1", catalog_id="fx_knife", equip="main_hand")],
        feature_choices={GROUP: list(picks)} if picks else {},
        choice_params=params or {},
        weapon_specialisations=list(specialisations),
    )


def _save(client, spec):
    cid = new_character_id()
    save_character(cid, spec, client.characters)
    return cid


def _talent(client, cid, option_id, param=""):
    return client.post(f"/character/{cid}/talent/add",
                       data={"group_id": GROUP, "option_id": option_id, "param": param})


def _knife(spec, data):
    return next(p for p in attack_profiles(spec, data) if p.weapon_id == "fx_knife")


# --- attack rows -------------------------------------------------------------

def test_attack_row_becomes_thac0():
    row = ClassLevelData.model_validate({"xp_required": 0, "attack": 1, "saves": SAVES})
    assert row.thac0 == 18
    assert "attack" not in row.model_dump()          # input only: stored as thac0


def test_a_row_gives_attack_or_thac0_not_both():
    with pytest.raises(ValueError, match="attack or thac0, not both"):
        ClassLevelData.model_validate({"xp_required": 0, "attack": 1, "thac0": 18, "saves": SAVES})


def test_attack_rows_reach_the_attack_line(data):
    assert data.classes["fx_champion"].progression[15].thac0 == 19 - 10
    # Level 1, attack +1, STR 10, no talents: the knife reads +1 (ascending pin).
    assert _knife(_champion(data, level=1), data).to_hit_ascending == 1
    assert _knife(_champion(data, level=10), data).to_hit_ascending == 7


# --- Level 15 hit points -----------------------------------------------------

def test_level_15_hp_is_flat_after_name_level(data):
    # hit_die d8, name_level 10, hp_after_name_level 2, max_level 15; ten rolls of 5, CON 10
    assert max_hp(_champion(data, level=15), data) == 10 * 5 + 5 * 2


def test_level_15_hp_takes_no_high_level_rate(data):
    """A high-level rate (3) different from the flat rate (2) applies only past
    the class's own top level, so a Level 15 class never reaches it."""
    cls = data.classes["fx_champion"]
    high = cls.model_copy(update={"high_level": HighLevelAdvancement(xp_per_level=1, hp_per_level=3)})
    with_high = replace(data, classes={**data.classes, "fx_champion": high})
    assert max_hp(_champion(data, level=15), with_high) == 10 * 5 + 5 * 2


# --- repeatable talents ------------------------------------------------------

def test_repeatable_option_can_be_picked_twice_with_its_own_params(client, data):
    cid = _save(client, _champion(data, level=6))              # earned 2
    assert _talent(client, cid, "fx_slayer", "wyrms").status_code == 303
    payload = client.get(f"/character/{cid}", headers=SPA).json()
    assert "fx_slayer" in [o["id"] for o in payload["data"]["sheet"]["talent_options"][GROUP]]
    assert _talent(client, cid, "fx_slayer", "undead").status_code == 303
    spec = load_character(cid, client.characters)
    assert spec.feature_choices[GROUP] == ["fx_slayer", "fx_slayer"]
    assert spec.choice_params == {"fx_slayer": "wyrms", "fx_slayer#2": "undead"}
    attack = [m.condition for m in feature_modifiers(spec, data) if m.target == "attack"]
    assert attack == ["vs wyrms", "vs undead"]


def test_repeat_for_the_same_foe_is_refused(client, data):
    cid = _save(client, _champion(data, level=6))
    assert _talent(client, cid, "fx_slayer", "wyrms").status_code == 303
    r = _talent(client, cid, "fx_slayer", "Wyrms")
    assert r.status_code == 400 and "already taken for Wyrms" in r.text
    assert load_character(cid, client.characters).feature_choices[GROUP] == ["fx_slayer"]


def test_non_repeatable_duplicate_is_refused(client, data):
    group = FeatureChoice.model_validate(CHAMPION["feature_choices"][0])
    with pytest.raises(ChoiceError, match="distinct"):
        validate_choice(group, ["fx_cleave", "fx_cleave"], pick=2)
    validate_choice(group, ["fx_slayer", "fx_slayer"], pick=2)      # repeatable: fine
    cid = _save(client, _champion(data, level=6, picks=["fx_cleave"]))
    assert _talent(client, cid, "fx_cleave").status_code == 400


def test_roll_rerolls_duplicates_except_repeatable():
    group = FeatureChoice.model_validate(CHAMPION["feature_choices"][0])
    seen_repeat = False
    for seed in range(40):
        picks = roll_choice(group, random.Random(seed), pick=4)
        assert len(picks) == 4
        assert picks.count("fx_cleave") <= 1
        seen_repeat |= len(set(picks)) < len(picks)
    assert seen_repeat
    plain = group.model_copy(update={"options": [o.model_copy(update={"repeatable": False})
                                                 for o in group.options]})
    picks = roll_choice(plain, random.Random(1), pick=4)
    assert sorted(picks) == sorted({"fx_cleave", "fx_slayer", "fx_specialist"})


def test_weapon_specialist_gives_plus_one_with_no_rule(client, data):
    """The talents need no rule (combat_talents and specialisation pinned off),
    so a weapon the specialist names still gets +1/+1 (audit 1)."""
    base = _knife(_champion(data, level=2), data)
    cid = _save(client, _champion(data, level=6))
    assert _talent(client, cid, "fx_specialist", "fx_knife").status_code == 303
    spec = load_character(cid, client.characters)
    assert spec.weapon_specialisations == ["fx_knife"]
    knife = _knife(spec, data)
    assert knife.specialised and knife.to_hit_ascending == _knife(_champion(data, level=6), data).to_hit_ascending + 1
    assert not base.specialised
    r = _talent(client, cid, "fx_specialist", "fx_knife")
    assert r.status_code == 400 and "already taken for that weapon" in r.text


def test_rule_change_drops_every_occurrence_param():
    draft = {"abilities": {}, "feature_choices": {"combat_talents": ["slayer", "slayer"]},
             "choice_params": {"slayer": "wyrms", "slayer#2": "undead", "other": "x"}}
    _apply_rule_changes(draft, RuleSet(combat_talents=True), RuleSet(combat_talents=False))
    assert draft["choice_params"] == {"other": "x"}


def test_weapon_specialist_takes_a_name_and_refuses_a_no_op(client, data):
    """A weapon param resolves a name in any case to the weapon's id; a repeat
    or a non-weapon is refused and spends nothing (2a fix wave, I1)."""
    cid = _save(client, _champion(data, level=6))
    assert _talent(client, cid, "fx_specialist", "fixture KNIFE").status_code == 303
    assert _talent(client, cid, "fx_specialist", "Fixture Knife").status_code == 400
    assert _talent(client, cid, "fx_specialist", "a big stick").status_code == 400
    spec = load_character(cid, client.characters)
    assert spec.weapon_specialisations == ["fx_knife"]
    assert spec.feature_choices[GROUP] == ["fx_specialist"]
