"""Dolmenwood's slot encumbrance (DPB p149, PDF 151; plan 2b Task 1).

The Player's Book differs from Carcass Crawler 2's slots (OSE, Phase 1a):
belt-pouch contents count as equipped, a missile weapon is 1 slot even when
two-handed, ammunition is 1 slot per 20, and only bulky items (barrel, casket,
chest, a 10' pole) count 2 and can't be stowed. Every difference is the pack's
slot table or item data. Each rule is proved through a real Dolmenwood
character under the slots option."""
import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.games import Games, pinned_spec
from aose.data.loader import GameData, _validate_slot_rules
from aose.engine import storage
from aose.engine.slots import carried_load, slot_movement, stack_slots, unit_slots
from aose.models import (
    CharacterSpec, ClassEntry, CoinStack, Container, ContainerInstance, ItemInstance, RuleSet,
)
from aose.models.game import SlotRules
from aose.models.storage import StorageLocation
from aose.paths import DATA_ROOT, game_dir
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR

CARRIED = StorageLocation(kind="carried")


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


def _in(container_id: str) -> StorageLocation:
    return StorageLocation(kind="container", id=container_id)


def _item(catalog_id, count=1, *, at=CARRIED, equip=None) -> ItemInstance:
    _item.n += 1
    return ItemInstance(instance_id=f"{catalog_id}-{_item.n}", catalog_id=catalog_id,
                        count=count, location=at, equip=equip)


_item.n = 0


