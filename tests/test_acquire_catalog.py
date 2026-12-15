"""Shared acquisition catalog builder and the sheet/wizard/award contexts."""

import pytest

from aose.data.loader import GameData
from aose.engine.acquire import (
    AcquisitionContext, award_context, catalog, sheet_context, wizard_context,
)
from aose.models import CharacterSpec, ClassEntry, RuleSet
from tests.content_helpers import sources_except
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))


@pytest.fixture
def data():
    return DATA


@pytest.fixture
def spec():
    return CharacterSpec(
        name="T",
        abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 13},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
    )


def _rows(cat):
    return [i for c in cat.shop for i in c.items]


def test_wizard_catalog_has_no_magic_but_has_companions(data):
    cat = catalog(data, wizard_context(RuleSet(), ["fighter"], data))
    ids = {i.id for c in cat.shop for i in c.items}
    assert not any(data.items[i].magic for i in ids)
    assert "mule" in ids and cat.enchant == [] and cat.tabs == ["shop"] and cat.modes == ["buy"]
    assert cat.scribe is None and cat.treasure is False


def test_award_catalog_has_magic_and_enchant_but_no_companions(data):
    cat = catalog(data, award_context(RuleSet(), data))
    ids = {i.id for c in cat.shop for i in c.items}
    assert "mule" not in ids and any(data.items[i].magic for i in ids)
    assert cat.enchant and cat.scribe is not None and cat.treasure and cat.modes == ["add"]


def test_sheet_catalog_offers_buy_and_add(data, spec):
    cat = catalog(data, sheet_context(spec, data))
    assert cat.modes == ["buy", "add"]
    assert cat.tabs == ["shop", "enchant", "scribe", "treasure"]
    assert "mule" in {i.id for i in _rows(cat)}


def test_shop_rows_carry_default_count(data):
    cat = catalog(data, award_context(RuleSet(), data))
    arrow = next(i for c in cat.shop for i in c.items if i.id == "arrow")
    assert arrow.default_count == 20


def test_enchant_bases_carry_default_count(data):
    cat = catalog(data, award_context(RuleSet(), data))
    plus1 = next(e for e in cat.enchant if e.id == "arrows_plus_1")
    assert next(b for b in plus1.bases if b.id == "arrow").default_count == 20


def test_sheet_class_allowance_flags_rows_but_award_does_not(data, spec):
    sheet_rows = {i.id: i for i in _rows(catalog(data, sheet_context(spec, data)))}
    award_rows = {i.id: i for i in _rows(catalog(data, award_context(RuleSet(), data)))}
    # A fighter's own class may use any weapon; a magic-user may not use a sword.
    mu = spec.model_copy(update={"classes": [ClassEntry(class_id="magic_user", level=1, hp_rolls=[4])]})
    mu_rows = {i.id: i for i in _rows(catalog(data, sheet_context(mu, data)))}
    assert sheet_rows["sword"].class_allowed is True
    assert mu_rows["sword"].class_allowed is False
    assert award_rows["sword"].class_allowed is True


def test_wizard_context_uses_class_allowance(data):
    ctx = wizard_context(RuleSet(), ["magic_user"], data)
    assert isinstance(ctx, AcquisitionContext)
    rows = {i.id: i for i in _rows(catalog(data, ctx))}
    assert rows["sword"].class_allowed is False


def test_shop_rows_say_how_a_line_of_them_lands(data):
    # stackable: one stack of ``count``; otherwise ``count`` separate instances.
    # identifiable: may arrive unidentified (magic, but not a container).
    rows = {i.id: i for i in _rows(catalog(data, award_context(RuleSet(), data)))}
    assert rows["arrow"].stackable and not rows["arrow"].identifiable
    assert rows["torch"].stackable
    assert not rows["sword"].stackable and not rows["sword"].identifiable
    assert not rows["backpack"].stackable                      # a container instance each
    assert not rows["ring_protection_plus_1"].stackable and rows["ring_protection_plus_1"].identifiable
    assert not rows["wand_cold"].stackable and rows["wand_cold"].identifiable  # charged instance
    assert rows["crystal_ball"].identifiable
    assert not rows["bag_of_holding"].identifiable and not rows["bag_of_holding"].stackable


