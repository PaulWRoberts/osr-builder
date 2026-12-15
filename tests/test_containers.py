"""Tests for container items: catalog model, runtime instances, shop helpers,
weight calculations, HTTP routes."""
from pathlib import Path

import pytest

from aose.data.loader import GameData
from aose.models import Container
from aose.paths import game_dir

PROJECT_ROOT = Path(__file__).parent.parent
DATA_DIR = game_dir("ose")


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def test_container_model_parses():
    c = Container(
        id="test_bag",
        name="Test Bag",
        category="containers",
        item_type="container",
        cost_gp=1,
        weight_cn=5,
        capacity_cn=200,
        weight_multiplier=1.0,
    )
    assert c.capacity_cn == 200
    assert c.weight_multiplier == 1.0


def test_container_defaults_unlimited_and_full_weight():
    c = Container(
        id="bag",
        name="Bag",
        category="containers",
        item_type="container",
        cost_gp=0,
        weight_cn=0,
    )
    assert c.capacity_cn is None
    assert c.weight_multiplier == 1.0


from aose.models import CharacterSpec, ClassEntry, ContainerInstance, RuleSet
from tests.acquire_helpers import acquire_item


def _gp(spec):
    return next((s.count for s in spec.coins
                 if s.denom == "gp" and s.location.kind == "carried"), 0)


def test_container_exceptions_exist():
    from aose.engine.shop import ContainerFull, ContainerNotEmpty, UnknownContainer
    assert issubclass(ContainerFull, ValueError)
    assert issubclass(ContainerNotEmpty, ValueError)
    assert issubclass(UnknownContainer, ValueError)


