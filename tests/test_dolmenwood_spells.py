"""Dolmenwood's spell lists and arcane spells (two games, Phase 3a Tasks 3
and 4). Rules: the Dolmenwood Player's Book (DPB) p78-91."""
import pytest

from aose.data.games import Games
from aose.paths import DATA_ROOT


@pytest.fixture(scope="module")
def dw():
    return Games.load(DATA_ROOT).get("dolmenwood")


def test_arcane_ranks_1_to_3_have_twelve_spells_each(dw):
    assert [sum(1 for s in dw.spells.values() if "arcane" in s.spell_lists and s.level == r) for r in (1, 2, 3)] == [12, 12, 12]


def test_the_magician_starting_book_spells_exist(dw):
    assert {"fairy_servant", "ignite_extinguish", "vapours_of_dream", "floating_disc"} <= set(dw.spells)


def test_dolmenwood_spells_never_reverse(dw):
    assert not any(s.reversible for s in dw.spells.values())


def test_spell_lists(dw):
    assert {(l.id, l.caster_type) for l in dw.spell_lists.values()} == {("arcane", "arcane"), ("holy", "divine")}


def test_rank_1_arcane_ids(dw):  # Task 6's magician books name these
    ids = {s.id for s in dw.spells.values() if "arcane" in s.spell_lists and s.level == 1}
    assert ids == {"crystal_resonance", "decipher", "fairy_servant", "firelight", "floating_disc",
                   "glyph_of_sealing", "ignite_extinguish", "ingratiate", "ioun_shard",
                   "shield_of_force", "vapours_of_dream", "ventriloquism"}


def test_arcane_spells_are_dpb(dw):
    assert {s.source for s in dw.spells.values() if "arcane" in s.spell_lists} == {"dpb"}


def test_arcane_ranks_4_to_6_have_twelve_spells_each(dw):
    assert [sum(1 for s in dw.spells.values() if "arcane" in s.spell_lists and s.level == r) for r in (4, 5, 6)] == [12, 12, 12]
