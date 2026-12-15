"""Magical research's profile parameters, class grant and stored shapes
(phase 3r Task 1): OSE PB p133-134 defaults, Dolmenwood DPB p78 and p144."""
import json
import shutil
from pathlib import Path

import pytest
import yaml

from aose.data.loader import GameData
from aose.models import (
    CharacterSpec, ClassEntry, CustomSpell, GameProfile, ResearchProject,
)
from aose.models.game import FailureRoll
from aose.models.omit import full_dump
from aose.paths import game_dir
from tests.twin import FIXTURE_PACK, TWIN_ID

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture(scope="module")
def dw():
    return GameData.load(game_dir("dolmenwood"))


def test_ose_defaults_are_the_players_book():
    p = GameProfile(); r, s = p.research, p.spell_books.study
    assert (r.weeks_per_level, r.gp_per_level, r.failure.die, r.failure.fail_at_or_below) == (2, 1000, 100, 15)
    assert (r.rewrite.weeks_per_level, r.rewrite.gp_per_level, r.rewrite.blank_book_item, r.rewrite.fails) == (1, 1000, None, False)
    assert (s.check, s.failure_scope, s.requires_rule, s.language_gate, s.from_scrolls) == (
        "int_table", "source", "advanced_spell_books", False, True)
    assert p.ability_check is None
    t = p.terms
    assert (t.learn_spell, t.learn_spell_action, t.study_spell, t.study_failed, t.spell_level) == (
        "Learn a spell", "Add to spell book", "Copy", "copy failed", "level")
    assert (t.learn_spell_hint, t.study_spell_hint) == ("", "")


def test_dolmenwood_profile(dw):
    r, s, c = dw.game.research, dw.game.spell_books.study, dw.game.ability_check
    assert (r.failure.die, r.failure.fail_at_or_below, r.rewrite.blank_book_item) == (6, 1, "spell_book_blank")
    assert (r.weeks_per_level, r.gp_per_level, r.rewrite.weeks_per_level, r.rewrite.fails) == (2, 1000, 1, False)
    assert (s.check, s.failure_scope, s.requires_rule, s.language_gate, s.from_scrolls) == (
        "ability_check", "level", None, True, False)
    assert (c.die, c.target, c.auto_fail, c.auto_succeed) == (6, 4, 1, 6)
    t = dw.game.terms
    assert (t.learn_spell, t.study_spell, t.spell_level) == ("Mentor", "Study", "Rank")
    assert (t.learn_spell_action, t.study_failed) == ("Learn from mentor", "study failed")
    assert "3 Levels higher" in t.learn_spell_hint and "Intelligence Check" in t.study_spell_hint


def test_fixture_pack_profile():
    fx = GameData.load(FIXTURE_PACK)
    assert fx.game.research.rewrite.blank_book_item == "fx_blank_book"
    assert fx.items["fx_blank_book"].cost_gp == 100
    assert fx.game.spell_books.study.check == "ability_check"
    assert fx.game.terms.spell_level == "Rank"
    assert fx.classes["fx_scribe"].research.page == "fixture"
    assert fx.classes["fx_scribe"].research.from_level == 1