def test_disabled_sources_drop_out_of_every_tab(data):
    src = "ose_demonic_grimoire"
    assert any(e.source == src for e in data.enchantments.values())
    assert any(i.source == src and i.magic for i in data.items.values())
    rules = RuleSet(content_sources=sources_except(src))
    cat = catalog(data, award_context(rules, data))
    assert not any(e.id in data.enchantments and data.enchantments[e.id].source == src
                   for e in cat.enchant)
    assert not any(i.source == src and i.magic
                   for i in (data.items[r.id] for r in _rows(cat)))


def test_enchant_tab_drops_kindred_barred_bases(data, spec):
    """A58: a halfling fighter can't use a longbow, so neither the shop nor the
    enchant tab offers one as a base (2a fix wave, M6); a human's does."""
    human = catalog(data, sheet_context(spec, data))
    halfling = catalog(data, sheet_context(spec.model_copy(update={"race_id": "halfling"}), data))
    def bases(cat):
        return {b.id for e in cat.enchant for b in e.bases}
    assert "long_bow" in bases(human)
    assert "long_bow" not in bases(halfling) and "two_handed_sword" not in bases(halfling)
    assert "short_bow" in bases(halfling)
    assert all(e.bases for e in halfling.enchant)


def test_shops_fold_what_a_character_rarely_buys(data, spec):
    """The wizard and the sheet fold the game's rarely bought categories
    (ships, poisons, mounts) and list them last; the referee's picker starts
    with every category folded."""
    rarely = {c.id for c in data.game.shop_categories if c.rarely}
    for context in (wizard_context(RuleSet(), ["magic_user"], data), sheet_context(spec, data)):
        cat = catalog(data, context)
        shown = [c.id for c in cat.shop]
        assert set(cat.folded) == rarely & set(shown)
        assert {"vehicles", "animals", "ship_weaponry"} <= set(cat.folded)
        assert not {"adventuring_gear", "weapons", "armor", "ammunition"} & set(cat.folded)
        # the rarely bought come after every everyday category
        assert shown[-len(cat.folded):] == [c for c in shown if c in cat.folded]
        # still offered, only folded: a galley can be bought once its category opens
        assert any(i.id for c in cat.shop if c.id == "vehicles" for i in c.items)
    award = catalog(data, award_context(RuleSet(), data))
    assert set(award.folded) == {c.id for c in award.shop}


def test_shop_categories_come_in_the_pack_order_with_its_labels(data, spec):
    cat = catalog(data, sheet_context(spec, data))
    assert [c.id for c in cat.shop][:4] == ["weapons", "armor", "ammunition", "adventuring_gear"]
    names = {c.id: c.name for c in cat.shop}
    assert names["armor"] == "Armour"
    assert names["magic_rods_staves_wands"] == "Rods, staves and wands"


def test_shop_categories_name_real_categories_in_every_game():
    """A typo in a game's list would silently fold or label nothing, and a
    category the list misses would come last with a made-up name."""
    for game_id in ("ose", "dolmenwood"):
        pack = GameData.load(game_dir(game_id))
        cats = {item.category for item in pack.items.values()}
        listed = [c.id for c in pack.game.shop_categories]
        assert set(listed) == cats, game_id
        assert len(listed) == len(set(listed)), game_id


def test_dolmenwood_offers_no_empty_enchant_tab():
    pack = GameData.load(game_dir("dolmenwood"))
    cat = catalog(pack, award_context(RuleSet(game="dolmenwood"), pack))
    assert "enchant" not in cat.tabs and cat.enchant == []
