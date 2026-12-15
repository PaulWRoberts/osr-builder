"""The campaign content check and 3b's choice data (3b fix wave M8): an option
taken twice from a shared table (kindred glamour = class glamour) is refused
unless it is repeatable (a rune), and a stored grant-roll total must be one the
dice, the Level bonus and the referee's -2..+2 can make, at a Level reached."""
import pytest

from aose.data.games import Games, pinned_spec
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT

ABILITIES = {s: 13 for s in ("STR", "INT", "WIS", "DEX", "CON", "CHA")}


@pytest.fixture(scope="module")
def dw():
    return Games.load(DATA_ROOT).get("dolmenwood")


def enchanter(dw, level=2, **kw):
    return pinned_spec(CharacterSpec(
        name="Wren", race_id="elf", race_method="race_and_class", alignment="neutral",
        abilities=dict(ABILITIES), ruleset=RuleSet(game="dolmenwood"),
        classes=[ClassEntry(class_id="enchanter", level=level, hp_rolls=[4] * level)], **kw), dw)


def check(spec, dw):
    from aose.campaigns.content import validate_campaign_creation
    validate_campaign_creation(spec, spec.ruleset, dw)


def refused(spec, dw, match):
    from aose.campaigns.content import CampaignContentError
    with pytest.raises(CampaignContentError, match=match):
        check(spec, dw)


def test_a_glamour_taken_by_both_kindred_and_class_is_refused(dw):
    """DPB p63: an elf enchanter's class glamours are rolled apart from its
    kindred glamour, so the same glamour twice is not a legal pick."""
    refused(enchanter(dw, feature_choices={"kindred_glamour": ["awe"], "glamours": ["awe", "beguilement"]}),
            dw, "already taken")
    check(enchanter(dw, feature_choices={"kindred_glamour": ["awe"], "glamours": ["beguilement", "cloak_of_darkness"]}), dw)


def test_a_repeated_rune_is_admitted(dw):
    """Runes are repeatable: a duplicate doubles its uses (DPB p92)."""
    check(enchanter(dw, feature_choices={"kindred_glamour": ["awe"], "glamours": ["beguilement", "cloak_of_darkness"],
                                         "lesser_runes": ["fog_cloud", "fog_cloud"]},
                    grant_rolls={"rune_granted": {2: 6}}), dw)


@pytest.mark.parametrize("rolls", [{2: 15}, {2: -1}, {3: 6}])
def test_an_impossible_grant_roll_is_refused(dw, rolls):
    """2d6 at Level 2 (no Level bonus) with the referee's -2..+2 makes 0 to 14;
    a Level 2 enchanter has no Level 3 roll."""
    refused(enchanter(dw, grant_rolls={"rune_granted": rolls}), dw, "grant roll")


@pytest.mark.parametrize("rolls", [{2: 14}, {2: 0}, {2: 2, 3: 15}])
def test_a_possible_grant_roll_is_admitted(dw, rolls):
    """Level 3 adds +1 (DPB p92): 15 is reachable there."""
    level = max(rolls)
    check(enchanter(dw, level=level, grant_rolls={"rune_granted": rolls}), dw)
