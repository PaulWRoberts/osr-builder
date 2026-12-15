"""A Dolmenwood-shaped kit in the fixture pack (DW p19's order) with no engine
change: class and kindred kits, spans, a choose-or-roll table and a trinket
whose entries are optional (1b Task 6)."""
import random
import shutil

import pytest

from aose.data.loader import GameData
from aose.engine import quick_equipment as qe
from tests.kit_helpers import Dice
from tests.twin import FIXTURE_PACK, TWIN_ID, fixture_games


@pytest.fixture(scope="module")
def fx(tmp_path_factory):
    return fixture_games(tmp_path_factory.mktemp("packs")).get(TWIN_ID)


def _parts(fx):
    return {p.key: p for p in qe.kit_parts(fx, "fx_warden", "fx_kin")}


def test_the_kit_follows_the_pack_then_the_class_then_the_kindred(fx):
    assert list(_parts(fx)) == [
        "pack.general", "pack.gold", "class.fx_warden.armour", "class.fx_warden.weapons",
        "class.fx_warden.class_items", "pack.adventuring", "race.fx_kin.kindred_items",
        "race.fx_kin.trinket"]


def test_a_whole_fixture_kit(fx):
    p = _parts(fx)
    trinket = qe.roll_part(p["race.fx_kin.trinket"], fx, rng=Dice(80))
    results = {
        "pack.general": qe.roll_part(p["pack.general"], fx),
        "pack.gold": qe.roll_part(p["pack.gold"], fx, rng=Dice(4, 5, 6)),
        "class.fx_warden.armour": qe.roll_part(p["class.fx_warden.armour"], fx, rng=Dice(2)),
        "class.fx_warden.weapons": qe.roll_part(p["class.fx_warden.weapons"], fx, rng=Dice(5, 1)),
        "class.fx_warden.class_items": qe.choose_row(p["class.fx_warden.class_items"], None, 1),
        "pack.adventuring": qe.roll_part(p["pack.adventuring"], fx, rng=Dice(17),
                                         prior=qe.choose_row(p["pack.adventuring"], None, 1)),
        "race.fx_kin.kindred_items": qe.roll_part(p["race.fx_kin.kindred_items"], fx),
        "race.fx_kin.trinket": qe.set_note(p["race.fx_kin.trinket"], trinket, "A carved owl"),
    }
    assert all(qe.part_complete(p[k], r) for k, r in results.items())
    assert results["class.fx_warden.armour"].grants == []            # 1-2: none
    kit = qe.assemble(results.values(), fx)
    assert kit.gold == 15
    assert sorted(e.id for e in kit.inventory) == sorted(["fx_lantern"] * 4 + ["fx_knife"] * 5)
    assert kit.equips == {"main_hand": "fx_knife"}
    assert kit.possessions == ["Trinket 80 (FX p34): A carved owl"]


def test_a_trinket_with_an_entry_reads_it(fx):
    got = qe.roll_part(_parts(fx)["race.fx_kin.trinket"], fx, rng=Dice(30))
    assert got.possessions == ["Trinket 30 (FX p34): A bent nail"]


def test_a_retainer_style_roll_uses_only_fixture_gear(fx):
    kit = qe.roll_kit("fx_warden", fx, rng=random.Random(4))
    assert 3 <= kit.gold <= 18 and "fx_lantern" in kit.inventory
    assert all(e.id.startswith("fx_") for e in kit.inventory)


def test_a_class_kit_needs_the_class_placeholder(tmp_path):
    pack = shutil.copytree(FIXTURE_PACK, tmp_path / TWIN_ID)
    path = pack / "quick_equipment.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("  - {step: class}\n", ""),
                    encoding="utf-8")
    with pytest.raises(ValueError, match="fx_warden"):
        GameData.load(pack)


def test_class_kit_reads_the_class_own_spec(fx):
    assert qe.class_kit(fx, "fx_warden") is fx.classes["fx_warden"].kit
