"""Dolmenwood's holy spells (two games, Phase 3a Task 5). Rules: the
Dolmenwood Player's Book (DPB) p100-111."""
import pytest

from aose.data.games import Games
from aose.paths import DATA_ROOT


@pytest.fixture(scope="module")
def dw():
    return Games.load(DATA_ROOT).get("dolmenwood")


def test_holy_rank_counts(dw):
    assert [sum(1 for s in dw.spells.values() if "holy" in s.spell_lists and s.level == r) for r in range(1, 6)] == [8, 8, 6, 6, 6]


def test_rank_1_holy_spells(dw):
    names = {s.name for s in dw.spells.values() if "holy" in s.spell_lists and s.level == 1}
    assert names == {"Detect Evil", "Detect Magic", "Frost Ward", "Lesser Healing", "Light",
                     "Mantle of Protection", "Purify Food and Drink", "Rally"}


def test_holy_spells_name_their_prayer_and_saint(dw):  # Call 8
    light = dw.spells["light"]
    # The book's wording (spec section 9): the printed prayer name first, the
    # saint's miracle last.
    assert light.description.startswith("**Prayer name:** St Foggarty’s Benediction\n\n")
    assert "**The miracle of St Foggarty" in light.description
    assert all(s.description.startswith("**Prayer name:** ") and "**The miracle of " in s.description
               for s in dw.spells.values() if "holy" in s.spell_lists)


def test_no_spell_is_on_both_lists(dw):  # DPB p79, p101: the _holy suffix never fires
    assert not any({"arcane", "holy"} <= set(s.spell_lists) for s in dw.spells.values())
    assert not any(s.id.endswith("_holy") for s in dw.spells.values())
