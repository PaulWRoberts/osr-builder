"""Energy weapon availability: commonplace, exceptional (×10), artefacts
(never sold) (spec §7)."""
import pytest

from aose.engine import acquire
from aose.engine.items import availability, unit_price_cp
from aose.models import AcquisitionLine, RuleSet
from tests.energy_helpers import ENERGY, game_data

EXCEPTIONAL = RuleSet(energy_weapons=True, energy_weapon_availability="exceptional")
ARTEFACTS = RuleSet(energy_weapons=True, energy_weapon_availability="artefacts")


def _context(ruleset):
    return acquire.AcquisitionContext(
        ruleset=ruleset, allow_magic=True, allow_companions=True,
        modes=frozenset({"buy", "add"}), tabs=("shop",))


def test_commonplace_price():
    assert availability(game_data().items["ion_sword"], ENERGY) == "commonplace"
    assert unit_price_cp("ion_sword", None, game_data(), ENERGY) == 3500


def test_exceptional_price():
    assert unit_price_cp("ion_sword", None, game_data(), EXCEPTIONAL) == 35000
    assert unit_price_cp("electric_cell", None, game_data(), EXCEPTIONAL) == 10000


def test_artefacts_not_buyable():
    line = AcquisitionLine(kind="catalog", catalog_id="ion_pistol", count=1)
    with pytest.raises(acquire.AcquisitionError, match="not sold"):
        acquire.validate(line, game_data(), _context(ARTEFACTS), "buy")
    acquire.validate(line, game_data(), _context(ARTEFACTS), "add")
    rows = {r.id: r for c in acquire.catalog(game_data(), _context(ARTEFACTS)).shop for r in c.items}
    assert rows["ion_pistol"].buyable is False and rows["sword"].buyable is True
    rows = {r.id: r for c in acquire.catalog(game_data(), _context(ENERGY)).shop for r in c.items}
    assert rows["ion_pistol"].buyable is True


def test_mundane_unaffected():
    data = game_data()
    assert availability(data.items["sword"], EXCEPTIONAL) == "commonplace"
    assert unit_price_cp("sword", None, data, EXCEPTIONAL) == unit_price_cp("sword", None, data, ENERGY)
