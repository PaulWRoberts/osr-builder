"""Spell-book parameters (``GameProfile.spell_books``) and premade starting
books (``CharClass.starting_spell_books``), on the fixture pack's invented
``fx_scribe`` and on OSE's magic-user (DPB p72, p78; OSE PB p132)."""
import random
import shutil

import pytest
import yaml

from aose.data.loader import GameData
from aose.engine.spell_sources import (
    SpellSourceError, book_capacity, check_book_room, new_spell_source,
    roll_starting_book, starting_book_source,
)
from aose.engine.spells import SpellError, learn
from aose.models import ClassEntry, RuleSet
from tests.settings_helpers import ose_data
from tests.twin import FIXTURE_PACK, TWIN_ID


@pytest.fixture(scope="module")
def fx():
    return GameData.load(FIXTURE_PACK)


@pytest.fixture(scope="module")
def ose():
    return ose_data()


def fx_ruleset() -> RuleSet:
    return RuleSet(game=TWIN_ID, **GameData.load(FIXTURE_PACK).game.pinned_rules)


def four_ose_arcane_ids(ose) -> list[str]:
    return sorted(s.id for s in ose.spells.values()
                  if "magic_user" in s.spell_lists and s.level == 1)[:4]


def test_learning_is_uncapped_when_the_profile_says_so(fx):
    cls = fx.classes["fx_scribe"]
    e = ClassEntry(class_id="fx_scribe", level=1)
    for sid in ("fx_spark", "fx_ward", "fx_glimmer", "fx_hush"):
        e = learn(e, cls, fx, fx_ruleset(), sid)
    assert len(e.spellbook) == 4
    with pytest.raises(SpellError):
        learn(e, cls, fx, fx_ruleset(), "fx_bolt")          # Rank 2 not memorisable at Level 1


def test_ose_standard_book_cap_is_unchanged(ose):
    cls = ose.classes["magic_user"]
    e = ClassEntry(class_id="magic_user", level=1)
    e = learn(e, cls, ose, RuleSet(), "magic_user_magic_missile")
    with pytest.raises(SpellError, match="Standard spell-book rules"):
        learn(e, cls, ose, RuleSet(), "magic_user_sleep")


def test_spell_book_capacity(fx, ose):
    with pytest.raises(SpellSourceError, match="at most 3"):
        new_spell_source("spellbook", "arcane", ["fx_spark", "fx_ward", "fx_glimmer", "fx_hush"], fx)
    assert len(new_spell_source("spellbook", "arcane", ["fx_spark", "fx_ward", "fx_glimmer"],
                                fx).entries) == 3
    assert len(new_spell_source("spellbook", "arcane", four_ose_arcane_ids(ose), ose).entries) == 4
    # Scrolls are not books: the capacity doesn't bind them.
    assert len(new_spell_source("scroll", "arcane", ["fx_spark"] * 4, fx).entries) == 4


def test_check_book_room(fx, ose):
    assert (book_capacity(fx), book_capacity(ose)) == (3, None)
    check_book_room(2, 1, fx)
    with pytest.raises(SpellSourceError, match="a spell book holds at most 3 spells"):
        check_book_room(3, 1, fx)
    check_book_room(500, 500, ose)


def test_starting_book_source(fx):
    src = starting_book_source(fx.classes["fx_scribe"], 1, fx)
    assert (src.kind, src.name, [e.spell_id for e in src.entries]) == (
        "spellbook", "Fx Folio", ["fx_hush", "fx_spark", "fx_ward"])
    assert (src.caster_type, src.language) == ("arcane", "fx_common")
    assert src.location.kind == "carried"
    with pytest.raises(SpellSourceError):
        starting_book_source(fx.classes["fx_scribe"], 2, fx)
    with pytest.raises(SpellSourceError):
        starting_book_source(fx.classes["fx_scribe"], -1, fx)
    with pytest.raises(SpellSourceError):
        starting_book_source(fx.classes["fx_warden"], 0, fx)


def test_roll_starting_book_uses_one_die_per_book(fx):
    assert {roll_starting_book(fx.classes["fx_scribe"], random.Random(s)) for s in range(40)} == {0, 1}
    with pytest.raises(SpellSourceError):
        roll_starting_book(fx.classes["fx_warden"])


# ── The loader ──────────────────────────────────────────────────────────────

@pytest.fixture
def tmp_fixture_pack(tmp_path):
    root = tmp_path / TWIN_ID
    shutil.copytree(FIXTURE_PACK, root)
    return root


def _edit_yaml(path, change):
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(doc)
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _first_book(change):
    def edit(doc):
        change(doc["starting_spell_books"]["books"][0]["spell_ids"])
    return edit


# Each bad book, with the edit that makes it and the words its error must carry
# (every error starts with the class id, so matching only that would pass on
# any unrelated class error).
BAD_BOOKS = {
    "a spell off the class's lists": (None,      # set up below: a spell on another list
                                      "is not on the class's spell lists"),
    "a Rank 2 spell": (_first_book(lambda ids: ids.__setitem__(0, "fx_bolt")), "not 1"),
    "four spells": (_first_book(lambda ids: ids.append("fx_hush")), "holds more than 3 spells"),
    "a repeated spell": (_first_book(lambda ids: ids.__setitem__(1, "fx_spark")),
                         "lists a spell twice"),
    "an unknown spell": (_first_book(lambda ids: ids.__setitem__(0, "fx_nowhere")),
                         "names unknown spell 'fx_nowhere'"),
    "an unknown language": (lambda doc: doc["starting_spell_books"].__setitem__("language", "fx_nope"),
                            "unknown language 'fx_nope'"),
}


@pytest.mark.parametrize("bad", list(BAD_BOOKS))
def test_loader_rejects_a_bad_starting_book(tmp_fixture_pack, bad):
    scribe = tmp_fixture_pack / "classes" / "fx_scribe.yaml"
    if bad == "a spell off the class's lists":
        _edit_yaml(tmp_fixture_pack / "spell_lists.yaml",
                   lambda doc: doc.append({"id": "fx_other", "name": "Other",
                                           "caster_type": "arcane", "description": "x"}))
        _edit_yaml(tmp_fixture_pack / "spells" / "fx_spells.yaml",
                   lambda doc: doc.append({"id": "fx_stray", "name": "Stray", "level": 1,
                                           "spell_lists": ["fx_other"], "range": "Self",
                                           "duration": "Instant", "description": "x"}))
        _edit_yaml(scribe, _first_book(lambda ids: ids.__setitem__(0, "fx_stray")))
    else:
        _edit_yaml(scribe, BAD_BOOKS[bad][0])
    with pytest.raises(ValueError) as err:
        GameData.load(tmp_fixture_pack)
    message = str(err.value)
    assert message.startswith("class 'fx_scribe' starting spell books"), message
    assert BAD_BOOKS[bad][1] in message, message


def test_grimoire_over_capacity_is_rejected(tmp_fixture_pack):
    _edit_yaml(tmp_fixture_pack / "equipment" / "items.yaml",
               lambda doc: doc.append({
                   "id": "fx_tome", "name": "Fixture Tome", "item_type": "grimoire", "category": "scrolls",
                   "cost_gp": 0, "weight_cn": 0, "language": "fx_common", "author": "Nobody",
                   "spell_ids": ["fx_spark", "fx_ward", "fx_glimmer", "fx_hush"]}))
    with pytest.raises(ValueError, match="at most 3"):
        GameData.load(tmp_fixture_pack)
