"""The campaign content check holds every new race and class pairing to the
one pairing gate (``class_open_to_race``), for a race-as-class character too,
in either game (3b fix wave, I2)."""
import pytest

from aose.data.games import Games
from aose.engine.presets import builtin_presets
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT

ABILITIES = {s: 12 for s in ("STR", "INT", "WIS", "DEX", "CON", "CHA")}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


def spec(race_id, class_id, rules, method="demihuman_class"):
    return CharacterSpec(name="Ada", race_id=race_id, alignment="neutral", abilities=dict(ABILITIES),
                         classes=[ClassEntry(class_id=class_id, hp_rolls=[4])],
                         ruleset=rules, race_method=method)


def check(character, rules, data):
    from aose.campaigns.content import validate_campaign_creation
    validate_campaign_creation(character, rules, data)


def refused(character, rules, data):
    from aose.campaigns.content import CampaignContentError
    with pytest.raises(CampaignContentError, match="race and class combination"):
        check(character, rules, data)


@pytest.mark.parametrize("race_id, class_id", [
    ("human", "grimalkin"), ("breggle", "elf"), ("elf", "cleric"), ("elf", "fighter"),
])
def test_dolmenwood_kindred_class_pairing_is_refused_when_the_kindred_is_not_the_classs(games, race_id, class_id):
    dw = games.get("dolmenwood")
    rules = builtin_presets(dw)[0].ruleset
    refused(spec(race_id, class_id, rules), rules, dw)


def test_dolmenwood_kindred_class_played_as_its_own_kindred_is_admitted(games):
    dw = games.get("dolmenwood")
    rules = builtin_presets(dw)[0].ruleset
    check(spec("grimalkin", "grimalkin", rules), rules, dw)
    check(spec("human", "fighter", rules), rules, dw)


def test_ose_demihuman_class_pairing_is_refused_when_the_race_is_not_the_classs(games):
    ose = games.get("ose")
    rules = RuleSet(demihumans="demihuman_classes")
    refused(spec("dwarf", "elf", rules), rules, ose)
    check(spec("dwarf", "dwarf", rules), rules, ose)