def _magic_user(**extra) -> CharacterSpec:
    return CharacterSpec(
        name="Mage", abilities={a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        race_id="human", classes=[ClassEntry(class_id="magic_user", **extra.pop("entry", {}))],
        alignment="neutral", **extra)


def _custom(**kw) -> CustomSpell:
    base = dict(id="custom_0123456789ab", class_id="magic_user", name="Mauve Bolt",
                level=1, description="A bolt of mauve light.")
    return CustomSpell(**{**base, **kw})


def test_new_keys_are_omitted_at_their_defaults():
    spec = _magic_user()
    dump = spec.model_dump()
    assert "custom_spells" not in dump and "research" not in dump
    assert "study_failed" not in dump["classes"][0]
    full = full_dump(spec)
    assert full["custom_spells"] == [] and full["research"] == []
    assert full["classes"][0]["study_failed"] == {}

    spell = _custom()
    assert set(spell.model_dump()) == {"id", "class_id", "name", "level", "description", "status"}
    project = ResearchProject(id="0123456789ab", kind="spell", class_id="magic_user",
                              spell_ids=[spell.id], weeks=2, gp=1000)
    assert set(project.model_dump()) == {"id", "kind", "class_id", "spell_ids", "weeks", "gp"}

    used = _magic_user(custom_spells=[spell], research=[project],
                       entry={"study_failed": {"magic_user_sleep": 1}})
    back = CharacterSpec.model_validate_json(used.model_dump_json())
    assert back == used
    assert back.model_dump()["classes"][0]["study_failed"] == {"magic_user_sleep": 1}


def test_existing_shapes_gain_no_keys():
    files = sorted(EXAMPLES.glob("*.json"))
    assert files
    want = set(ClassEntry.model_fields) - {"study_failed"}
    for path in files:
        spec = CharacterSpec.model_validate(json.loads(path.read_text(encoding="utf-8")))
        dump = spec.model_dump(mode="json")
        assert "custom_spells" not in dump and "research" not in dump
        for entry in dump["classes"]:
            assert set(entry) == want


@pytest.mark.parametrize("bad", [
    {"id": "custom_XYZ"}, {"id": "custom_0123456789abc"}, {"name": ""}, {"level": 0},
    {"level": 10}, {"description": ""}, {"description": "x" * 4001}, {"range": "x" * 81},
    {"referee_note": "x" * 2001}, {"status": "pending"}, {"fail_at_or_below": 0},
])
def test_custom_spell_bounds(bad):
    with pytest.raises(ValueError):
        _custom(**bad)


def test_research_project_bounds():
    base = dict(id="0123456789ab", kind="rewrite", class_id="magic_user",
                spell_ids=["a"], weeks=1, gp=1000)
    ResearchProject(**base)
    for bad in ({"spell_ids": []}, {"weeks": 0}, {"gp": 0}, {"id": "nothex"},
                {"kind": "copy"}, {"outcome": "lost"}):
        with pytest.raises(ValueError):
            ResearchProject(**{**base, **bad})


def test_failure_roll_must_be_below_the_die():
    FailureRoll(die=6, fail_at_or_below=5)
    with pytest.raises(ValueError):
        FailureRoll(die=6, fail_at_or_below=6)


def _edit_yaml(path: Path, change) -> None:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(doc)
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _break(root: Path, bad: str) -> str:
    """Break the copied pack as ``bad`` says; return the error it should raise."""
    game = root / "game.yaml"
    if bad == "a pack spell id custom_x":
        _edit_yaml(root / "spells" / "fx_spells.yaml",
                   lambda d: d.append({**d[0], "id": "custom_x"}))
        return "player-written"
    if bad == "an unknown blank_book_item":
        _edit_yaml(game, lambda d: d["research"]["rewrite"].update(blank_book_item="fx_nothing"))
        return "blank_book_item"
    if bad == "research on a class with no spell lists":
        _edit_yaml(root / "classes" / "fx_warden.yaml", lambda d: d.update(research={"page": "x"}))
        return "needs spell_lists"
    if bad == "requires_rule: no_such_rule":
        _edit_yaml(game, lambda d: d["spell_books"]["study"].update(requires_rule="no_such_rule"))
        return "requires_rule"
    if bad == "check ability_check without ability_check":
        _edit_yaml(game, lambda d: d.pop("ability_check"))
        return "no ability_check"
    if bad == "fail_at_or_below equal to the die":
        _edit_yaml(game, lambda d: d["research"]["failure"].update(fail_at_or_below=6))
        return "less than the die"
    raise AssertionError(bad)  # pragma: no cover


@pytest.mark.parametrize("bad", ["a pack spell id custom_x", "an unknown blank_book_item",
    "research on a class with no spell lists", "requires_rule: no_such_rule",
    "check ability_check without ability_check", "fail_at_or_below equal to the die"])
def test_loader_refuses_bad_research_data(tmp_path, bad):
    root = tmp_path / TWIN_ID
    shutil.copytree(FIXTURE_PACK, root)
    GameData.load(root)                     # the unedited copy loads
    match = _break(root, bad)
    with pytest.raises(ValueError, match=match):
        GameData.load(root)


def test_requires_rule_must_be_a_bool_ruleset_field(tmp_path):
    root = tmp_path / TWIN_ID
    shutil.copytree(FIXTURE_PACK, root)
    _edit_yaml(root / "game.yaml",
               lambda d: d["spell_books"]["study"].update(requires_rule="dominant_material"))
    with pytest.raises(ValueError, match="requires_rule"):
        GameData.load(root)
