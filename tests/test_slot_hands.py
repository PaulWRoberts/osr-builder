import pytest

from aose.engine import equip
from aose.engine import party_stash as ps
from aose.engine.equip import WieldError
from aose.engine.storage import StorageError, move_container, use_as_container
from aose.models import PartyStash, Retainer
from aose.models.storage import StorageLocation
from tests.acquire_helpers import add_free_item
from tests.slot_helpers import CARRIED, dw, hero, item, ose, pack


def test_dw_sack_in_use_takes_a_hand():
    data = dw()
    spec = hero(data, items=[item("two_handed_sword")], containers=[pack("sack_small", "sk")])
    with pytest.raises(WieldError, match="Both hands are full"):
        equip.equip(spec, spec.items[0].instance_id, data=data)
    spec = hero(data, items=[item("sword"), item("shield")], containers=[pack("sack_small", "sk")])
    equip.equip(spec, spec.items[0].instance_id, data=data)             # sword + sack
    with pytest.raises(WieldError):
        equip.equip(spec, spec.items[1].instance_id, data=data)         # a third hand


def test_backpacks_and_other_modes_take_no_hand():
    data = dw()
    for spec in (hero(data, items=[item("two_handed_sword")], containers=[pack("backpack", "bp")]),
                 hero(data, encumbrance="detailed", items=[item("two_handed_sword")],
                      containers=[pack("sack_small", "sk")])):
        equip.equip(spec, spec.items[0].instance_id, data=data)
        assert spec.items[0].equip == "main_hand"


def test_ose_sacks_take_no_hand():                  # CC2 has no such rule
    data = ose()
    spec = hero(data, items=[item("two_handed_sword")], containers=[pack("sack_small", "sk")])
    equip.equip(spec, spec.items[0].instance_id, data=data)
    assert spec.items[0].equip == "main_hand"


def test_sack_acquired_with_full_hands_lands_loose():   # Review Focus 4
    data = dw()
    spec = hero(data, items=[item("two_handed_sword", equip="main_hand")])
    add_free_item(spec, "sack_small", data)
    assert spec.containers == []
    assert [i.location for i in spec.items if i.catalog_id == "sack_small"] == [CARRIED]
    with pytest.raises(StorageError, match="No free hand"):
        use_as_container(spec, CARRIED, "sack_small", data)
    spec.items[0].equip = None
    use_as_container(spec, CARRIED, "sack_small", data)
    assert [c.catalog_id for c in spec.containers] == ["sack_small"]


def test_a_sack_put_into_use_at_the_stash_needs_no_hand():
    data = dw()
    stash = StorageLocation(kind="stashed")
    spec = hero(data, items=[item("two_handed_sword", equip="main_hand"), item("sack_small", at=stash)])
    use_as_container(spec, stash, "sack_small", data)
    assert [c.location for c in spec.containers] == [stash]


def test_using_one_of_two_loose_sacks_keeps_the_other():
    data = dw()
    spec = hero(data, items=[item("two_handed_sword", equip="main_hand")])
    add_free_item(spec, "sack_small", data)
    add_free_item(spec, "sack_small", data)
    assert [i.count for i in spec.items if i.catalog_id == "sack_small"] == [2]
    spec.items[0].equip = None
    use_as_container(spec, CARRIED, "sack_small", data)
    assert len(spec.containers) == 1
    assert [i.count for i in spec.items if i.catalog_id == "sack_small"] == [1]


def test_moving_a_sack_to_carried_needs_a_free_hand():     # audit M7
    data = dw()
    stash = StorageLocation(kind="stashed")
    spec = hero(data, items=[item("two_handed_sword", equip="main_hand")],
                containers=[pack("sack_small", "sk", at=stash)])
    with pytest.raises(StorageError, match="No free hand"):
        move_container(spec, "sk", CARRIED, data)
    spec.items[0].equip = None
    move_container(spec, "sk", CARRIED, data)
    assert spec.containers[0].location == CARRIED


def test_first_sack_takes_the_last_free_hand_second_lands_loose():
    data = dw()
    spec = hero(data, items=[item("sword", equip="main_hand")])
    add_free_item(spec, "sack_small", data)
    add_free_item(spec, "sack_small", data)
    assert len(spec.containers) == 1
    assert [i.count for i in spec.items if i.catalog_id == "sack_small"] == [1]


def test_party_stash_withdraw_of_a_sack_to_carried_needs_a_free_hand():   # review I2
    data = dw()
    spec = hero(data, items=[item("two_handed_sword", equip="main_hand")])
    stash = PartyStash(containers=[pack("sack_small", "sk", at=ps.TOP)])
    with pytest.raises(StorageError, match="No free hand"):
        ps.withdraw(spec, stash, "container", "sk", CARRIED, data=data)
    assert [c.instance_id for c in stash.containers] == ["sk"] and spec.containers == []
    assert equip.free_hands(spec, data) == 0
    ps.withdraw(spec, stash, "container", "sk", StorageLocation(kind="stashed"), data=data)
    spec.items[0].equip = None
    stash = PartyStash(containers=[pack("sack_small", "sk2", at=ps.TOP)])
    ps.withdraw(spec, stash, "container", "sk2", CARRIED, data=data)
    assert equip.free_hands(spec, data) == 1


def _with_retainer(data, pc_items=(), pc_containers=(), ret_items=(), ret_containers=()):
    spec = hero(data, items=pc_items, containers=pc_containers)
    sten = hero(data, name="Sten", items=ret_items, containers=ret_containers)
    spec.retainers = [Retainer(id="r1", spec=sten, loyalty=7)]
    return spec


def test_a_sack_from_a_retainer_needs_a_free_hand_on_the_pc():    # review M7 (Ruling A49)
    data = dw()
    spec = _with_retainer(data, pc_items=[item("two_handed_sword", equip="main_hand")],
                          ret_containers=[pack("sack_small", "sk")])
    with pytest.raises(StorageError, match="No free hand"):
        move_container(spec, "sk", CARRIED, data)
    assert [c.instance_id for c in spec.retainers[0].spec.containers] == ["sk"]
    spec.items[0].equip = None
    move_container(spec, "sk", CARRIED, data)
    assert [c.instance_id for c in spec.containers] == ["sk"]


def test_a_sack_handed_to_a_retainer_needs_a_free_hand_on_the_retainer():   # review M7
    data = dw()
    to_sten = StorageLocation(kind="retainer", id="r1")
    spec = _with_retainer(data, pc_containers=[pack("sack_small", "sk")],
                          ret_items=[item("two_handed_sword", equip="main_hand")])
    with pytest.raises(StorageError, match="No free hand"):
        move_container(spec, "sk", to_sten, data)
    assert [c.instance_id for c in spec.containers] == ["sk"]
    spec.retainers[0].spec.items[0].equip = None
    move_container(spec, "sk", to_sten, data)
    assert [c.instance_id for c in spec.retainers[0].spec.containers] == ["sk"]


def test_a_retainer_in_another_mode_takes_a_sack_with_full_hands():
    data = dw()
    spec = _with_retainer(data, pc_containers=[pack("sack_small", "sk")],
                          ret_items=[item("two_handed_sword", equip="main_hand")])
    spec.retainers[0].spec.ruleset = spec.ruleset.model_copy(update={"encumbrance": "detailed"})
    move_container(spec, "sk", StorageLocation(kind="retainer", id="r1"), data)
    assert [c.instance_id for c in spec.retainers[0].spec.containers] == ["sk"]
