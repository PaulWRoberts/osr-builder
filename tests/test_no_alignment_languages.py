"""No alignment languages (PB p23): the optional rule drops alignment tongues.
Alignment itself stays; only its secret language goes."""

import pytest

from aose.data.loader import GameData
from aose.engine import spell_sources as ss
from aose.engine.languages import (
    LanguageError, known_languages, tongue_alignment, validate_languages,
)
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.sheet.view import build_sheet
from aose.web.wizard import _languages_context
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
ABILITIES = {"STR": 10, "INT": 16, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}
DROPPED = RuleSet(no_alignment_languages=True)


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def _spec(ruleset):
    return CharacterSpec(name="Mute", abilities=ABILITIES, race_id="human",
                         classes=[ClassEntry(class_id="fighter")], alignment="law",
                         languages=["dragon"], ruleset=ruleset)


def test_tongue_alignment():
    assert tongue_alignment("law", RuleSet()) == "law"
    assert tongue_alignment("law", DROPPED) is None


def test_known_languages_without_alignment(data):
    human = data.races["human"]
    known = known_languages(["dragon"], human, None, data.languages)
    assert "Lawful" not in known and "Neutral" not in known and "Chaotic" not in known
    assert "dragon" in known


def test_validate_without_alignment_still_rejects_alignment_tongue(data):
    human = data.races["human"]
    validate_languages(["Dragon"], human, None, 13, data.languages)
    with pytest.raises(LanguageError):
        validate_languages(["Lawful"], human, None, 18, data.languages)


def test_sheet_drops_alignment_tongue(data):
    assert "Lawful" in build_sheet(_spec(RuleSet()), data).languages
    sheet = build_sheet(_spec(DROPPED), data)
    assert "Lawful" not in sheet.languages
    assert sheet.alignment == "Lawful"            # alignment itself stays
    assert "Common" in sheet.languages and "Dragon" in sheet.languages


def test_known_languages_for_scrolls(data):
    assert "lawful" in ss.character_languages(_spec(RuleSet()), data)
    assert "lawful" not in ss.character_languages(_spec(DROPPED), data)


def _draft(ruleset):
    return {"race_id": "human", "class_ids": ["fighter"], "abilities": ABILITIES,
            "alignment": "chaos", "ruleset": ruleset.model_dump()}


def test_wizard_identity_hides_alignment_tongue(data):
    assert _languages_context(_draft(RuleSet()), data)["alignment_language"] == "Chaotic"
    assert _languages_context(_draft(DROPPED), data)["alignment_language"] is None
