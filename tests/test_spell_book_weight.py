"""A spell book weighs the game's ``spell_books.weight_cn`` under weight
encumbrance (Phase 3a review I2).

Rule: Dolmenwood's "Spell book (blank)" weighs 50 coins (DPB p116, the
equipment table). A magician's starting book, a book scribed through /acquire
and a book written by research or a mentor are all ``SpellSource``s of kind
``spellbook``, not that item, so the book's weight comes from the game profile.
OSE lists no spell-book weight (0), so OSE weight is unchanged."""
import pytest

from aose.data.loader import GameData
from aose.engine import spell_sources as ss
from aose.engine.encumbrance import carried_weight_cn
from aose.engine.shop import new_container_instance
from aose.engine.storage import location_load_cn, move_spell_source
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.models.storage import StorageLocation
from aose.paths import game_dir

CARRIED = StorageLocation(kind="carried")
ABILITIES = {"STR": 12, "INT": 15, "WIS": 11, "DEX": 12, "CON": 12, "CHA": 10}


@pytest.fixture(scope="module")
def dw():
    return GameData.load(game_dir("dolmenwood"))


@pytest.fixture(scope="module")
def ose():
    return GameData.load(game_dir("ose"))


def magician(game: str, class_id: str, encumbrance: str = "detailed") -> CharacterSpec:
    return CharacterSpec(name="Quill", abilities=dict(ABILITIES), race_id="human",
                         classes=[ClassEntry(class_id=class_id, hp_rolls=[4])], alignment="neutral",
                         ruleset=RuleSet(game=game, encumbrance=encumbrance))


def test_the_profiles_spell_out_the_weight(dw, ose):
    assert dw.game.spell_books.weight_cn == 50          # DPB p116
    assert ose.game.spell_books.weight_cn == 0


def test_a_carried_dolmenwood_book_weighs_50(dw):
    spec = magician("dolmenwood", "magician")
    before = carried_weight_cn(spec, dw)
    spec.spell_sources.append(ss.starting_book_source(dw.classes["magician"], 0, dw))
    assert spec.spell_sources[0].location == CARRIED
    assert carried_weight_cn(spec, dw) == before + 50


def test_a_book_in_a_carried_backpack_weighs_50(dw):
    spec = magician("dolmenwood", "magician")
    pack = new_container_instance("backpack", dw)
    spec.containers.append(pack)
    empty = carried_weight_cn(spec, dw)
    book = ss.new_spell_source("spellbook", "arcane", ["ingratiate"], dw, "Scribed")
    spec.spell_sources.append(book)                       # as /acquire lands it
    move_spell_source(spec, book.instance_id,
                      StorageLocation(kind="container", id=pack.instance_id), dw)
    inside = StorageLocation(kind="container", id=pack.instance_id)
    assert location_load_cn(spec, inside, dw) == 50
    assert carried_weight_cn(spec, dw) == empty + 50


def test_a_research_book_replaces_the_blank_it_used(dw):
    """Writing a book consumes a blank book (50 coins, DPB p116) and adds a
    spell book: the character weighs the same before and after."""
    from aose.engine.storage import add_item
    spec = magician("dolmenwood", "magician")
    add_item(spec, "spell_book_blank", 1, CARRIED, dw)
    [blank] = spec.items
    with_blank = carried_weight_cn(spec, dw)
    ss.write_into_book(spec, dw, "ingratiate", blank, name="Notes", language="woldish")
    assert [s.kind for s in spec.spell_sources] == ["spellbook"]
    assert carried_weight_cn(spec, dw) == with_blank


def test_a_scroll_still_weighs_1(dw):
    spec = magician("dolmenwood", "magician")
    spec.spell_sources.append(ss.new_spell_source("scroll", "arcane", ["ingratiate"], dw))
    assert carried_weight_cn(spec, dw) == 1


def test_an_ose_spell_book_still_weighs_nothing(ose):
    spec = magician("ose", "magic_user")
    before = carried_weight_cn(spec, ose)
    spec.spell_sources.append(ss.new_spell_source("spellbook", "arcane", ["magic_user_sleep"], ose))
    assert carried_weight_cn(spec, ose) == before


def test_a_book_scribed_through_acquire_weighs_50(dw):
    from aose.engine.acquire import apply
    from aose.models import AcquisitionLine
    spec = magician("dolmenwood", "magician")
    before = carried_weight_cn(spec, dw)
    apply(spec, AcquisitionLine(kind="spell_source", source_kind="spellbook",
                                spell_ids=["ingratiate"], name="Tome", language="woldish"), dw)
    assert carried_weight_cn(spec, dw) == before + 50


def test_the_wizard_magician_weighs_50_more_with_its_book(tmp_path):
    """The review's repro: a human magician made in the wizard under the
    default weight encumbrance, kit applied, weighs 50 coins more with its
    starting book than without."""
    from aose.characters import load_character
    from tests.test_wizard_starting_book import _app_client, _kit_magician, post
    client = _app_client(tmp_path)
    d = _kit_magician(client, tmp_path, encumbrance=None)
    post(client, d, "equipment")
    r = post(client, d, "finalize")
    spec = load_character(r.headers["location"].rstrip("/").split("/")[-1], tmp_path / "characters")
    data = client.app.state.games.get("dolmenwood")
    assert spec.ruleset.encumbrance == "detailed"
    assert [s.name for s in spec.spell_sources] == ["Charms of the Fey Court"]
    with_book = carried_weight_cn(spec, data)
    assert with_book - carried_weight_cn(spec.model_copy(update={"spell_sources": []}), data) == 50
