"""Kit placement fixes from the Phase 2b review (fix wave): I3 (Apply's class
gates), I4 (vessels are gear, not containers), I5 (an unused sack is packed
away), M1 (clothing stays worn) and I6 / Ruling A66 (a retainer's kit is
placed as a player's, so a retainer under slots can move).

Rules: DPB p19 (the kit), p49 and p70 (mossling, knight), p149 (slots)."""
import random

import pytest

from aose.data.games import Games
from aose.data.loader import GameData
from aose.engine import quick_equipment as qe
from aose.engine import retainers, storage
from aose.engine.presets import builtin_presets
from aose.models import CharacterSpec, Container, RuleSet
from aose.models.storage import StorageLocation
from aose.paths import DATA_ROOT, game_dir
from aose.sheet.view import build_sheet
from tests.golden_specs import _dw_kit_spec

CARRIED = StorageLocation(kind="carried")
ABILITIES = {"STR": 13, "INT": 10, "WIS": 10, "DEX": 13, "CON": 13, "CHA": 10}


@pytest.fixture(scope="module")
def dw():
    return Games.load(DATA_ROOT).get("dolmenwood")


@pytest.fixture(scope="module")
def ose():
    return GameData.load(game_dir("ose"))


def _pc(game: str, class_id: str, race_id: str = "human", data=None, **rules) -> CharacterSpec:
    """A character under the game's first preset (its pins included), or plain
    OSE rules without ``data``."""
    if data is None:
        ruleset = RuleSet(game=game, **rules)
    else:
        preset = next(p for p in builtin_presets(data) if p.id == data.game.first_preset)
        ruleset = preset.ruleset.model_copy(update=rules)
    return CharacterSpec(name="P", abilities=dict(ABILITIES), race_id=race_id,
                         classes=[{"class_id": class_id}], alignment="neutral",
                         ruleset=ruleset, race_method="race_and_class")


def _where(spec: CharacterSpec, catalog_id: str) -> StorageLocation:
    return next(i.location for i in spec.items if i.catalog_id == catalog_id)


def _container_kind(spec: CharacterSpec, loc: StorageLocation) -> str | None:
    if loc.kind != "container":
        return None
    return next(c.catalog_id for c in spec.containers if c.instance_id == loc.id)


# ── I3: Apply goes through the equip gates ─────────────────────────────────

def test_kit_armour_the_class_cant_wear_stays_carried(dw):
    """A kit that would equip Light armour on a knight (Medium and Heavy only,
    DPB p70) leaves it carried, as the sheet's equip route would refuse it."""
    spec = _pc("dolmenwood", "knight", "mossling", data=dw)
    kit = qe.QuickKit(inventory=[qe.KitEntry(id="bark_armour"), qe.KitEntry(id="longsword")],
                      equips={"armor": "bark_armour", "main_hand": "longsword"})
    qe.place_kit(spec, kit, dw)
    equips = {i.catalog_id: i.equip for i in spec.items}
    assert equips == {"bark_armour": None, "longsword": "main_hand"}


@pytest.mark.parametrize("seed", range(12))
def test_a_mossling_knight_never_wears_light_armour(dw, seed):
    spec = _dw_kit_spec(f"k{seed}", "mossling", "knight", seed, dw, None)
    worn = [dw.items[i.catalog_id] for i in spec.items if i.equip == "armor"]
    assert len(worn) == 1 and worn[0].id == "pinecone_armour"
    assert worn[0].weight_class == "medium"                    # DPB p117: pinecone is Medium


# ── I4: vessels are gear ───────────────────────────────────────────────────

def test_vessels_hold_no_items(dw):
    for item_id in ("barrel", "bucket", "scroll_case", "vial", "waterskin"):
        assert not isinstance(dw.items[item_id], Container), item_id
    assert dw.items["barrel"].bulky
    assert all(c.capacity_cn is not None or c.slot_capacity is not None
               for c in dw.items.values() if isinstance(c, Container)), \
        "a container with no capacity accepts anything"