def _minimal_spec(**overrides):
    base = dict(
        name="Tester",
        abilities={"STR": 12, "INT": 12, "WIS": 11, "DEX": 12, "CON": 12, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="law",
        ruleset=RuleSet(),
    )
    base.update(overrides)
    return CharacterSpec(**base)


def test_character_spec_defaults_containers_empty():
    spec = _minimal_spec()
    assert spec.containers == []


from aose.engine.shop import (
    InsufficientGold,
    UnknownItem,
    add_free_container,
    buy_container,
    new_container_instance,
)
from aose.models import Container


def _fake_container_data():
    """Build a tiny GameData stand-in with one container catalog item and
    one regular item.  Lets the helper tests stay self-contained â€” real YAML
    loading is exercised later (Task 12)."""
    from aose.data.loader import GameData
    from aose.models import AdventuringGear

    return GameData(items={
        "backpack": Container(
            id="backpack", name="Backpack", category="containers",
            item_type="container", cost_gp=5, weight_cn=80,
            capacity_cn=400, weight_multiplier=1.0,
        ),
        "torch": AdventuringGear(
            id="torch", name="Torch", category="adventuring_gear",
            item_type="gear", cost_gp=1, weight_cn=20,
        ),
    })


def test_new_container_instance_validates_catalog_type():
    fake = _fake_container_data()
    inst = new_container_instance("backpack", fake)
    assert inst.catalog_id == "backpack"
    assert inst.location.kind == "carried"
    assert len(inst.instance_id) >= 16  # uuid4 hex length


def test_new_container_instance_accepts_full_location():
    from aose.models.storage import StorageLocation
    fake = _fake_container_data()
    loc = StorageLocation(kind="animal", id="abc123")
    inst = new_container_instance("backpack", fake, location=loc)
    assert inst.location == loc
    assert inst.catalog_id == "backpack"


def test_new_container_instance_rejects_non_container():
    fake = _fake_container_data()
    with pytest.raises(ValueError, match="not a container"):
        new_container_instance("torch", fake)


def test_new_container_instance_rejects_unknown_id():
    fake = _fake_container_data()
    with pytest.raises(UnknownItem):
        new_container_instance("imaginary", fake)


def test_new_container_instance_unique_ids():
    fake = _fake_container_data()
    a = new_container_instance("backpack", fake)
    b = new_container_instance("backpack", fake)
    assert a.instance_id != b.instance_id


def test_buy_container_deducts_gold_and_appends():
    fake = _fake_container_data()
    new_containers, new_gold = buy_container([], 10, "backpack", fake)
    assert len(new_containers) == 1
    assert new_containers[0].catalog_id == "backpack"
    assert new_gold == 5  # 10 - 5


def test_buy_container_rejects_insufficient_gold():
    fake = _fake_container_data()
    with pytest.raises(InsufficientGold):
        buy_container([], 2, "backpack", fake)


def test_add_free_container_does_not_deduct_gold():
    fake = _fake_container_data()
    new_containers = add_free_container([], "backpack", fake)
    assert len(new_containers) == 1


def _carried_backpack(fake):
    return new_container_instance("backpack", fake)


def _weapon_for_tests(item_id: str, name: str, weight_cn: int, cost_gp: int):
    from aose.models import Weapon, WeaponDamage
    return Weapon(
        id=item_id, name=name, category="weapons", item_type="weapon",
        cost_gp=cost_gp, weight_cn=weight_cn,
        damage=WeaponDamage(default="1d6", variable="1d8"),
        qualities=["melee"],
    )


from aose.engine.shop import UnknownContainer
from aose.engine import storage as _stow_storage
from aose.engine.storage import StorageError as _StowStorageError
from aose.models.storage import StorageLocation


from aose.models.character import ItemInstance as _ItemInstance

_iid_ctr = [0]


def _iid(prefix="i"):
    _iid_ctr[0] += 1
    return f"t_{prefix}_{_iid_ctr[0]}"


def _items_at(spec, kind, container_id=None):
    """Items in spec.items at the given location kind."""
    return [i for i in spec.items
            if i.location.kind == kind
            and (container_id is None or i.location.id == container_id)]


def _stow_spec_with(fake, inventory=None, container_contents=None, stashed=None):
    bp = _carried_backpack(fake)
    items = []
    for cid in (inventory or []):
        items.append(_ItemInstance(instance_id=_iid(cid), catalog_id=cid))
    for cid in (container_contents or []):
        items.append(_ItemInstance(
            instance_id=_iid(cid), catalog_id=cid,
            location=StorageLocation(kind="container", id=bp.instance_id),
        ))
    for cid in (stashed or []):
        items.append(_ItemInstance(
            instance_id=_iid(cid), catalog_id=cid,
            location=StorageLocation(kind="stashed"),
        ))
    spec = CharacterSpec(
        name="T",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="neutral",
        items=items,
        containers=[bp],
    )
    return spec, bp


def _carried_iid(spec, catalog_id):
    """Return the instance_id of the first carried item with the given catalog_id."""
    return next(i.instance_id for i in spec.items
                if i.catalog_id == catalog_id and i.location.kind == "carried")


def _container_iid(spec, container_id, catalog_id):
    """Return the instance_id of the first item in container with the given catalog_id."""
    return next(i.instance_id for i in spec.items
                if i.catalog_id == catalog_id
                and i.location.kind == "container"
                and i.location.id == container_id)


def test_stow_moves_item_from_inventory_into_container():
    fake = _fake_container_data()
    spec, bp = _stow_spec_with(fake, inventory=["torch"])
    cont_loc = StorageLocation(kind="container", id=bp.instance_id)
    torch_iid = _carried_iid(spec, "torch")
    _stow_storage.move_thing(spec, "item", torch_iid, cont_loc, data=fake)
    assert _items_at(spec, "carried") == []
    assert [i.catalog_id for i in _items_at(spec, "container", bp.instance_id)] == ["torch"]


def test_stow_rejects_unknown_container():
    fake = _fake_container_data()
    spec, _ = _stow_spec_with(fake, inventory=["torch"])
    bad_loc = StorageLocation(kind="container", id="missing-id")
    torch_iid = _carried_iid(spec, "torch")
    with pytest.raises(_StowStorageError):
        _stow_storage.move_thing(spec, "item", torch_iid, bad_loc, data=fake)


def test_stow_rejects_item_not_in_inventory():
    fake = _fake_container_data()
    spec, bp = _stow_spec_with(fake, inventory=[])
    cont_loc = StorageLocation(kind="container", id=bp.instance_id)
    with pytest.raises(_StowStorageError):
        _stow_storage.move_thing(spec, "item", "no-such-iid", cont_loc, data=fake)


def test_stow_capacity_full_raises():
    fake = _fake_container_data()
    # 20 torches = 400 cn = backpack capacity; 21st overflows.
    spec, bp = _stow_spec_with(fake, inventory=["torch"],
                               container_contents=["torch"] * 20)
    cont_loc = StorageLocation(kind="container", id=bp.instance_id)
    torch_iid = _carried_iid(spec, "torch")
    with pytest.raises(_StowStorageError, match="full"):
        _stow_storage.move_thing(spec, "item", torch_iid, cont_loc, data=fake)


def test_take_out_from_carried_container_returns_to_inventory():
    fake = _fake_container_data()
    spec, bp = _stow_spec_with(fake, container_contents=["torch"])
    cont_loc = StorageLocation(kind="container", id=bp.instance_id)
    torch_iid = _container_iid(spec, bp.instance_id, "torch")
    _stow_storage.move_thing(spec, "item", torch_iid, StorageLocation(kind="carried"),
                             data=fake)
    assert any(i.catalog_id == "torch" and i.location.kind == "carried" for i in spec.items)
    assert _items_at(spec, "container", bp.instance_id) == []


def test_take_out_from_stashed_container_returns_to_stashed_list():
    fake = _fake_container_data()
    bp = new_container_instance("backpack", fake, location=StorageLocation(kind="stashed"))
    spec = CharacterSpec(
        name="T",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="neutral",
        containers=[bp],
        items=[
            _ItemInstance(instance_id="t_t1", catalog_id="torch",
                          location=StorageLocation(kind="container", id=bp.instance_id)),
            _ItemInstance(instance_id="t_t2", catalog_id="torch",
                          location=StorageLocation(kind="container", id=bp.instance_id)),
        ],
    )
    cont_loc = StorageLocation(kind="container", id=bp.instance_id)
    _stow_storage.move_thing(spec, "item", "t_t1", StorageLocation(kind="stashed"), data=fake)
    assert any(i.catalog_id == "torch" and i.location.kind == "stashed" for i in spec.items)
    assert _items_at(spec, "carried") == []
    assert len(_items_at(spec, "container", bp.instance_id)) == 1


def test_take_out_unknown_container_raises():
    fake = _fake_container_data()
    spec, _ = _stow_spec_with(fake, inventory=[])
    with pytest.raises(_StowStorageError):
        _stow_storage.move_thing(spec, "item", "no-such-iid",
                                 StorageLocation(kind="carried"), data=fake)


def test_take_out_item_not_in_container_raises():
    fake = _fake_container_data()
    spec, bp = _stow_spec_with(fake, inventory=[])
    with pytest.raises(_StowStorageError):
        _stow_storage.move_thing(spec, "item", "no-such-iid",
                                 StorageLocation(kind="carried"), data=fake)


def test_stash_container_flips_state():
    fake = _fake_container_data()
    spec, bp = _stow_spec_with(fake)
    _stow_storage.move_container(spec, bp.instance_id, StorageLocation(kind="stashed"))
    assert spec.containers[0].location.kind == "stashed"
    assert _items_at(spec, "container", bp.instance_id) == []


def test_unstash_container_reverses():
    fake = _fake_container_data()
    bp = new_container_instance("backpack", fake, location=StorageLocation(kind="stashed"))
    spec = CharacterSpec(
        name="T",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="neutral",
        containers=[bp],
    )
    _stow_storage.move_container(spec, bp.instance_id, StorageLocation(kind="carried"))
    assert spec.containers[0].location.kind == "carried"


def test_stash_container_unknown_raises():
    fake = _fake_container_data()
    spec, _ = _stow_spec_with(fake)
    with pytest.raises(_StowStorageError):
        _stow_storage.move_container(spec, "missing-id", StorageLocation(kind="stashed"))


def test_unstash_container_unknown_raises():
    fake = _fake_container_data()
    spec, _ = _stow_spec_with(fake)
    with pytest.raises(_StowStorageError):
        _stow_storage.move_container(spec, "missing-id", StorageLocation(kind="carried"))


from aose.engine.shop import ContainerNotEmpty, remove_container, sell_container


def test_remove_container_drop_with_contents():
    fake = _fake_container_data()
    bp = _carried_backpack(fake)
    spec, _ = _stow_spec_with(fake, container_contents=["torch", "torch"])
    bp2 = spec.containers[0]
    containers, gold = remove_container([bp2], 0, bp2.instance_id, "drop", fake)
    assert containers == []
    assert gold == 0  # drop refunds nothing


def test_remove_container_sell_empty_refunds_half():
    fake = _fake_container_data()
    bp = _carried_backpack(fake)
    containers, gold = remove_container([bp], 0, bp.instance_id, "sell", fake)
    assert containers == []
    assert gold == 2  # 5 // 2


def test_remove_container_refund_empty_returns_full_cost():
    fake = _fake_container_data()
    bp = _carried_backpack(fake)
    containers, gold = remove_container([bp], 0, bp.instance_id, "refund", fake)
    assert gold == 5


def test_remove_container_sell_non_empty_raises():
    fake = _fake_container_data()
    spec, bp = _stow_spec_with(fake, container_contents=["torch"])
    with pytest.raises(ContainerNotEmpty):
        sell_container(spec, bp.instance_id, "sell", fake)


def test_remove_container_refund_non_empty_raises():
    fake = _fake_container_data()
    spec, bp = _stow_spec_with(fake, container_contents=["torch"])
    with pytest.raises(ContainerNotEmpty):
        sell_container(spec, bp.instance_id, "refund", fake)


def test_remove_container_unknown_raises():
    fake = _fake_container_data()
    with pytest.raises(UnknownContainer):
        remove_container([], 0, "missing-id", "drop", fake)


def test_remove_container_bad_mode_raises():
    fake = _fake_container_data()
    bp = _carried_backpack(fake)
    with pytest.raises(ValueError, match="Unknown remove mode"):
        remove_container([bp], 0, bp.instance_id, "burn", fake)


def test_inventory_view_splits_loose_and_containers():
    fake = _fake_container_data()
    from aose.engine.shop import inventory_view
    spec, bp = _stow_spec_with(fake, inventory=["torch"], container_contents=["torch"])
    view = inventory_view(
        inventory=["torch"], stashed=[], equipped={},
        containers=[bp], data=fake, spec=spec,
    )
    # The loose torch shows up in carried; the contained torch shows up
    # under the container, not in carried.
    assert len(view.carried) == 1
    assert view.carried[0].count == 1
    assert len(view.containers) == 1
    cv = view.containers[0]
    assert cv.instance_id == bp.instance_id
    assert cv.name == "Backpack"
    assert cv.state == "carried"
    assert cv.capacity_cn == 400
    assert cv.used_cn == 20  # one torch
    assert cv.effective_weight_cn == 100  # 80 own + 1.0 * 20
    assert len(cv.contents) == 1


def test_inventory_view_container_weight_with_multiplier():
    fake = _fake_container_data()
    fake.items["boh"] = Container(
        id="boh", name="Bag of Holding", category="miscellaneous_magic_items",
        item_type="container", cost_gp=0, weight_cn=0, capacity_cn=10000,
        weight_multiplier=0.06,
    )
    from aose.engine.shop import inventory_view
    bag = new_container_instance("boh", fake)
    torches = [_ItemInstance(
        instance_id=_iid("torch"), catalog_id="torch",
        location=StorageLocation(kind="container", id=bag.instance_id),
        count=100,
    )]
    spec = CharacterSpec(
        name="T",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="neutral",
        containers=[bag], items=torches,
    )
    view = inventory_view([], [], {}, [bag], fake, spec=spec)
    cv = view.containers[0]
    assert cv.used_cn == 100 * 20  # 100 torches × 20 cn each
    assert cv.effective_weight_cn == int(0.06 * 100 * 20)  # 120


def test_inventory_view_stashed_container_zero_effective_weight():
    fake = _fake_container_data()
    from aose.engine.shop import inventory_view
    bp = new_container_instance("backpack", fake, location=StorageLocation(kind="stashed"))
    spec = CharacterSpec(
        name="T",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="neutral",
        containers=[bp],
        items=[_ItemInstance(instance_id=_iid("torch"), catalog_id="torch",
                             location=StorageLocation(kind="container", id=bp.instance_id))],
    )
    view = inventory_view([], [], {}, [bp], fake, spec=spec)
    cv = view.containers[0]
    assert cv.state == "stashed"
    # effective_weight is only meaningful when carried; stashed = 0
    assert cv.effective_weight_cn == 0


# â”€â”€ carried_weight_cn includes containers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€


def test_carried_weight_includes_carried_container_own_weight(data):
    """A carried Backpack (80 cn) contributes 80 even when empty."""
    import copy
    from aose.engine.encumbrance import carried_weight_cn
    test_data = copy.deepcopy(data)
    test_data.items["backpack"] = Container(
        id="backpack", name="Backpack", category="containers",
        item_type="container", cost_gp=5, weight_cn=80, capacity_cn=400,
        weight_multiplier=1.0,
    )
    spec = _minimal_spec(ruleset=RuleSet(encumbrance="detailed"))
    spec.containers = [ContainerInstance(instance_id="x", catalog_id="backpack",
                                         location=StorageLocation(kind="carried"))]
    assert carried_weight_cn(spec, test_data) == 80


def test_carried_weight_includes_contents_via_multiplier(data):
    """A carried Backpack with two daggers inside.
    80 (bag) + 1.0 * 20 (contents: 2 × 10 cn) = 100 cn."""
    import copy
    from aose.engine.encumbrance import carried_weight_cn
    test_data = copy.deepcopy(data)
    test_data.items["backpack"] = Container(
        id="backpack", name="Backpack", category="containers",
        item_type="container", cost_gp=5, weight_cn=80, capacity_cn=400,
        weight_multiplier=1.0,
    )
    spec = _minimal_spec(ruleset=RuleSet(encumbrance="detailed"))
    spec.containers = [ContainerInstance(instance_id="x", catalog_id="backpack",
                                         location=StorageLocation(kind="carried"))]
    spec.items = [
        _ItemInstance(instance_id="d1", catalog_id="dagger",
                      location=StorageLocation(kind="container", id="x")),
        _ItemInstance(instance_id="d2", catalog_id="dagger",
                      location=StorageLocation(kind="container", id="x")),
    ]
    assert carried_weight_cn(spec, test_data) == 80 + 20


def test_stashed_container_contributes_zero(data):
    import copy
    from aose.engine.encumbrance import carried_weight_cn
    test_data = copy.deepcopy(data)
    test_data.items["backpack"] = Container(
        id="backpack", name="Backpack", category="containers",
        item_type="container", cost_gp=5, weight_cn=80, capacity_cn=400,
    )
    spec = _minimal_spec(ruleset=RuleSet(encumbrance="detailed"))
    spec.containers = [ContainerInstance(instance_id="x", catalog_id="backpack",
                                         location=StorageLocation(kind="stashed"))]
    spec.items = [
        _ItemInstance(instance_id="t1", catalog_id="torch",
                      location=StorageLocation(kind="container", id="x")),
        _ItemInstance(instance_id="t2", catalog_id="torch",
                      location=StorageLocation(kind="container", id="x")),
    ]
    assert carried_weight_cn(spec, test_data) == 0


def test_bag_of_holding_at_full_weighs_600(data):
    """Bag of Holding at 10 000 cn raw: 0 own + int(0.06 * 10000) = 600.
    Uses 1000 daggers (10 cn each) to produce 10 000 cn of contents."""
    import copy
    from aose.engine.encumbrance import carried_weight_cn
    test_data = copy.deepcopy(data)
    test_data.items["boh"] = Container(
        id="boh", name="Bag of Holding", category="miscellaneous_magic_items",
        item_type="container", cost_gp=0, weight_cn=0, capacity_cn=10000,
        weight_multiplier=0.06,
    )
    spec = _minimal_spec(ruleset=RuleSet(encumbrance="detailed"))
    spec.containers = [ContainerInstance(instance_id="x", catalog_id="boh",
                                         location=StorageLocation(kind="carried"))]
    spec.items = [
        _ItemInstance(instance_id=f"d{i}", catalog_id="dagger",
                      location=StorageLocation(kind="container", id="x"))
        for i in range(1000)
    ]
    assert carried_weight_cn(spec, test_data) == int(0.06 * 10000)


def test_equip_rejects_container_catalog_item():
    from aose.engine.equip import equip
    fake = _fake_container_data()
    spec = _minimal_spec()
    spec.items = [_ItemInstance(instance_id="bp1", catalog_id="backpack")]
    with pytest.raises(ValueError, match="not equippable"):
        equip(spec, "bp1", data=fake)


def test_containers_yaml_loads(data):
    assert "backpack" in data.items
    bp = data.items["backpack"]
    assert isinstance(bp, Container)
    assert bp.capacity_cn == 400


def test_bag_of_holding_loaded(data):
    assert "bag_of_holding" in data.items
    boh = data.items["bag_of_holding"]
    assert isinstance(boh, Container)
    assert boh.capacity_cn == 10000
    assert boh.weight_multiplier == 0.06
    assert boh.category == "miscellaneous_magic_items"


def test_shop_categories_includes_adventuring_gear_and_magic(data):
    from aose.engine.shop import shop_categories
    cats = {c.id for c in shop_categories(data)}
    assert "adventuring_gear" in cats       # containers now live here
    assert "miscellaneous_magic_items" in cats


# â”€â”€ HTTP routes: /buy and /add for container catalog items â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from tests.settings_helpers import use_ruleset
from aose.web.app import create_app


def _make_client(tmp_path, ruleset=None):
    characters_dir = tmp_path / "characters"
    drafts_dir = tmp_path / "drafts"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir(parents=True)
    settings_path = tmp_path / "settings.json"
    use_ruleset(settings_path, ruleset or RuleSet())
    app = create_app(
        data_dir=DATA_DIR, characters_dir=characters_dir,
        drafts_dir=drafts_dir, examples_dir=examples_dir,
        settings_path=settings_path,
    )
    client = TestClient(app, follow_redirects=False)
    client._characters_dir = characters_dir
    client._drafts_dir = drafts_dir
    return client


from aose.models.storage import CoinStack as _CoinStack


def _seed_character(client, gold=100, inventory=None, containers=None) -> str:
    coins = [_CoinStack(denom="gp", count=gold)] if gold else []
    items = [_ItemInstance(instance_id=_iid(cid), catalog_id=cid)
             for cid in (inventory or [])]
    spec = _minimal_spec(
        coins=coins,
        items=items,
        containers=list(containers or []),
    )
    save_character("test", spec, client._characters_dir)
    return "test"


def _carried_items(spec):
    """Catalog IDs of non-enchanted carried items."""
    return [i.catalog_id for i in spec.items
            if i.location.kind == "carried" and i.enchantment_id is None]


def _container_items(spec, container_iid):
    """Catalog IDs of items in the named container."""
    return [i.catalog_id for i in spec.items
            if i.location.kind == "container" and i.location.id == container_iid]


def _spec_iid(spec, catalog_id, kind="carried", container_id=None):
    """Instance id of the first item at the given location with given catalog id."""
    return next(
        i.instance_id for i in spec.items
        if i.catalog_id == catalog_id
        and i.location.kind == kind
        and (container_id is None or i.location.id == container_id)
    )


def test_sheet_buy_creates_container_instance(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client, gold=20)
    r = acquire_item(client, "/character/test", "backpack", mode="buy")
    assert r.status_code == 303
    spec = load_character("test", client._characters_dir)
    assert _gp(spec) == 15  # 20 - 5
    # Container is in spec.containers, NOT in items
    assert _carried_items(spec) == []
    assert len(spec.containers) == 1
    assert spec.containers[0].catalog_id == "backpack"
    assert spec.containers[0].location.kind == "carried"


def test_sheet_add_creates_container_instance_without_gold_deduction(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client, gold=20)
    r = acquire_item(client, "/character/test", "bag_of_holding", mode="add")
    assert r.status_code == 303
    spec = load_character("test", client._characters_dir)
    assert _gp(spec) == 20  # unchanged
    assert len(spec.containers) == 1
    assert spec.containers[0].catalog_id == "bag_of_holding"


def test_sheet_buy_regular_item_still_uses_inventory(tmp_path):
    """Non-container Buy is unchanged."""
    client = _make_client(tmp_path)
    _seed_character(client, gold=20)
    r = acquire_item(client, "/character/test", "sword", mode="buy")
    assert r.status_code == 303
    spec = load_character("test", client._characters_dir)
    assert any(i.catalog_id == "sword" and i.location.kind == "carried" for i in spec.items)
    assert spec.containers == []


# â”€â”€ Wizard /buy and /add for container catalog items â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

from aose.characters import load_draft, save_draft


def _walk_to_equipment(client):
    r = client.get("/wizard/new")
    draft_id = r.headers["location"].split("/")[2]
    client.post(f"/wizard/{draft_id}/rules", data={
        "ability_roll_method": "3d6_in_order", "encumbrance": "basic",
        "demihumans": "race_and_class",
        "demihuman_level_limits": "on",
        "demihuman_class_restrictions": "on",
    })
    draft = load_draft(draft_id, client._drafts_dir)
    draft["abilities"] = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 10}
    save_draft(draft_id, draft, client._drafts_dir)
    client.post(f"/wizard/{draft_id}/abilities", data={})
    client.post(f"/wizard/{draft_id}/race", data={"race_id": "dwarf"})
    client.post(f"/wizard/{draft_id}/class", data={"class_id": "fighter"})
    client.post(f"/wizard/{draft_id}/adjust", data={})
    client.post(f"/wizard/{draft_id}/hp/roll")
    client.post(f"/wizard/{draft_id}/hp")
    client.post(f"/wizard/{draft_id}/identity", data={"name": "Tester", "alignment": "law"})
    client.get(f"/wizard/{draft_id}/equipment")
    return draft_id


