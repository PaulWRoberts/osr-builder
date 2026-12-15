"""Deities and cults: sources, rules, loader validation and the shipped data
(CC4 p10-17, CC6 p10-15, DG p15-63)."""

import pytest

from aose.data.loader import GameData
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def test_carcass_crawler_6_source_exists(data):
    src = data.sources["carcass_crawler_6"]
    assert src.group == "carcass_crawler"
    assert src.short_name == "Issue 6"


# ── Rules and loader validation (Task 2) ─────────────────────────────────────

from aose.models import Spell  # noqa: E402
from aose.models.cult import CULT_RULE_BY_SOURCE, AlternativeSpell, Cult  # noqa: E402
from aose.data.loader import _validate_cults  # noqa: E402
from aose.web.settings_routes import SOURCE_RULES, flatten_rule_fields  # noqa: E402


def test_cult_rules_bound_under_their_sources():
    assert CULT_RULE_BY_SOURCE == {
        "carcass_crawler_4": "cults_carcass_crawler_4",
        "carcass_crawler_6": "cults_carcass_crawler_6",
        "ose_demonic_grimoire": "cults_demonic_grimoire",
    }
    for source, field in CULT_RULE_BY_SOURCE.items():
        assert field in flatten_rule_fields(SOURCE_RULES[source])


def _cult(**over):
    base = dict(
        id="testgod", name="Testgod", epithet="the Tester", source="ose_demonic_grimoire",
        page="DG p1", deity_alignment="chaos", alignments=["chaos"], description="d",
        depiction="d", domain="d", holy_symbol="d", worshippers="w", holy_garb="g",
        prayer="p", strictures="s", cleric_weapons=["dagger"],
        alternative_spells=[AlternativeSpell(spell="testgod_zap", replaces="purify_food_and_water")],
        marks={1: "a", 2: "b", 3: "c", 4: "d", 5: "e"},
    )
    base.update(over)
    return Cult(**base)


def _zap(**over):
    base = dict(id="testgod_zap", name="Zap", level=1, spell_lists=[], cult="testgod",
                source="ose_demonic_grimoire", range="10'", duration="Instant", description="z")
    base.update(over)
    return Spell(**base)


def _check(data, cult, spell):
    spells = {**data.spells, spell.id: spell}
    _validate_cults({**data.cults, cult.id: cult}, spells, data.items)


def test_validate_accepts_good_cult(data):
    _check(data, _cult(), _zap())


def test_loader_rejects_cult_spell_without_cult_tag(data):
    with pytest.raises(ValueError, match="cult"):
        _check(data, _cult(), _zap(cult=None))


def test_loader_rejects_replaces_not_on_cleric_list(data):
    alt = [AlternativeSpell(spell="testgod_zap", replaces="magic_user_magic_missile")]
    with pytest.raises(ValueError, match="cleric"):
        _check(data, _cult(alternative_spells=alt), _zap())


def test_loader_rejects_level_mismatch(data):
    with pytest.raises(ValueError, match="level"):
        _check(data, _cult(), _zap(level=2))


def test_loader_rejects_cult_spell_on_a_list(data):
    with pytest.raises(ValueError, match="list"):
        _check(data, _cult(), _zap(spell_lists=["cleric"]))


def test_loader_rejects_unknown_weapon(data):
    with pytest.raises(ValueError, match="weapon"):
        _check(data, _cult(cleric_weapons=["lightsaber"]), _zap())


def test_marks_must_be_levels_one_to_five():
    with pytest.raises(ValueError):
        _cult(marks={1: "a", 2: "b"})


def test_acolyte_has_no_doctrine(data):
    assert data.classes["cleric"].cult_weapon_restrictions
    assert not data.classes["acolyte"].cult_weapon_restrictions


# ── Shipped cults (Task 3) ───────────────────────────────────────────────────

def test_fifteen_cults_by_source(data):
    by = {}
    for c in data.cults.values():
        by.setdefault(c.source, set()).add(c.id)
    assert by == {
        "carcass_crawler_4": {"austerus", "black_alderman", "klath_karnath", "moumb"},
        "carcass_crawler_6": {"assedh", "barg", "ghredga"},
        "ose_demonic_grimoire": {"avaraz", "bethgor", "drazoggoth", "ghursag",
                                 "infernus", "ooyxblix", "phranax", "sillith"},
    }


def test_demon_lords_chaotic_only(data):
    for c in data.cults.values():
        if c.source == "ose_demonic_grimoire":
            assert c.alignments == ["chaos"] and c.deity_alignment == "chaos", c.id
            assert c.cleric_weapons, c.id
        else:
            assert c.cleric_weapons == [], c.id


def test_worshipper_alignments_as_written(data):
    every = ["law", "neutral", "chaos"]
    expected = {
        "austerus": ["law", "neutral"], "black_alderman": ["law", "neutral"],
        "klath_karnath": ["neutral", "chaos"], "moumb": every,
        "assedh": every, "barg": ["neutral", "chaos"], "ghredga": every,
    }
    for cid, alignments in expected.items():
        assert data.cults[cid].alignments == alignments, cid


def test_avaraz_as_written(data):
    c = data.cults["avaraz"]
    assert c.cleric_weapons == ["dagger", "javelin", "spear", "staff"]
    assert {(a.spell, a.replaces) for a in c.alternative_spells} == {
        ("avaraz_frozen_heart", "purify_food_and_water"),
        ("avaraz_freezing_breath", "cleric_speak_with_animals"),
        ("avaraz_cold_embrace", "growth_of_animal"),
        ("avaraz_ice_storm", "cleric_speak_with_plants"),
    }
    assert c.marks[1] == "Chill skin."
    assert data.spells["avaraz_ice_storm"].level == 4


def test_barg_bury_reversible(data):
    bury = data.spells["barg_bury"]
    assert bury.reversible and bury.reverse_name == "Unearth"


def test_every_cult_has_marks_and_spells(data):
    for c in data.cults.values():
        assert sorted(c.marks) == [1, 2, 3, 4, 5], c.id
        assert len(c.alternative_spells) == 4, c.id
        assert c.prayer and c.strictures and c.holy_garb, c.id


def test_cult_spells_sourced_to_their_book(data):
    for c in data.cults.values():
        for alt in c.alternative_spells:
            assert data.spells[alt.spell].source == c.source, alt.spell
