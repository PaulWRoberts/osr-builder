"""Grimoires — Carcass Crawler Issue 4 p21. Premade arcane spell books with an
author: listed in the shop under "Scrolls and Grimoires" with the issue's
content switch, landing as a named spell book (SpellSource) when acquired."""

import pytest

from aose.campaigns.content import CampaignContentError, _facts
from aose.data.loader import GameData, _validate_grimoires
from aose.engine import acquire, spell_sources
from aose.engine.shop import shop_categories
from aose.models import CharacterSpec, ClassEntry, Grimoire, PartyStash, RuleSet
from aose.models.acquisition import AcquisitionLine
from aose.sheet.view import spell_sources_view
from aose.web.settings_routes import source_adds
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
CC4 = "carcass_crawler_4"
FROG = "grimoire_book_of_the_hideous_frog"


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def _grimoires(data):
    return {i.id: i for i in data.items.values() if isinstance(i, Grimoire)}


def _rules(on=True):
    return RuleSet(content_sources=[CC4] if on else [])


def _spec(rules=None, **kw):
    return CharacterSpec(name="Mage", race_id="human", alignment="neutral",
                         abilities={"STR": 10, "INT": 16, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
                         classes=[ClassEntry(class_id="magic_user", level=1)],
                         ruleset=rules or _rules(), **kw)


def test_five_grimoires_from_issue_4(data):
    books = _grimoires(data)
    assert set(books) == {
        FROG, "grimoire_conjuration_of_smoke_and_flame",
        "grimoire_song_of_the_hound_and_panther", "grimoire_tome_of_the_careful_crawler",
        "grimoire_tome_of_the_puppeteer"}
    for book in books.values():
        assert book.source == CC4 and book.category == "scrolls" and book.magic
        assert book.author
        assert all(data.spells[sid].spell_lists == ["magic_user"] for sid in book.spell_ids)
    frog = books[FROG]
    assert frog.author == "Neem, Frogmancer"
    assert frog.language == "deepcommon"
    # "Darkness" is the reversed form of light, recorded reversed.
    assert "magic_user_light" in frog.spell_ids
    assert frog.reversed_spell_ids == ["magic_user_light"]
    assert len(books["grimoire_tome_of_the_puppeteer"].spell_ids) == 9


def test_loader_rejects_a_grimoire_with_an_unknown_spell(data):
    bad = _grimoires(data)[FROG].model_copy(update={"spell_ids": ["magic_user_nope"]})
    with pytest.raises(ValueError, match="unknown spell"):
        _validate_grimoires({bad.id: bad}, data.spells, data.languages)
    bad = _grimoires(data)[FROG].model_copy(update={"reversed_spell_ids": ["magic_user_sleep"]})
    with pytest.raises(ValueError, match="not one of its spells"):
        _validate_grimoires({bad.id: bad}, data.spells, data.languages)
    bad = _grimoires(data)[FROG].model_copy(update={"reversed_spell_ids": ["magic_user_web"]})
    with pytest.raises(ValueError, match="no reversed form"):
        _validate_grimoires({bad.id: bad}, data.spells, data.languages)
    bad = _grimoires(data)[FROG].model_copy(update={"language": "klingon"})
    with pytest.raises(ValueError, match="unknown language"):
        _validate_grimoires({bad.id: bad}, data.spells, data.languages)


def test_shop_heading_is_scrolls_and_grimoires(data):
    cats = {c.id: c for c in shop_categories(data, _rules())}
    scrolls = cats["scrolls"]
    assert scrolls.name == "Scrolls and grimoires"
    ids = {i.id for i in scrolls.items}
    assert set(_grimoires(data)) <= ids
    assert "scroll_of_protection_from_undead" in ids
    row = next(i for i in scrolls.items if i.id == FROG)
    stats = {s.label: s.value for s in row.detail.stats}
    assert stats["Author"] == "Neem, Frogmancer"
    assert stats["Language"] == "Deepcommon"
    assert "Ray of Enfeeblement (2)" in stats["Spells"]
    assert stats["Spells"].startswith("Darkness (1)")


def test_grimoires_need_the_issue_switch(data):
    cats = {c.id: c for c in shop_categories(data, _rules(on=False))}
    assert cats["scrolls"].name == "Scrolls and grimoires"
    assert not set(_grimoires(data)) & {i.id for i in cats["scrolls"].items}
    spec = _spec(_rules(on=False))
    ctx = acquire.sheet_context(spec, data)
    with pytest.raises(acquire.AcquisitionDisabled):
        acquire.validate(AcquisitionLine(kind="catalog", catalog_id=FROG), data, ctx, "add")


def test_grimoire_rows_are_single_and_identified(data):
    ctx = acquire.sheet_context(_spec(), data)
    rows = {i.id: i for c in acquire.catalog(data, ctx).shop for i in c.items}
    assert rows[FROG].stackable is False
    assert rows[FROG].identifiable is False
    assert rows[FROG].magic is True


def test_adding_a_grimoire_lands_a_named_spell_book(data):
    spec = _spec()
    line = AcquisitionLine(kind="catalog", catalog_id=FROG)
    acquire.validate(line, data, acquire.sheet_context(spec, data), "add")
    acquire.apply(spec, line, data)
    assert spec.items == [] and spec.magic_items == []
    (src,) = spec.spell_sources
    assert src.kind == "spellbook" and src.caster_type == "arcane"
    assert src.name == "Book of the Hideous Frog"
    assert src.author == "Neem, Frogmancer"
    assert src.language == "deepcommon"
    assert src.catalog_id == FROG
    assert [e.spell_id for e in src.entries] == _grimoires(data)[FROG].spell_ids
    assert [e.spell_id for e in src.entries if e.reversed] == ["magic_user_light"]
    assert src.location.kind == "carried"


def test_a_grimoire_can_go_to_the_party_stash(data):
    stash = PartyStash()
    acquire.apply(stash, AcquisitionLine(kind="catalog", catalog_id=FROG), data)
    assert stash.spell_sources[0].catalog_id == FROG
    assert stash.spell_sources[0].location.kind == "stashed"


def test_sheet_view_shows_author_property_and_language(data):
    spec = _spec(spell_sources=[spell_sources.new_grimoire_source(FROG, data)])
    (view,) = spell_sources_view(spec, data)
    assert view.grimoire is True
    assert view.author == "Neem, Frogmancer"
    assert view.language == "Deepcommon"
    assert "frogs spawn" in view.description
    light = next(e for e in view.entries if e.spell_id == "magic_user_light")
    assert light.reversed and light.name == "Darkness"
    web = next(e for e in view.entries if e.spell_id == "magic_user_web")
    assert not web.reversed and web.name == "Web"
    # A grimoire is unlocked by a week's study, not Read Magic.
    assert view.can_read is False


def test_scribed_spell_book_takes_an_optional_author(data):
    spec = _spec()
    line = AcquisitionLine(kind="spell_source", source_kind="spellbook", caster_type="arcane",
                           list_id="magic_user", spell_ids=["magic_user_sleep"],
                           name="Rival's book", author="  Zanzer  ")
    acquire.validate(line, data, acquire.sheet_context(spec, data), "add")
    acquire.apply(spec, line, data)
    (src,) = spec.spell_sources
    assert src.author == "Zanzer" and src.catalog_id is None
    (view,) = spell_sources_view(spec, data)
    assert view.author == "Zanzer" and view.grimoire is False and view.description == ""
    # Authorless documents stay authorless.
    plain = spell_sources.new_spell_source("scroll", "arcane", ["magic_user_sleep"], data)
    assert plain.author == ""


def test_campaign_admission_gates_a_grimoire_by_its_catalog_entry(data):
    spec = _spec(spell_sources=[spell_sources.new_grimoire_source(FROG, data)])
    assert _facts(spec)["catalog"][FROG] == 1
    from aose.campaigns.content import _catalog
    with pytest.raises(CampaignContentError):
        _catalog(FROG, _rules(on=False), data)
    assert _catalog(FROG, _rules(), data).id == FROG


def test_issue_4_adds_its_grimoires_as_magic_items(data):
    assert "5 magic items" in source_adds(data, CC4)


def test_a_scroll_records_reversed_charges_and_casts_the_right_one(data):
    spec = _spec()
    line = AcquisitionLine(kind="spell_source", source_kind="scroll", caster_type="arcane",
                           spell_ids=["magic_user_light", "magic_user_light", "magic_user_sleep"],
                           reversed=[False, True, False])
    acquire.validate(line, data, acquire.sheet_context(spec, data), "add")
    acquire.apply(spec, line, data)
    (src,) = spec.spell_sources
    assert [(e.spell_id, e.reversed) for e in src.entries] == [
        ("magic_user_light", False), ("magic_user_light", True), ("magic_user_sleep", False)]
    names = [e.name for e in spell_sources_view(spec, data)[0].entries]
    assert names == ["Light", "Darkness", "Sleep"]
    after = spell_sources.cast_from_scroll(spec.spell_sources, src.instance_id,
                                           "magic_user_light", reversed=True)
    assert [(e.spell_id, e.reversed) for e in after[0].entries] == [
        ("magic_user_light", False), ("magic_user_sleep", False)]
    with pytest.raises(spell_sources.SpellSourceError):
        spell_sources.cast_from_scroll(after, src.instance_id, "magic_user_light", reversed=True)


def test_scribed_book_can_record_a_reversed_spell(data):
    src = spell_sources.new_spell_source(
        "spellbook", "arcane", ["magic_user_light", "magic_user_sleep"], data,
        list_id="magic_user", reversed=[True, False])
    assert [e.reversed for e in src.entries] == [True, False]


def test_only_reversible_spells_may_be_reversed(data):
    with pytest.raises(spell_sources.SpellSourceError, match="no reversed form"):
        spell_sources.new_spell_source("scroll", "arcane", ["magic_user_sleep"], data,
                                       reversed=[True])
    with pytest.raises(spell_sources.SpellSourceError, match="one for one"):
        spell_sources.new_spell_source("scroll", "arcane", ["magic_user_light"], data,
                                       reversed=[True, False])


def test_scribe_options_name_the_reversed_form(data):
    from aose.sheet.view import spell_source_add_options
    opts = spell_source_add_options(data, _rules())
    light = next(s for s in opts.arcane_spells if s.id == "magic_user_light")
    assert light.reversible and light.reverse_name == "Darkness"
