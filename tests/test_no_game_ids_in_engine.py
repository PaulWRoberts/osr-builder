"""The engine and sheet code never name a game: behaviour differs by data
(the game pack's profile and pinned rules), not by game id."""
import ast
import typing

import pytest

from aose.models.game import GameId
from aose.paths import DATA_ROOT, PROJECT_ROOT

GAME_IDS = set(typing.get_args(GameId))
# Dolmenwood's kindreds and classes (DPB p16) that no OSE file uses, so the
# guard bites before their packs' YAML lands; the packs' own ids join them.
DOLMENWOOD_NAMES = {"breggle", "grimalkin", "mossling", "woodgrue",
                    "enchanter", "friar", "hunter", "magician"}


def _pack_dirs(root):
    """Every game pack folder (one holding a ``game.yaml``) under ``root``."""
    return sorted(p for p in root.iterdir() if (p / "game.yaml").is_file())


def _packs():
    from aose.data.loader import GameData
    from tests.twin import FIXTURE_PACK
    return [GameData.load(d) for d in _pack_dirs(DATA_ROOT)] + [GameData.load(FIXTURE_PACK)]


def test_engine_and_sheet_name_no_game():
    offenders = []
    for folder in ("engine", "sheet"):
        for path in sorted((PROJECT_ROOT / "aose" / folder).glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                        and node.value in GAME_IDS):
                    offenders.append(f"{path.name}:{node.lineno} {node.value!r}")
    assert not offenders, offenders


def test_engine_and_sheet_name_no_core_source():
    """A pack's core source is data too (``GameProfile.core_source``)."""
    core_ids = {data.game.core_source for data in _packs()}
    assert {"ose_core", "dpb", "fx_core"} <= core_ids
    offenders = []
    for folder in ("engine", "sheet"):
        for path in sorted((PROJECT_ROOT / "aose" / folder).glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                        and node.value in core_ids):
                    offenders.append(f"{path.name}:{node.lineno} {node.value!r}")
    assert not offenders, offenders


def _skill_ids(data):
    ids = {s.id for s in data.game.skills.general}
    ids |= {s.id for c in data.classes.values() if c.skills for s in c.skills.skills}
    # and every printed skills table's columns (PB p66)
    return ids | {s.id for c in data.classes.values() if c.skill_table for s in c.skill_table.skills}


def _names(node) -> set[str]:
    """Every name ``node`` spells: a string constant (and its last
    ``:``-part, so ``"skill:<id>"`` counts), an attribute, a keyword
    argument, a parameter, or a bare name."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value, node.value.rpartition(":")[2]}
    name = (node.attr if isinstance(node, ast.Attribute)
            else node.arg if isinstance(node, (ast.keyword, ast.arg))
            else node.id if isinstance(node, ast.Name) else None)
    return {name} if name else set()


def _offenders(source: str, forbidden: set[str], label: str = "") -> list[str]:
    return [f"{label}:{getattr(node, 'lineno', '?')} {name!r}"
            for node in ast.walk(ast.parse(source)) for name in sorted(_names(node) & forbidden)]


def test_engine_and_sheet_name_no_skill_and_not_the_cc1_rule():
    """No skill id (as a string, a ``skill:<id>`` target, an attribute, a
    keyword, a parameter or a bare name) and not the CC1 rule's name: skills
    are pack data. A pack's skill id must not equal an engine name; if one
    trips this guard, rename the data id."""
    forbidden = {"d6_thief_skills", "skill_expertise"}
    for data in _packs():
        forbidden |= _skill_ids(data)
    assert {"listen", "search", "survival"} <= forbidden   # Dolmenwood's general skills
    offenders = []
    for folder in ("engine", "sheet"):
        for path in sorted((PROJECT_ROOT / "aose" / folder).glob("*.py")):
            offenders += _offenders(path.read_text(encoding="utf-8"), forbidden, path.name)
    assert not offenders, offenders


def test_engine_and_sheet_name_no_kindred_or_class():
    """No race or class id another game has and OSE doesn't (breggle,
    hunter, ...): kindred and class behaviour is data (GrantedModifier,
    features), never a branch on an id."""
    from aose.data.loader import GameData
    from aose.paths import game_dir
    ose = GameData.load(game_dir("ose"))
    ose_ids = set(ose.races) | set(ose.classes)
    others = set(DOLMENWOOD_NAMES)
    for folder in _pack_dirs(DATA_ROOT):
        if folder.name != "ose":
            data = GameData.load(folder)
            others |= set(data.races) | set(data.classes)
    forbidden = others - ose_ids
    assert {"breggle", "hunter"} <= forbidden
    offenders = []
    for folder in ("engine", "sheet"):
        for path in sorted((PROJECT_ROOT / "aose" / folder).glob("*.py")):
            offenders += _offenders(path.read_text(encoding="utf-8"), forbidden, path.name)
    assert not offenders, offenders


@pytest.mark.parametrize("snippet", [
    '"hear_noise"', "spec.ruleset.d6_thief_skills", 'getattr(rs, "d6_thief_skills")',
    'm.target == "skill:hear_noise"', "RuleSet(d6_thief_skills=True)", "d6_thief_skills = True",
    "def f(hear_noise): pass", "lambda open_locks: 0"])
def test_the_guard_catches_every_way_of_naming_a_skill(snippet):  # 1c review M2
    assert _offenders(snippet, {"hear_noise", "open_locks", "d6_thief_skills"})


@pytest.mark.parametrize("snippet", [
    'f"skill:{skill_id}"', "skill.name", '"skill:" + row.id', "def f(skill_id, *, points=0): pass",
    '"Hear noise"', '"note: hear noise"'])
def test_the_guard_passes_data_driven_code(snippet):  # few false positives
    assert not _offenders(snippet, {"hear_noise", "open_locks", "d6_thief_skills"})


def test_engine_sheet_and_loader_name_no_choice_table():
    """No shared choice table id (glamours, runes, knacks): a group reaches its
    table through ``options_from`` data. Option ids aren't guarded: some are
    ordinary words in the engine."""
    forbidden = set()
    for data in _packs():
        forbidden |= set(data.choice_tables)
    assert "fx_charms" in forbidden
    paths = [PROJECT_ROOT / "aose" / "data" / "loader.py"]
    for folder in ("engine", "sheet"):
        paths += sorted((PROJECT_ROOT / "aose" / folder).glob("*.py"))
    offenders = []
    for path in paths:
        offenders += _offenders(path.read_text(encoding="utf-8"), forbidden, path.name)
    assert not offenders, offenders