def test_wizard_buy_creates_container_in_draft(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _walk_to_equipment(client)
    draft = load_draft(draft_id, client._drafts_dir)
    draft["gold"] = 100
    save_draft(draft_id, draft, client._drafts_dir)
    r = acquire_item(client, f"/wizard/{draft_id}", "backpack", mode="buy")
    assert r.status_code == 303
    draft = load_draft(draft_id, client._drafts_dir)
    assert len(draft["containers"]) == 1
    assert draft["containers"][0]["catalog_id"] == "backpack"
    assert draft["gold"] == 95



def _wiz_add(client, draft_id, item_id):
    """Put ``item_id`` into a wizard draft (buying it; the wizard has no free add)."""
    draft = load_draft(draft_id, client._drafts_dir)
    draft["gold"] = max(draft.get("gold", 0), 200)
    save_draft(draft_id, draft, client._drafts_dir)
    r = acquire_item(client, f"/wizard/{draft_id}", item_id, mode="buy")
    assert r.status_code == 303, r.text
    return r


def _move_into_container(client, char_id, instance_id, item_id):
    return client.post(f"/character/{char_id}/inventory/move", data={
        "category": "item", "item_id": item_id,
        "src_kind": "carried",
        "dest_kind": "container", "dest_id": instance_id,
    })


def _take_out_of_container(client, char_id, instance_id, item_id):
    return client.post(f"/character/{char_id}/inventory/move", data={
        "category": "item", "item_id": item_id,
        "src_kind": "container", "src_id": instance_id,
        "dest_kind": "carried",
    })


def test_sheet_stow_endpoint(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client, gold=0, inventory=["torch"])
    acquire_item(client, "/character/test", "backpack", mode="add")
    spec = load_character("test", client._characters_dir)
    bp_iid = spec.containers[0].instance_id
    torch_iid = _spec_iid(spec, "torch")
    r = _move_into_container(client, "test", bp_iid, torch_iid)
    assert r.status_code == 303
    spec = load_character("test", client._characters_dir)
    assert _carried_items(spec) == []
    assert _container_items(spec, bp_iid) == ["torch"]


def test_sheet_take_out_endpoint(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client)
    acquire_item(client, "/character/test", "backpack", mode="add")
    spec = load_character("test", client._characters_dir)
    bp_iid = spec.containers[0].instance_id
    acquire_item(client, "/character/test", "torch", mode="add")
    spec = load_character("test", client._characters_dir)
    torch_iid = _spec_iid(spec, "torch")
    _move_into_container(client, "test", bp_iid, torch_iid)
    spec = load_character("test", client._characters_dir)
    torch_iid = _spec_iid(spec, "torch", kind="container", container_id=bp_iid)
    r = _take_out_of_container(client, "test", bp_iid, torch_iid)
    assert r.status_code == 303
    spec = load_character("test", client._characters_dir)
    assert any(i.catalog_id == "torch" and i.location.kind == "carried" for i in spec.items)
    assert _container_items(spec, bp_iid) == []


def test_sheet_stow_rejects_full_container(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client)
    acquire_item(client, "/character/test", "sack_small", mode="add")
    spec = load_character("test", client._characters_dir)
    sack_iid = spec.containers[0].instance_id
    # 20 daggers at 10 cn = 200 cn = sack_small capacity
    for _ in range(20):
        acquire_item(client, "/character/test", "dagger", mode="add")
        spec = load_character("test", client._characters_dir)
        dag_iid = _spec_iid(spec, "dagger")
        _move_into_container(client, "test", sack_iid, dag_iid)
    acquire_item(client, "/character/test", "dagger", mode="add")
    spec = load_character("test", client._characters_dir)
    dag_iid = _spec_iid(spec, "dagger")
    r = _move_into_container(client, "test", sack_iid, dag_iid)
    assert r.status_code == 400
    assert "full" in r.text.lower()


def _wiz_carried_items(draft):
    return [i["catalog_id"] for i in draft.get("items", [])
            if i.get("location", {}).get("kind") == "carried"
            and i.get("enchantment_id") is None]


def _wiz_container_items(draft, container_iid):
    return [i["catalog_id"] for i in draft.get("items", [])
            if i.get("location", {}).get("kind") == "container"
            and i.get("location", {}).get("id") == container_iid]


def _wiz_iid(draft, catalog_id, kind="carried", container_id=None):
    return next(
        i["instance_id"] for i in draft.get("items", [])
        if i.get("catalog_id") == catalog_id
        and i.get("location", {}).get("kind") == kind
        and (container_id is None or i.get("location", {}).get("id") == container_id)
    )


def test_wizard_stow_endpoint(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _walk_to_equipment(client)
    _wiz_add(client, draft_id, "backpack")
    _wiz_add(client, draft_id, "torch")
    draft = load_draft(draft_id, client._drafts_dir)
    bp_iid = draft["containers"][0]["instance_id"]
    torch_iid = _wiz_iid(draft, "torch")
    r = _wiz_move_into_container(client, draft_id, bp_iid, torch_iid)
    assert r.status_code == 303
    draft = load_draft(draft_id, client._drafts_dir)
    assert _wiz_carried_items(draft) == []
    assert _wiz_container_items(draft, bp_iid) == ["torch"]


def test_wizard_take_out_endpoint(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _walk_to_equipment(client)
    _wiz_add(client, draft_id, "backpack")
    _wiz_add(client, draft_id, "torch")
    draft = load_draft(draft_id, client._drafts_dir)
    bp_iid = draft["containers"][0]["instance_id"]
    torch_iid = _wiz_iid(draft, "torch")
    _wiz_move_into_container(client, draft_id, bp_iid, torch_iid)
    draft = load_draft(draft_id, client._drafts_dir)
    torch_iid = _wiz_iid(draft, "torch", kind="container", container_id=bp_iid)
    r = _wiz_take_out_of_container(client, draft_id, bp_iid, torch_iid)
    assert r.status_code == 303
    draft = load_draft(draft_id, client._drafts_dir)
    assert any(i.get("catalog_id") == "torch" and i.get("location", {}).get("kind") == "carried"
               for i in draft.get("items", []))
    assert _wiz_container_items(draft, bp_iid) == []


def _move_container_route(client, char_id, instance_id, dest_kind):
    return client.post(f"/character/{char_id}/inventory/move", data={
        "category": "container", "instance_id": instance_id,
        "dest_kind": dest_kind,
    })


def _wiz_move_into_container(client, draft_id, instance_id, item_id):
    return client.post(f"/wizard/{draft_id}/inventory/move", data={
        "category": "item", "item_id": item_id,
        "src_kind": "carried",
        "dest_kind": "container", "dest_id": instance_id,
    })


def _wiz_take_out_of_container(client, draft_id, instance_id, item_id):
    return client.post(f"/wizard/{draft_id}/inventory/move", data={
        "category": "item", "item_id": item_id,
        "src_kind": "container", "src_id": instance_id,
        "dest_kind": "carried",
    })


def _wiz_move_container(client, draft_id, instance_id, dest_kind):
    return client.post(f"/wizard/{draft_id}/inventory/move", data={
        "category": "container", "instance_id": instance_id,
        "dest_kind": dest_kind,
    })


def test_sheet_stash_container_flips_state(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client)
    acquire_item(client, "/character/test", "backpack", mode="add")
    spec = load_character("test", client._characters_dir)
    instance_id = spec.containers[0].instance_id
    r = _move_container_route(client, "test", instance_id, "stashed")
    assert r.status_code == 303
    spec = load_character("test", client._characters_dir)
    assert spec.containers[0].location.kind == "stashed"


def test_sheet_unstash_container_flips_state(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client)
    acquire_item(client, "/character/test", "backpack", mode="add")
    spec = load_character("test", client._characters_dir)
    instance_id = spec.containers[0].instance_id
    _move_container_route(client, "test", instance_id, "stashed")
    r = _move_container_route(client, "test", instance_id, "carried")
    assert r.status_code == 303
    spec = load_character("test", client._characters_dir)
    assert spec.containers[0].location.kind == "carried"


def test_sheet_remove_container_drop_clears_contents(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client, gold=0)
    acquire_item(client, "/character/test", "backpack", mode="add")
    spec = load_character("test", client._characters_dir)
    bp_iid = spec.containers[0].instance_id
    acquire_item(client, "/character/test", "torch", mode="add")
    spec = load_character("test", client._characters_dir)
    torch_iid = _spec_iid(spec, "torch")
    _move_into_container(client, "test", bp_iid, torch_iid)
    r = client.post("/character/test/equipment/remove-container", data={
        "instance_id": bp_iid, "mode": "drop",
    })
    assert r.status_code == 303
    spec = load_character("test", client._characters_dir)
    assert spec.containers == []
    assert _carried_items(spec) == []
    assert _gp(spec) == 0


def test_sheet_remove_container_sell_non_empty_returns_400(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client)
    acquire_item(client, "/character/test", "backpack", mode="add")
    spec = load_character("test", client._characters_dir)
    bp_iid = spec.containers[0].instance_id
    acquire_item(client, "/character/test", "torch", mode="add")
    spec = load_character("test", client._characters_dir)
    torch_iid = _spec_iid(spec, "torch")
    _move_into_container(client, "test", bp_iid, torch_iid)
    r = client.post("/character/test/equipment/remove-container", data={
        "instance_id": bp_iid, "mode": "sell",
    })
    assert r.status_code == 400


def test_sheet_remove_container_sell_empty_refunds_half(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client, gold=0)
    acquire_item(client, "/character/test", "backpack", mode="add")
    spec = load_character("test", client._characters_dir)
    instance_id = spec.containers[0].instance_id
    r = client.post("/character/test/equipment/remove-container", data={
        "instance_id": instance_id, "mode": "sell",
    })
    assert r.status_code == 303
    spec = load_character("test", client._characters_dir)
    assert spec.containers == []
    assert _gp(spec) == 2  # 5 // 2


# â”€â”€ Wizard container routes: stash-container, remove-container â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def test_wizard_stash_container_endpoint(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _walk_to_equipment(client)
    _wiz_add(client, draft_id, "backpack")
    draft = load_draft(draft_id, client._drafts_dir)
    instance_id = draft["containers"][0]["instance_id"]
    r = _wiz_move_container(client, draft_id, instance_id, "stashed")
    assert r.status_code == 303
    draft = load_draft(draft_id, client._drafts_dir)
    assert draft["containers"][0]["location"]["kind"] == "stashed"


def test_wizard_remove_container_drop_clears_contents(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _walk_to_equipment(client)
    _wiz_add(client, draft_id, "backpack")
    _wiz_add(client, draft_id, "torch")
    draft = load_draft(draft_id, client._drafts_dir)
    bp_iid = draft["containers"][0]["instance_id"]
    torch_iid = _wiz_iid(draft, "torch")
    _wiz_move_into_container(client, draft_id, bp_iid, torch_iid)
    r = client.post(f"/wizard/{draft_id}/equipment/remove-container", data={
        "instance_id": bp_iid, "mode": "drop",
    })
    assert r.status_code == 303
    draft = load_draft(draft_id, client._drafts_dir)
    assert draft["containers"] == []
    assert _wiz_carried_items(draft) == []


def test_wizard_single_move_route_moves_item(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _walk_to_equipment(client)
    _wiz_add(client, draft_id, "torch")
    _wiz_add(client, draft_id, "backpack")
    draft = load_draft(draft_id, client._drafts_dir)
    bp_iid = draft["containers"][0]["instance_id"]
    torch_iid = _wiz_iid(draft, "torch")
    r = client.post(f"/wizard/{draft_id}/inventory/move", data={
        "category": "item", "item_id": torch_iid,
        "src_kind": "carried", "src_id": "",
        "dest_kind": "container", "dest_id": bp_iid,
    })
    assert r.status_code == 303
    draft = load_draft(draft_id, client._drafts_dir)
    assert _wiz_carried_items(draft) == []
    assert _wiz_container_items(draft, bp_iid) == ["torch"]


def test_wizard_old_move_item_route_is_gone(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _walk_to_equipment(client)
    _wiz_add(client, draft_id, "torch")
    r = client.post(f"/wizard/{draft_id}/equipment/move-item", data={
        "item_id": "torch", "src_kind": "carried", "dest_kind": "stashed"})
    assert r.status_code == 404


def test_wizard_deleted_stash_unstash_routes_are_gone(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _walk_to_equipment(client)
    _wiz_add(client, draft_id, "torch")
    r = client.post(f"/wizard/{draft_id}/equipment/stash", data={"item_id": "torch"})
    assert r.status_code == 404
    r = client.post(f"/wizard/{draft_id}/equipment/unstash", data={"item_id": "torch"})
    assert r.status_code == 404


def test_wizard_deleted_stow_take_out_routes_are_gone(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _walk_to_equipment(client)
    _wiz_add(client, draft_id, "backpack")
    draft = load_draft(draft_id, client._drafts_dir)
    instance_id = draft["containers"][0]["instance_id"]
    _wiz_add(client, draft_id, "torch")
    r = client.post(f"/wizard/{draft_id}/equipment/stow",
                    data={"instance_id": instance_id, "item_id": "torch"})
    assert r.status_code == 404
    r = client.post(f"/wizard/{draft_id}/equipment/take-out",
                    data={"instance_id": instance_id, "item_id": "torch"})
    assert r.status_code == 404


def test_wizard_deleted_stash_unstash_container_routes_are_gone(tmp_path):
    client = _make_client(tmp_path)
    draft_id = _walk_to_equipment(client)
    _wiz_add(client, draft_id, "backpack")
    draft = load_draft(draft_id, client._drafts_dir)
    instance_id = draft["containers"][0]["instance_id"]
    r = client.post(f"/wizard/{draft_id}/equipment/stash-container",
                    data={"instance_id": instance_id})
    assert r.status_code == 404
    r = client.post(f"/wizard/{draft_id}/equipment/unstash-container",
                    data={"instance_id": instance_id})
    assert r.status_code == 404


def test_sheet_deleted_stash_unstash_routes_are_gone(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client)
    acquire_item(client, "/character/test", "torch", mode="add")
    r = client.post("/character/test/equipment/stash", data={"item_id": "torch"})
    assert r.status_code == 404
    r = client.post("/character/test/equipment/unstash", data={"item_id": "torch"})
    assert r.status_code == 404


def test_sheet_deleted_stow_take_out_routes_are_gone(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client)
    acquire_item(client, "/character/test", "backpack", mode="add")
    spec = load_character("test", client._characters_dir)
    instance_id = spec.containers[0].instance_id
    acquire_item(client, "/character/test", "torch", mode="add")
    r = client.post("/character/test/equipment/stow",
                    data={"instance_id": instance_id, "item_id": "torch"})
    assert r.status_code == 404
    r = client.post("/character/test/equipment/take-out",
                    data={"instance_id": instance_id, "item_id": "torch"})
    assert r.status_code == 404


def test_sheet_deleted_stash_unstash_container_routes_are_gone(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client)
    acquire_item(client, "/character/test", "backpack", mode="add")
    spec = load_character("test", client._characters_dir)
    instance_id = spec.containers[0].instance_id
    r = client.post("/character/test/equipment/stash-container",
                    data={"instance_id": instance_id})
    assert r.status_code == 404
    r = client.post("/character/test/equipment/unstash-container",
                    data={"instance_id": instance_id})
    assert r.status_code == 404


def test_sheet_renders_container_row_with_capacity_badge(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client)
    acquire_item(client, "/character/test", "backpack", mode="add")
    spec = load_character("test", client._characters_dir)
    instance_id = spec.containers[0].instance_id
    r = client.get("/character/test")
    assert r.status_code == 200
    assert f'id="modal-container-{instance_id}"' in r.text
    assert "Backpack" in r.text
    assert "0 / 400" in r.text  # capacity badge in container modal
    # Move control appears on loose carried items (covers stow-to-container as a destination)
    acquire_item(client, "/character/test", "torch", mode="add")
    r = client.get("/character/test")
    assert 'action="/character/test/inventory/move"' in r.text


def test_sheet_renders_container_contents_after_stow(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client)
    acquire_item(client, "/character/test", "backpack", mode="add")
    spec = load_character("test", client._characters_dir)
    bp_iid = spec.containers[0].instance_id
    acquire_item(client, "/character/test", "torch", mode="add")
    spec = load_character("test", client._characters_dir)
    torch_iid = _spec_iid(spec, "torch")
    _move_into_container(client, "test", bp_iid, torch_iid)
    r = client.get("/character/test")
    assert "Torch" in r.text  # item appears in rendered container contents


def test_wizard_containers_persist_through_finalize(tmp_path):
    """The core regression: containers added in the wizard must survive
    finalization into the saved CharacterSpec."""
    client = _make_client(tmp_path)
    draft_id = _walk_to_equipment(client)
    # Spend enough gold to buy a backpack
    draft = load_draft(draft_id, client._drafts_dir)
    draft["gold"] = 100
    save_draft(draft_id, draft, client._drafts_dir)

    acquire_item(client, f"/wizard/{draft_id}", "backpack", mode="buy")
    draft = load_draft(draft_id, client._drafts_dir)
    bp_iid = draft["containers"][0]["instance_id"]
    # Add a torch and stow it inside
    _wiz_add(client, draft_id, "torch")
    draft = load_draft(draft_id, client._drafts_dir)
    torch_iid = _wiz_iid(draft, "torch")
    _wiz_move_into_container(client, draft_id, bp_iid, torch_iid)

    # Submit equipment step, then finalize
    client.post(f"/wizard/{draft_id}/equipment")
    r = client.post(f"/wizard/{draft_id}/finalize")
    assert r.status_code == 303
    char_id = r.headers["location"].split("/")[-1]
    spec = load_character(char_id, client._characters_dir)

    # The bug being regression-tested: containers were silently dropped.
    assert len(spec.containers) == 1, "containers must survive finalization"
    assert spec.containers[0].catalog_id == "backpack"
    assert _container_items(spec, bp_iid) == ["torch"]


def test_sheet_container_row_collapse_button_present(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client)
    acquire_item(client, "/character/test", "backpack", mode="add")
    r = client.get("/character/test")
    assert 'data-modal="modal-container-' in r.text


def test_sheet_print_only_lists_container_contents(tmp_path):
    client = _make_client(tmp_path)
    _seed_character(client)
    acquire_item(client, "/character/test", "backpack", mode="add")
    spec = load_character("test", client._characters_dir)
    bp_iid = spec.containers[0].instance_id
    acquire_item(client, "/character/test", "torch", mode="add")
    spec = load_character("test", client._characters_dir)
    torch_iid = _spec_iid(spec, "torch")
    _move_into_container(client, "test", bp_iid, torch_iid)
    r = client.get("/character/test")
    # The print-only block names the container and its contents
    assert "Backpack" in r.text
    assert "Torch" in r.text


# ── Post-cleanup data shape ──────────────────────────────────────────────────

def test_table_containers_are_adventuring_gear_category(data):
    for cid, cap in (("backpack", 400), ("sack_small", 200), ("sack_large", 600)):
        item = data.items[cid]
        assert isinstance(item, Container)
        assert item.category == "adventuring_gear"
        assert item.capacity_cn == cap


def test_bag_of_holding_still_a_container(data):
    boh = data.items["bag_of_holding"]
    assert isinstance(boh, Container)
    assert boh.magic is True
    assert boh.capacity_cn == 10000


def test_dropped_and_renamed_ids_absent(data):
    # "bedroll" and "saddle_bags" are now valid items; only the other legacy stubs remain absent
    for gone in ("candle", "iron_spikes", "wine_skin"):
        assert gone not in data.items


def test_gear_bundle_counts(data):
    assert data.items["torch"].bundle_count == 6
    assert data.items["iron_spike"].bundle_count == 12
    assert data.items["iron_rations"].bundle_count == 7
    assert data.items["standard_rations"].bundle_count == 7
    assert data.items["wine_pint"].bundle_count == 2
    assert data.items["crowbar"].bundle_count == 1


def test_containers_yaml_deleted():
    assert not (game_dir("ose") / "equipment" / "containers.yaml").exists()
