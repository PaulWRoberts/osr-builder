"""The Dolmenwood magician and bard, imported from the Dolmenwood Player's
Book (magician book pp72-73, bard pp58-59; plan 3a Task 6). Spot values are
checked against the book."""
import pytest

from aose.data.games import Games
from aose.engine.innate import innate_abilities
from aose.engine.proficiency import allowed_weapon_ids
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT


@pytest.fixture(scope="module")
def dw():
    return Games.load(DATA_ROOT).get("dolmenwood")


def test_magician_slots(dw):
    p = dw.classes["magician"].progression
    assert (p[1].spell_slots, p[5].spell_slots) == ({1: 1}, {1: 2, 2: 2, 3: 1})
    assert p[15].spell_slots == {1: 5, 2: 4, 3: 4, 4: 3, 5: 3, 6: 3}


def test_magician_starting_books(dw):
    books = dw.classes["magician"].starting_spell_books
    assert books.language == "woldish" and len(books.books) == 6
    assert [b.name for b in books.books][:2] == ["Charms of the Fey Court", "Hogbrand's Incandescence"]
    assert books.books[1].spell_ids == ["firelight", "ignite_extinguish", "shield_of_force"]
    assert books.books[5].spell_ids == ["crystal_resonance", "floating_disc", "vapours_of_dream"]


def test_magician_detect_magic(dw):
    t = dw.classes["magician"].skills.targets
    assert [t[lv]["detect_magic"] for lv in (1, 3, 6, 9)] == [6, 5, 4, 3]


def test_magician_weapon_list_is_closed(dw):
    allow = allowed_weapon_ids([dw.classes["magician"]], dw, RuleSet(game="dolmenwood"))
    assert allow.allows(dw.items["staff"]) and allow.allows(dw.items["dagger"])
    assert not allow.allows(dw.items["longsword"])


def test_bard_skills_and_expertise(dw):
    s = dw.classes["bard"].skills
    assert s.targets[1] == {"decipher_document": 6, "legerdemain": 6, "listen": 5, "monster_lore": 5}
    assert s.targets[15] == {"decipher_document": 2, "legerdemain": 2, "listen": 2, "monster_lore": 2}
    assert (s.expertise.start, s.expertise.per_level, s.expertise.requires_rule) == (2, 1, "skill_expertise")


def test_bard_enchantment_scales_with_level(dw):
    feat = next(f for f in dw.classes["bard"].features if f.id == "enchantment")
    assert feat.daily_uses.scales_with_level
    spec = CharacterSpec(name="Lark", race_id="human", alignment="neutral",
                         abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 13, "CON": 10, "CHA": 13},
                         ruleset=RuleSet(game="dolmenwood"),
                         classes=[ClassEntry(class_id="bard", level=5)])
    uses = {a.id: a.max_uses for a in innate_abilities(spec, dw)}
    assert uses["enchantment"] == 5