def dw_fighter(data, *, slots=True, wearing=None, held=(), carried=(), backpack=(),
               containers=("backpack",)) -> CharacterSpec:
    """A Dolmenwood human fighter: ``wearing`` armour, ``held`` items in hand
    (a shield in the off hand, anything else in the main hand), ``carried``
    items loose and ``backpack`` items inside a backpack in use."""
    items = []
    if wearing:
        items.append(_item(wearing, equip="armor"))
    for item_id in held:
        is_shield = getattr(data.items[item_id], "is_shield", False)
        items.append(_item(item_id, equip="off_hand" if is_shield else "main_hand"))
    items += [_item(i) for i in carried]
    items += [_item(i, at=_in("pack")) for i in backpack]
    spec = CharacterSpec(
        name="Wendel",
        abilities={"STR": 13, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        ruleset=RuleSet(game="dolmenwood", encumbrance="slots" if slots else "detailed"),
        items=items,
        containers=[ContainerInstance(instance_id="pack" if c == "backpack" else c,
                                      catalog_id=c, location=CARRIED) for c in containers],
    )
    return pinned_spec(spec, data)


def equipped(spec, data) -> int:
    return carried_load(spec, data).equipped


def stowed(spec, data) -> int:
    return carried_load(spec, data).packed


def slots_of(data, item_id) -> int:
    return unit_slots(data.items[item_id], data.game.slot_encumbrance)


# --- the pack offers slots (DPB p148-149) ----------------------------------

def test_dolmenwood_offers_slots_and_keeps_weight_as_the_standard(dw):
    group = next(g for g in dw.optional_rules.built_groups() if g.setting == "encumbrance")
    assert [o.id for o in group.options] == ["detailed", "basic", "slots"]
    assert dw.optional_rules.unoffered == {"encumbrance": ["none"]}
    preset = next(p for p in dw.optional_rules.presets if p.id == "dw_standard")
    assert preset.choices["encumbrance"] == "detailed"          # D1: weight is the standard


def test_dolmenwood_slot_table(dw):
    rules = dw.game.slot_encumbrance
    assert rules.page == "DPB p149"
    assert (rules.equipped_bands, rules.packed_bands, rules.movement) == (
        [3, 5, 7, 10], [10, 12, 14, 16], [120, 90, 60, 30])
    assert rules.armour == {"light": 1, "medium": 2, "heavy": 3}
    assert (rules.default, rules.two_handed, rules.shield) == (1, 2, 1)
    assert (rules.bundle_size, rules.coins_per_slot, rules.category_slots) == (None, 100, {})
    assert rules.held_containers_fill_hand is True
    assert (rules.bulky, rules.bulky_stowable) == (2, False)
    items = dw.items
    assert items["backpack"].slot_capacity == items["sack"].slot_capacity == 10
    assert items["sack"].held and not items["backpack"].held
    assert items["belt_pouch"].contents_equipped
    assert {i for i, it in items.items() if it.bulky} == {
        "barrel", "casket_large", "casket_small", "chest_large", "chest_small", "pole"}


def test_ose_slot_table_and_items_are_untouched():
    ose = GameData.load(game_dir("ose"))
    assert ose.game.slot_encumbrance == SlotRules()
    assert (SlotRules().bulky, SlotRules().bulky_stowable) == (None, True)
    assert not any(it.bulky for it in ose.items.values())
    assert not ose.items["belt_pouch"].contents_equipped


# --- the book's example (DPB p149) -----------------------------------------

def test_dolmenwood_slot_example_p149(dw):
    """Plate mail (3), a shield (1) and a sheathed longsword (1): 5 equipped,
    Speed 30. A backpack of a tinder box, 3 oil flasks, a lantern, a rope and a
    waterskin: 7 stowed. A sack of 600 gp: 13 stowed, Speed 20. (The book's
    longsword is held, but a sack takes the hand: it is sheathed here.) The
    waterskin is gear, as the shop and the kit make it (fix wave I4)."""
    assert not isinstance(dw.items["waterskin"], Container)
    spec = dw_fighter(dw, wearing="plate_mail", held=["shield"], carried=["longsword"],
                      backpack=["tinder_box", "oil_flask", "oil_flask", "oil_flask",
                                "lantern_hooded", "rope", "waterskin"])
    assert (equipped(spec, dw), stowed(spec, dw), slot_movement(spec, dw)) == (5, 7, 90)
    assert slot_movement(spec, dw) // 3 == 30
    spec.items.append(_item("sack"))
    storage.use_as_container(spec, CARRIED, "sack", dw)
    sack = next(c for c in spec.containers if c.catalog_id == "sack")
    storage.add_coins(spec, "gp", 600, _in(sack.instance_id))
    assert (stowed(spec, dw), slot_movement(spec, dw)) == (13, 60)
    assert slot_movement(spec, dw) // 3 == 20
    assert equipped(spec, dw) == 5                       # a sack in use costs nothing


# --- belt pouch, missiles and ammunition -----------------------------------

def test_belt_pouch_contents_are_equipped(dw):
    spec = dw_fighter(dw, containers=("backpack", "belt_pouch"))
    before = (equipped(spec, dw), stowed(spec, dw))
    spec.items.append(_item("tinder_box", at=_in("belt_pouch")))
    assert (equipped(spec, dw), stowed(spec, dw)) == (before[0] + 1, before[1])
    spec.items.append(_item("tinder_box", at=_in("pack")))
    assert (equipped(spec, dw), stowed(spec, dw)) == (before[0] + 1, before[1] + 1)


def test_pouch_gold_is_equipped(dw):
    spec = dw_fighter(dw, containers=("belt_pouch",))
    spec.coins = [CoinStack(denom="gp", count=15, location=_in("belt_pouch"))]
    assert (equipped(spec, dw), stowed(spec, dw)) == (1, 0)


def test_missile_weapon_is_one_slot_and_arrows_go_by_twenty(dw):
    rules = dw.game.slot_encumbrance
    assert slots_of(dw, "longbow") == 1 and slots_of(dw, "shortbow") == 1
    assert slots_of(dw, "crossbow") == 1 and slots_of(dw, "sling") == 1
    assert dw.items["longbow"].hands == 2
    assert slots_of(dw, "two_handed_sword") == 2 and slots_of(dw, "polearm") == 2
    arrows = dw.items["arrows"]
    assert stack_slots(arrows, 21, rules) == 2 and stack_slots(arrows, 20, rules) == 1
    assert stack_slots(dw.items["sling_stones"], 20, rules) == 1
    assert stack_slots(dw.items["sling_stones"], 21, rules) == 2
    spec = dw_fighter(dw, carried=["longbow"], containers=())
    spec.items.append(_item("arrows", 21))
    assert equipped(spec, dw) == 3                       # the bow 1, 21 arrows 2


def test_clothing_and_tiny_items_cost_nothing_and_bundles_one(dw):
    for item_id in ("clothes_common", "clothes_fine", "clothes_extravagant", "friars_habit",
                    "ritual_robes", "holy_symbol_wooden", "holy_symbol_silver",
                    "holy_symbol_gold", "bell", "paper", "quill", "whistle"):
        assert slots_of(dw, item_id) == 0, item_id
    rules = dw.game.slot_encumbrance
    for item_id, size in (("candles", 10), ("torches", 3), ("caltrops", 20), ("chalk", 10),
                          ("iron_spikes", 12), ("marbles", 20)):
        assert dw.items[item_id].slot_bundle == size
        assert stack_slots(dw.items[item_id], size, rules) == 1
        assert stack_slots(dw.items[item_id], size + 1, rules) == 2
    spec = dw_fighter(dw, carried=["clothes_common", "holy_symbol_wooden"], containers=())
    assert equipped(spec, dw) == 0


# --- bulky items -----------------------------------------------------------

def test_bulky_item_counts_two(dw):
    assert slots_of(dw, "pole") == 2 and slots_of(dw, "barrel") == 2
    spec = dw_fighter(dw, carried=["pole"], containers=())
    assert equipped(spec, dw) == 2


def test_bulky_container_in_use_counts_two(dw):
    spec = dw_fighter(dw, containers=("chest_small",))
    assert equipped(spec, dw) == 2
    spec.items.append(_item("rope", at=_in("chest_small")))
    assert (equipped(spec, dw), stowed(spec, dw)) == (2, 1)
    # a backpack in use still costs nothing
    assert equipped(dw_fighter(dw), dw) == 0


def test_bulky_item_is_never_stowed_on_landing(dw):
    spec = dw_fighter(dw)
    assert storage.landing_location(spec, "pole", 1, dw) == CARRIED
    assert storage.landing_location(spec, "rope", 1, dw) == _in("pack")


def test_engine_refuses_to_stow_a_bulky_item(dw):
    spec = dw_fighter(dw, carried=["pole"])
    pole = spec.items[0].instance_id
    with pytest.raises(storage.StorageError,
                       match="A Pole \\(10′ long, wooden\\) is bulky: it can't be stowed "
                             "in a container."):
        storage.move_thing(spec, "item", pole, _in("pack"), data=dw)
    assert spec.items[0].location == CARRIED


def test_loader_needs_a_bulky_cost_for_bulky_items(dw):
    with pytest.raises(ValueError, match="barrel: a bulky item needs slot_encumbrance.bulky"):
        _validate_slot_rules(dw.items, dw.materials, SlotRules(armour=dw.game.slot_encumbrance.armour,
                                                               category_slots={}))


@pytest.fixture
def client(tmp_path, games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app)
    c.characters_dir = tmp_path / "characters"
    return c


def _move_pole(client, dw, *, slots):
    spec = dw_fighter(dw, slots=slots, carried=["pole"])
    save_character("wendel", spec, client.characters_dir)
    return client.post("/character/wendel/inventory/move", data={
        "category": "item", "item_id": spec.items[0].instance_id,
        "src_kind": "carried", "dest_kind": "container", "dest_id": "pack",
    }, follow_redirects=False)


def test_bulky_item_cannot_be_stowed_under_slots(client, dw):
    r = _move_pole(client, dw, slots=True)
    assert r.status_code == 400
    assert "A Pole (10′ long, wooden) is bulky: it can't be stowed in a container." in r.text
    spec = load_character("wendel", client.characters_dir)
    assert spec.items[0].location == CARRIED


def test_bulky_item_stows_under_weight(client, dw):
    r = _move_pole(client, dw, slots=False)
    assert r.status_code == 303
    spec = load_character("wendel", client.characters_dir)
    assert spec.items[0].location == _in("pack")
