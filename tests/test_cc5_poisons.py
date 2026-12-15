"""Poisons: the Player's Book types (core, not B/X) and Carcass Crawler Issue
5's Expanded Poisons (pp18–19, with the issue's content switch). The issue's
cantrips come with the Cantrips rule, not as content."""

import pytest

from aose.campaigns.content import CampaignContentError, _spell
from aose.data.loader import GameData
from aose.engine.detail import item_card
from aose.engine.shop import shop_categories
from aose.models import Poison, RuleSet
from aose.web.settings_routes import source_adds
from aose.paths import game_dir

DATA_DIR = game_dir("ose")
CC5 = "carcass_crawler_5"


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def _poisons(data):
    return {i.id: i for i in data.items.values() if isinstance(i, Poison)}


def test_all_twenty_expanded_poisons_are_issue_5(data):
    poisons = {k: p for k, p in _poisons(data).items() if p.source == CC5}
    assert len(poisons) == 20
    assert all(p.source == CC5 and p.category == "poisons" for p in poisons.values())
    by_delivery = {d: sum(p.delivery == d for p in poisons.values())
                   for d in ("bloodstream", "ingested")}
    assert by_delivery == {"bloodstream": 10, "ingested": 10}


PB_TYPES = {("bloodstream", t) for t in ("I", "II", "III", "IV")} | {
    ("ingested", t) for t in ("I", "II", "III", "IV", "V")}


def test_named_poisons_cover_every_player_book_type(data):
    named = {(p.delivery, p.core_type) for p in _poisons(data).values()
             if p.core_type and p.source == CC5}
    assert named == PB_TYPES


def test_player_book_poisons_are_core_but_not_bx(data):
    core = {(p.delivery, p.core_type): p for p in _poisons(data).values()
            if p.source == "ose_core"}
    assert set(core) == PB_TYPES
    assert not any(p.bx for p in core.values())
    assert core[("ingested", "V")].effect_on_fail == "Death"
    ids = lambda rs: {i.id for c in shop_categories(data, rs) for i in c.items}
    assert "poison_ingested_v" in ids(RuleSet())
    assert "poison_ingested_v" not in ids(RuleSet(core_content="bx"))


def test_named_poisons_match_the_type_they_name(data):
    core = {(p.delivery, p.core_type): p for p in _poisons(data).values()
            if p.source == "ose_core"}
    fields = ("cost_gp", "save_modifier", "detection_chance", "onset",
              "effect_on_fail", "effect_on_save")
    for p in _poisons(data).values():
        if p.source == CC5 and p.core_type:
            base = core[(p.delivery, p.core_type)]
            assert [getattr(p, f) for f in fields] == [getattr(base, f) for f in fields], p.id


def test_poison_table_values(data):
    cyan = data.items["poison_cyan_solvent"]
    assert (cyan.cost_gp, cyan.save_modifier, cyan.detection_chance, cyan.onset,
            cyan.effect_on_fail, cyan.effect_on_save) == (
        2500, None, 5, "Instant", "Death", "15hp damage")
    gorgon = data.items["poison_gorgons_tears"]
    assert (gorgon.save_modifier, gorgon.onset, gorgon.effect_on_fail) == (
        2, "1d4 turns", "Petrification")


def test_poisons_are_in_the_shop_only_with_issue_5_on(data):
    def ids(rs):
        return {i.id for c in shop_categories(data, rs) for i in c.items}
    assert "poison_banegel" not in ids(RuleSet())
    assert "poison_banegel" in ids(RuleSet(content_sources=[CC5]))


def test_poison_detail_card(data):
    card = item_card(data.items["poison_blackblade"])
    stats = {s.label: s.value for s in card.stats}
    assert stats["Type"] == "Bloodstream poison (type III)"
    assert stats["Save modifier"] == "+4"
    assert stats["Detection"] == "40%"
    assert stats["Save fails"] == "35hp damage"
    assert item_card(data.items["poison_cyan_solvent"]).stats[1].value == "—"


def test_issue_5_content_counts_poisons_not_cantrips(data):
    adds = source_adds(data, CC5)
    assert "20 items" in adds
    assert "spell" not in adds


def test_cantrips_belong_to_their_rule(data):
    cantrips = [s for s in data.spells.values() if s.source == CC5]
    assert {s.rule for s in cantrips} == {"cantrips", "read_magic_cantrip"}
    assert data.spells["read_magic_cantrip"].rule == "read_magic_cantrip"


def test_campaign_admits_cantrips_by_rule_not_by_content(data):
    content_only = RuleSet(content_sources=[CC5])
    with pytest.raises(CampaignContentError):
        _spell("cantrip_spark", content_only, data)
    assert _spell("cantrip_spark", RuleSet(cantrips=True), data).id == "cantrip_spark"
