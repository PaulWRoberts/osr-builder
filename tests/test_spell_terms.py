"""Spell screens speak the game's words (Phase 3a review I1).

The DPB calls spell levels Ranks (p78: "Spell Rank"; the lists run "Rank 1" to
"Rank 6", p79, p101) and the two kinds arcane and holy magic (p78, p100).
``terms.spell_level`` and ``terms.caster_types`` carry them; OSE keeps "1st
circle", "Level 1" and "Arcane"/"Divine"."""
import re

import pytest

from aose.characters.storage import save_character
from aose.data.games import Games, pinned_spec
from aose.engine.detail import spell_card
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.web.book import spell_entry
from tests.test_wizard_starting_book import _app_client

ABILITIES = {"STR": 10, "INT": 10, "WIS": 14, "DEX": 10, "CON": 10, "CHA": 10}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


def test_the_profiles_name_the_kinds_of_magic(games):
    assert games.get("ose").game.terms.caster_types == {"arcane": "Arcane", "divine": "Divine"}
    assert games.get("dolmenwood").game.terms.caster_types == {"arcane": "Arcane", "divine": "Holy"}


def test_spell_cards_label_the_level_in_the_games_word(games):
    ose, dw = games.get("ose"), games.get("dolmenwood")
    assert spell_card(ose.spells["magic_user_sleep"], terms=ose.game.terms).stats[0].label == "Level"
    assert spell_card(dw.spells["ingratiate"], terms=dw.game.terms).stats[0].label == "Rank"
    assert spell_entry(ose.spells["magic_user_sleep"], ose.game.terms)["stats"][0]["label"] == "Level"
    assert spell_entry(dw.spells["ingratiate"], dw.game.terms)["stats"][0]["label"] == "Rank"


def _cleric(client, games, game: str, class_id: str, char_id: str) -> None:
    data = games.get(game)
    spec = pinned_spec(CharacterSpec(
        name="Ambrose", abilities=dict(ABILITIES), race_id="human", alignment="law",
        classes=[ClassEntry(class_id=class_id, level=2, hp_rolls=[4, 3])],
        ruleset=RuleSet(game=game)), data)
    save_character(char_id, spec, client.tmp / "characters")


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


@pytest.fixture
def client(tmp_path):
    return _app_client(tmp_path)


def test_a_dolmenwood_clerics_grimoire_reads_holy_and_rank(client, games):
    _cleric(client, games, "dolmenwood", "cleric", "amb")
    page = _text(client.get("/character/amb").text)              # the SSR'd sheet
    assert "Holy spell slots" in client.get("/character/amb").text
    assert re.search(r"Rank 1 0 of 1 memorised", page), page
    assert "1st circle" not in page and "Divine" not in page
    printed = _text(client.get("/character/amb/print").text)
    assert "Holy spells" in printed and "Rank 1 · 0 of 1 memorised" in printed
    assert "Divine" not in printed and "Level 1 ·" not in printed


def test_an_ose_clerics_grimoire_keeps_divine_and_circle(client, games):
    _cleric(client, games, "ose", "cleric", "ose-amb")
    html = client.get("/character/ose-amb").text
    page = _text(html)
    assert "Divine spell slots" in html
    assert re.search(r"1st circle 0 of 1 memorised", page), page
    printed = _text(client.get("/character/ose-amb/print").text)
    assert "Divine spells" in printed and "Level 1 · 0 of 1 memorised" in printed