def test_kit_waterskin_is_stowed_in_the_backpack(dw):
    spec = _dw_kit_spec("w", "human", "fighter", 35, dw, {"encumbrance": "slots"})
    assert _container_kind(spec, _where(spec, "waterskin")) == "backpack"     # DPB p19
    assert "waterskin" not in {c.catalog_id for c in spec.containers}


# ── I5 and M1: the sack and the clothes ────────────────────────────────────

def test_an_unused_kit_sack_is_packed_away(dw):
    """Seed 35: plate, shield, longsword and dagger leave no hand for the sack
    (DPB p149), so it goes into the backpack unused. With the waterskin (I4) that is 7
    equipped and 8 packed: Speed 20 (was 8 and 6, Speed 10)."""
    spec = _dw_kit_spec("s", "human", "fighter", 35, dw, {"encumbrance": "slots"})
    assert _container_kind(spec, _where(spec, "sack")) == "backpack"
    sheet = build_sheet(spec, dw)
    slots = sheet.slot_encumbrance
    assert (slots.equipped, slots.packed, sheet.movement_encounter) == (7, 8, 20)


def test_an_unused_bought_sack_is_packed_away(dw):
    from aose.engine import acquire
    from aose.models.acquisition import AcquisitionLine
    spec = _dw_kit_spec("b", "human", "fighter", 35, dw, {"encumbrance": "slots"})
    before = sum(i.count for i in spec.items if i.catalog_id == "sack")
    acquire.apply(spec, AcquisitionLine(kind="catalog", catalog_id="sack", count=1), dw)
    sacks = [i for i in spec.items if i.catalog_id == "sack"]
    assert sum(i.count for i in sacks) == before + 1
    assert all(_container_kind(spec, i.location) == "backpack" for i in sacks)


def test_common_clothes_are_worn_not_packed(dw):
    """DPB p149: clothing is worn and fills no slot, so it stays carried."""
    spec = _dw_kit_spec("c", "human", "fighter", 35, dw, {"encumbrance": "slots"})
    assert _where(spec, "clothes_common") == CARRIED
    assert storage.auto_stows(dw.items["clothes_common"]) is False
    assert storage.auto_stows(dw.items["tinder_box"]) is True


# ── I6 / Ruling A66: retainers under slots ─────────────────────────────────

def _hire(game: str, data, seed: int, class_id: str = "fighter"):
    hirer = _pc(game, "fighter", data=data, encumbrance="slots")
    return retainers.generate_retainer(
        name="R", class_ids=[class_id], level=1, race_id="human", alignment="neutral",
        hiring_spec=hirer, data=data, rng=random.Random(seed)), hirer


@pytest.mark.parametrize("game", ["ose", "dolmenwood"])
def test_a_retainer_hired_under_slots_can_move(game, dw, ose):
    data = dw if game == "dolmenwood" else ose
    for seed in range(10):
        retainer, hirer = _hire(game, data, seed)
        spec = retainer.spec
        assert spec.ruleset.encumbrance == "slots"
        packed = [i for i in spec.items if i.location.kind == "container"]
        assert packed, f"seed {seed}: nothing was packed"
        hirer.retainers.append(retainer)
        card = build_sheet(hirer, data).companions.retainers[0].sheet
        assert card["movement_encounter"] > 0, (seed, card["slot_encumbrance"])


def test_a_retainer_kit_without_slots_stays_carried(ose):
    """Ruling A66 changes nothing outside slot mode: every item carried."""
    hirer = _pc("ose", "fighter")
    retainer = retainers.generate_retainer(
        name="R", class_ids=["fighter"], level=1, race_id="human", alignment="neutral",
        hiring_spec=hirer, data=ose, rng=random.Random(0))
    assert all(i.location == CARRIED for i in retainer.spec.items)


def test_a_dolmenwood_retainer_packs_its_kit_and_carries_its_gold(dw):
    retainer, _ = _hire("dolmenwood", dw, 3)
    spec = retainer.spec
    assert _container_kind(spec, _where(spec, "rations_preserved")) == "backpack"   # into (p19)
    assert all(c.location == CARRIED for c in spec.coins)
