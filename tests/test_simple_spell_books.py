"""Simple spell books (DPB p78): one book holds every spell the caster has
learned, and all new spells learned are copied into it. Off, a Dolmenwood
book holds three spells (spell_books.capacity)."""
import random

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.games import Games, pinned_spec
from aose.engine import spell_sources as ss
from aose.engine import spells as spell_engine
from aose.engine.spell_sources import (SpellSourceError, book_capacity, book_target,
                                       check_book_room, the_book, write_into_book)
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR

GAMES = Games.load(DATA_ROOT)
ABILITIES = {"STR": 10, "INT": 13, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}


@pytest.fixture(scope="module")
def dw():
    return GAMES.get("dolmenwood")


@pytest.fixture
def client_dw(tmp_path):
    app = create_app(games=GAMES, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters_dir = tmp_path / "characters"
    return c


def dw_magician_with_premade_book(simple_spell_books=False):
    dw = GAMES.get("dolmenwood")
    cls = dw.classes["magician"]
    book = ss.starting_book_source(cls, 0, dw)
    spec = CharacterSpec(
        name="Morwen", race_id="human", alignment="neutral", abilities=dict(ABILITIES),
        race_method="race_and_class",
        classes=[ClassEntry(class_id="magician", level=1, hp_rolls=[4],
                            spellbook=[e.spell_id for e in book.entries])],
        spell_sources=[book],
        ruleset=RuleSet(game="dolmenwood", simple_spell_books=simple_spell_books))
    return pinned_spec(spec, dw)


def fourth_spell(spec, dw):
    """A Rank 1 arcane spell the magician can learn, not in its book."""
    entry, cls = spec.classes[0], dw.classes["magician"]
    return sorted(s.id for s in spell_engine.learnable_spells(entry, cls, dw, spec.ruleset)
                  if s.level == 1)[0]


def learn_from_mentor(spec, dw, spell_id, book):
    cls = dw.classes["magician"]
    target = book_target(spec, dw, book, spell_id)
    spec.classes[0] = spell_engine.learn(spec.classes[0], cls, dw, spec.ruleset, spell_id,
                                         int_score=13)
    write_into_book(spec, dw, spell_id, target)


def test_ruleset_field_and_pins(dw):
    assert "simple_spell_books" not in RuleSet().model_dump()
    assert GAMES.get("ose").game.pinned_rules["simple_spell_books"] is False
    assert "simple_spell_books" not in dw.game.pinned_rules
    row = next(r for g in dw.optional_rules.groups for r in g.rules
               if r.id == "dw_simple_spell_books")
    assert row.setting == "simple_spell_books"


def test_capacity_three_without_the_rule(dw):
    spec = dw_magician_with_premade_book()
    assert book_capacity(dw, spec.ruleset) == 3 and book_capacity(dw) == 3
    with pytest.raises(SpellSourceError):
        check_book_room(3, 1, dw, spec.ruleset)
    on = dw_magician_with_premade_book(simple_spell_books=True)
    assert book_capacity(dw, on.ruleset) is None
    check_book_room(3, 1, dw, on.ruleset)


def test_simple_book_holds_every_learned_spell(dw):        # Review Focus 5
    spec = dw_magician_with_premade_book(simple_spell_books=True)    # 3 spells
    assert len(the_book(spec, dw).entries) == 3
    spell_id = fourth_spell(spec, dw)
    learn_from_mentor(spec, dw, spell_id, book="")
    assert len(the_book(spec, dw).entries) == 4
    assert spell_id in spec.classes[0].spellbook


def test_no_book_to_hand_needs_a_blank_book(dw):
    spec = dw_magician_with_premade_book(simple_spell_books=True)
    spec.spell_sources = []
    with pytest.raises(SpellSourceError, match="no spell book to hand"):
        book_target(spec, dw, "", fourth_spell(spec, dw))


def test_over_capacity_book_survives_rule_off(dw):
    spec = dw_magician_with_premade_book(simple_spell_books=True)
    learn_from_mentor(spec, dw, fourth_spell(spec, dw), book="")
    spec.ruleset = spec.ruleset.model_copy(update={"simple_spell_books": False})
    build_sheet(spec, dw)                                    # no error
    with pytest.raises(SpellSourceError):
        check_book_room(4, 1, dw, spec.ruleset)
    with pytest.raises(SpellSourceError):
        book_target(spec, dw, the_book(spec, dw).instance_id, fourth_spell(spec, dw))


def test_sheet_hides_the_book_choice_under_the_rule(dw):
    assert build_sheet(dw_magician_with_premade_book(simple_spell_books=True), dw
                       ).learn_book_choice is False
    off = build_sheet(dw_magician_with_premade_book(), dw).model_dump()
    assert "learn_book_choice" not in off


def test_learn_route_needs_no_book_under_the_rule(client_dw, dw):
    spec = dw_magician_with_premade_book(simple_spell_books=True)
    spell_id = fourth_spell(spec, dw)
    save_character("morwen", spec, client_dw.characters_dir)
    r = client_dw.post("/character/morwen/spells/learn",
                       data={"class_id": "magician", "spell_id": spell_id})
    assert r.status_code == 303
    saved = load_character("morwen", client_dw.characters_dir)
    assert spell_id in [e.spell_id for e in saved.spell_sources[0].entries]
    assert len(saved.spell_sources) == 1


def test_learn_route_still_needs_a_book_without_the_rule(client_dw, dw):
    spec = dw_magician_with_premade_book()
    save_character("morwen", spec, client_dw.characters_dir)
    r = client_dw.post("/character/morwen/spells/learn",
                       data={"class_id": "magician", "spell_id": fourth_spell(spec, dw)})
    assert r.status_code == 400


def test_studied_spell_is_copied_into_the_book(dw):        # audit 4b-6.2
    spec = dw_magician_with_premade_book(simple_spell_books=True)
    cls = dw.classes["magician"]
    other = ss.starting_book_source(cls, 1, dw)
    spec.spell_sources.append(other)
    spell_id = next(e.spell_id for e in other.entries
                    if e.spell_id not in spec.classes[0].spellbook)
    for seed in range(50):                                  # an INT check: find a success
        trial = spec.model_copy(deep=True)
        if ss.study_spell(trial, dw, 0, other.instance_id, spell_id,
                          rng=random.Random(seed)):
            break
    else:
        pytest.fail("no successful study in 50 seeds")
    assert spell_id in trial.classes[0].spellbook
    assert spell_id in [e.spell_id for e in the_book(trial, dw).entries]
    assert len(the_book(trial, dw).entries) == 4


# ── Phase 4b review M2–M4 ──────────────────────────────────────────────────

def found_book(dw, index=1, language="woldish", instance_id="found"):
    """Another starting book, found: spells the magician doesn't know."""
    book = ss.starting_book_source(dw.classes["magician"], index, dw)
    return book.model_copy(update={"instance_id": instance_id, "language": language})


def with_blank(spec):
    from aose.models import ItemInstance
    spec.items.append(ItemInstance(instance_id="blank", catalog_id="spell_book_blank"))
    return spec


def drawer(spec, dw):
    view = next(c for c in build_sheet(spec, dw).spells if c.class_id == "magician")
    return [t.id for t in view.book_targets]


def test_an_unreadable_found_book_isnt_the_book(client_dw, dw):        # M2
    spec = dw_magician_with_premade_book(simple_spell_books=True)
    own = spec.spell_sources[0]
    spec.spell_sources.insert(0, found_book(dw, language="high_elfish"))   # added first
    assert the_book(spec, dw).instance_id == own.instance_id
    assert drawer(spec, dw) == [own.instance_id]
    spell_id = fourth_spell(spec, dw)
    save_character("morwen", spec, client_dw.characters_dir)
    r = client_dw.post("/character/morwen/spells/learn",
                       data={"class_id": "magician", "spell_id": spell_id})
    assert r.status_code == 303, r.text
    saved = load_character("morwen", client_dw.characters_dir)
    assert spell_id in [e.spell_id for e in saved.spell_sources[1].entries]
    assert spell_id in saved.classes[0].spellbook


def test_an_unreadable_book_alone_leaves_the_blank_book_way_out(client_dw, dw):   # M2
    spec = with_blank(dw_magician_with_premade_book(simple_spell_books=True))
    spec.spell_sources = [found_book(dw, language="high_elfish")]
    assert the_book(spec, dw) is None
    assert drawer(spec, dw) == [ss.NEW_BOOK]
    spell_id = fourth_spell(spec, dw)
    save_character("morwen", spec, client_dw.characters_dir)
    r = client_dw.post("/character/morwen/spells/learn", data={
        "class_id": "magician", "spell_id": spell_id, "book": "new",
        "book_name": "Embers", "language": "woldish"})
    assert r.status_code == 303, r.text
    saved = load_character("morwen", client_dw.characters_dir)
    assert [e.spell_id for e in saved.spell_sources[1].entries] == [spell_id]


def test_a_readable_found_book_isnt_the_book_when_the_own_book_is_stashed(dw):    # M2
    from aose.models import StorageLocation
    spec = with_blank(dw_magician_with_premade_book(simple_spell_books=True))
    spec.spell_sources[0].location = StorageLocation(kind="stashed")
    spec.spell_sources.append(found_book(dw))
    assert the_book(spec, dw) is None
    assert drawer(spec, dw) == [ss.NEW_BOOK]


def test_a_forgotten_spell_can_be_learned_again(client_dw, dw):           # M3
    spec = dw_magician_with_premade_book(simple_spell_books=True)
    spell_id = spec.classes[0].spellbook[0]
    save_character("morwen", spec, client_dw.characters_dir)
    r = client_dw.post("/character/morwen/spells/forget",
                       data={"class_id": "magician", "spell_id": spell_id})
    assert r.status_code == 303, r.text
    assert spell_id not in load_character("morwen", client_dw.characters_dir).classes[0].spellbook
    r = client_dw.post("/character/morwen/spells/learn",
                       data={"class_id": "magician", "spell_id": spell_id})
    assert r.status_code == 303, r.text
    saved = load_character("morwen", client_dw.characters_dir)
    assert spell_id in saved.classes[0].spellbook
    assert [e.spell_id for e in saved.spell_sources[0].entries].count(spell_id) == 1


@pytest.mark.parametrize("forged", ["found", "new"])
def test_a_forged_book_is_refused_under_the_rule(client_dw, dw, forged):  # M4
    spec = with_blank(dw_magician_with_premade_book(simple_spell_books=True))
    spec.spell_sources.append(found_book(dw))
    spell_id = fourth_spell(spec, dw)
    save_character("morwen", spec, client_dw.characters_dir)
    r = client_dw.post("/character/morwen/spells/learn", data={
        "class_id": "magician", "spell_id": spell_id, "book": forged,
        "book_name": "Split", "language": "woldish"})
    assert r.status_code == 400
    assert "one spell book" in r.text
    saved = load_character("morwen", client_dw.characters_dir)
    assert spell_id not in saved.classes[0].spellbook
    assert len(saved.spell_sources) == 2
