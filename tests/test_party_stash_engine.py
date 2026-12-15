"""Party stash engine: things move whole between a character and the stash."""
from collections import Counter

import pytest

from aose.data.loader import GameData
from aose.engine import party_stash as ps
from aose.models import CharacterSpec, ClassEntry, PartyStash, Retainer
from aose.models.storage import StorageLocation as L
from aose.paths import game_dir

CARRIED, STASHED, TOP = L(kind="carried"), L(kind="stashed"), ps.TOP


@pytest.fixture(scope="module")
def data():
    return GameData.load(game_dir("ose"))


def pc(**kw):
    return CharacterSpec(
        name="Hero", race_id="human", alignment="neutral",
        abilities={a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])], **kw)


def inventory(world) -> Counter:
    """Everything a world holds, as comparable keys (location-free)."""
    out = Counter()
    for i in world.items:
        out[("item", i.catalog_id, i.enchantment_id, i.identified, i.appearance)] += i.count
    for m in world.magic_items:
        out[("magic", m.catalog_id, m.identified, m.charges_remaining)] += 1
    for c in world.containers:
        out[("container", c.catalog_id)] += 1
    for c in world.coins:
        out[("coin", c.denom)] += c.count
    for g in world.gems:
        out[("gem", g.value, g.label)] += g.count
    for j in world.jewellery:
        out[("jewel", j.value, j.label)] += 1
    for s in world.spell_sources:
        out[("source", s.kind, s.name)] += 1
    return out


def total(spec, stash):
    return inventory(spec) + inventory(stash)


def test_partial_stack_round_trip_conserves_count(data):
    spec = pc(items=[{"instance_id": "arr", "catalog_id": "arrow", "count": 20}])
    stash = PartyStash()
    before = total(spec, stash)
    assert ps.deposit(spec, stash, "item", "arr", count=5, data=data).startswith("5 × Arrow")
    assert spec.items[0].count == 15 and stash.items[0].count == 5
    assert stash.items[0].location == TOP
    ps.deposit(spec, stash, "item", "arr", count=5, data=data)
    assert len(stash.items) == 1 and stash.items[0].count == 10   # merged
    ps.withdraw(spec, stash, "item", stash.items[0].instance_id, CARRIED, count=10, data=data)
    assert stash.items == [] and spec.items[0].count == 20
    assert total(spec, stash) == before


def test_equipped_weapon_is_unequipped_and_unloaded(data):
    spec = pc(items=[
        {"instance_id": "bow", "catalog_id": "short_bow", "equip": "main_hand", "loaded_ammo_id": "arr"},
        {"instance_id": "arr", "catalog_id": "arrow", "count": 3}])
    stash = PartyStash()
    ps.deposit(spec, stash, "item", "bow", data=data)
    assert stash.items[0].equip is None and stash.items[0].loaded_ammo_id is None
    ps.withdraw(spec, stash, "item", "bow", CARRIED, data=data)
    assert next(i for i in spec.items if i.catalog_id == "short_bow").equip is None


def test_depositing_loaded_ammo_unloads_the_launcher(data):
    spec = pc(items=[
        {"instance_id": "bow", "catalog_id": "short_bow", "equip": "main_hand", "loaded_ammo_id": "arr"},
        {"instance_id": "arr", "catalog_id": "arrow", "count": 3}])
    ps.deposit(spec, PartyStash(), "item", "arr", data=data)
    assert spec.items[0].loaded_ammo_id is None


def test_unidentified_stack_stays_unidentified_and_apart(data):
    spec = pc(items=[
        {"instance_id": "unk", "catalog_id": "potion_healing", "count": 3,
         "identified": False, "appearance": "Murky green vial"},
        {"instance_id": "known", "catalog_id": "potion_healing", "count": 1}])
    stash = PartyStash()
    summary = ps.deposit(spec, stash, "item", "unk", count=2, data=data)
    assert "Healing" not in summary and "Murky green vial" in summary
    ps.deposit(spec, stash, "item", "known", data=data)
    assert sorted((i.identified, i.count) for i in stash.items) == [(False, 2), (True, 1)]
    unk = next(i for i in stash.items if not i.identified)
    ps.withdraw(spec, stash, "item", unk.instance_id, CARRIED, count=1, data=data)
    back = sorted((i.identified, i.appearance, i.count) for i in spec.items)
    assert back == [(False, "Murky green vial", 2)]
    assert sorted((i.identified, i.count) for i in stash.items) == [(False, 1), (True, 1)]


def test_magic_item_keeps_charges_and_identification(data):
    spec = pc(magic_items=[{"instance_id": "ring", "catalog_id": "ring_protection_plus_1",
                            "equipped": True, "identified": False, "charges_remaining": 2,
                            "charges_max": 5}])
    stash = PartyStash()
    ps.deposit(spec, stash, "magic", "ring", data=data)
    moved = stash.magic_items[0]
    assert (moved.equipped, moved.identified, moved.charges_remaining) == (False, False, 2)
    other = pc()
    ps.withdraw(other, stash, "magic", "ring", STASHED, data=data)
    assert other.magic_items[0].identified is False and other.magic_items[0].location == STASHED


def test_container_carries_every_kind_of_content(data):
    pack = L(kind="container", id="pack")
    spec = pc(
        containers=[{"instance_id": "pack", "catalog_id": "backpack"}],
        items=[{"instance_id": "t", "catalog_id": "torch", "count": 2, "location": pack.model_dump()}],
        magic_items=[{"instance_id": "ring", "catalog_id": "ring_protection_plus_1",
                      "location": pack.model_dump()}],
        coins=[{"denom": "gp", "count": 30, "location": pack.model_dump()},
               {"denom": "gp", "count": 5}],
        gems=[{"instance_id": "g", "value": 50, "count": 2, "location": pack.model_dump()}],
        jewellery=[{"instance_id": "j", "value": 300, "location": pack.model_dump()}],
        spell_sources=[{"instance_id": "s", "kind": "scroll", "caster_type": "arcane",
                        "location": pack.model_dump()}])
    stash = PartyStash()
    before = total(spec, stash)
    assert "with 6 things inside" in ps.deposit(spec, stash, "container", "pack", data=data)
    assert spec.containers == [] and spec.items == [] and spec.coins[0].count == 5
    assert total(spec, stash) == before
    assert stash.containers[0].location == TOP
    assert all(x.location == pack for x in [*stash.items, *stash.magic_items, *stash.coins,
                                             *stash.gems, *stash.jewellery, *stash.spell_sources])
    ps.withdraw(spec, stash, "container", "pack", CARRIED, data=data)
    assert stash == PartyStash() and total(spec, stash) == before


def test_coins_from_a_container_and_into_one(data):
    pack = L(kind="container", id="pack")
    spec = pc(containers=[{"instance_id": "pack", "catalog_id": "backpack"}],
              coins=[{"denom": "sp", "count": 40, "location": pack.model_dump()}])
    stash = PartyStash()
    ps.deposit(spec, stash, "coin", "sp", count=15, src=pack, data=data)
    assert stash.coins[0].count == 15 and spec.coins[0].count == 25
    ps.withdraw(spec, stash, "coin", "sp", pack, count=15, data=data)
    assert stash.coins == [] and spec.coins[0].count == 40


def test_gem_split_and_jewellery_and_scroll(data):
    spec = pc(gems=[{"instance_id": "g", "value": 100, "count": 4, "label": "Ruby"}],
              jewellery=[{"instance_id": "j", "value": 500, "label": "Torc"}],
              spell_sources=[{"instance_id": "s", "kind": "scroll", "caster_type": "divine", "name": "Prayers"}])
    stash = PartyStash()
    assert ps.deposit(spec, stash, "gem", "g", count=3, data=data) == "3 × Ruby"
    assert ps.deposit(spec, stash, "jewellery", "j", data=data) == "Torc"
    assert ps.deposit(spec, stash, "source", "s", data=data) == "Prayers"
    assert spec.gems[0].count == 1 and stash.gems[0].count == 3
    ps.withdraw(spec, stash, "gem", stash.gems[0].instance_id, CARRIED, count=3, data=data)
    assert stash.gems == [] and sum(g.count for g in spec.gems) == 4


def test_a_thing_already_taken_is_gone(data):
    stash = PartyStash(items=[{"instance_id": "rope", "catalog_id": "torch", "count": 1}])
    first, second = pc(), pc()
    ps.withdraw(first, stash, "item", "rope", CARRIED, data=data)
    with pytest.raises(ps.GoneError):
        ps.withdraw(second, stash, "item", "rope", CARRIED, data=data)
    assert second.items == []


def test_over_withdraw_of_a_stack_is_gone_and_changes_nothing(data):
    stash = PartyStash(coins=[{"denom": "gp", "count": 10, "location": {"kind": "stashed"}}])
    spec = pc()
    with pytest.raises(ps.GoneError):
        ps.withdraw(spec, stash, "coin", "gp", CARRIED, count=11, data=data)
    assert stash.coins[0].count == 10 and spec.coins == []


def test_refused_withdraw_changes_nothing(data):
    # A dog is not for storage: withdrawing onto it is refused whole.
    stash = PartyStash(coins=[{"denom": "gp", "count": 50, "location": {"kind": "stashed"}}])
    spec = pc(animals=[{"instance_id": "dog", "catalog_id": "hunting_dog"}])
    before = (spec.model_dump(), stash.model_dump())
    with pytest.raises(ps.StorageError):
        ps.withdraw(spec, stash, "coin", "gp", L(kind="animal", id="dog"), count=50, data=data)
    assert (spec.model_dump(), stash.model_dump()) == before


def test_over_capacity_withdraw_is_allowed(data):
    # Animals are soft-capped: past their load they cannot move, but take it.
    from aose.engine.companions import animal_status
    stash = PartyStash(coins=[{"denom": "gp", "count": 5000, "location": {"kind": "stashed"}}])
    spec = pc(animals=[{"instance_id": "mule", "catalog_id": "mule"}])
    ps.withdraw(spec, stash, "coin", "gp", L(kind="animal", id="mule"), count=5000, data=data)
    status = animal_status(spec, spec.animals[0], data)
    assert status.state == "over_capacity" and status.over_by_cn == 1000


def test_retainer_gear_cannot_be_deposited_or_received(data):
    hireling = pc(items=[{"instance_id": "sw", "catalog_id": "sword"}])
    spec = pc(retainers=[Retainer(id="r1", spec=hireling, loyalty=7)])
    stash = PartyStash(items=[{"instance_id": "t", "catalog_id": "torch"}])
    with pytest.raises(ps.PartyStashError):
        ps.deposit(spec, stash, "item", "sw", data=data)
    with pytest.raises(ps.PartyStashError):
        ps.withdraw(spec, stash, "item", "t", L(kind="retainer", id="r1"), data=data)
    assert len(stash.items) == 1 and len(spec.retainers[0].spec.items) == 1


def test_container_cannot_be_withdrawn_into_a_container(data):
    spec = pc(containers=[{"instance_id": "mine", "catalog_id": "backpack"}])
    stash = PartyStash(containers=[{"instance_id": "theirs", "catalog_id": "backpack",
                                    "location": {"kind": "stashed"}}])
    with pytest.raises(ps.PartyStashError):
        ps.withdraw(spec, stash, "container", "theirs", L(kind="container", id="mine"), data=data)


def test_stash_world_round_trip(data):
    stash = PartyStash(items=[{"instance_id": "t", "catalog_id": "torch", "location": {"kind": "stashed"}}])
    assert ps.stash_from_world(ps.stash_world(stash)) == stash


def test_stash_world_round_trips_possessions():
    stash = PartyStash(other_possessions=["deed", "old key"])
    assert ps.stash_from_world(ps.stash_world(stash)).other_possessions == ["deed", "old key"]


def test_old_stash_json_reads_with_no_possessions():
    assert PartyStash.model_validate_json('{"items": []}').other_possessions == []


def test_acquire_possession_into_stash(data):
    from aose.engine import acquire
    from aose.models.acquisition import AcquisitionLine
    stash = PartyStash()
    acquire.apply(stash, AcquisitionLine(kind="possession", text="Deed to the mill"), data)
    assert stash.other_possessions == ["Deed to the mill"]


def test_deposit_and_withdraw_possession_by_index_and_text(data):
    spec, stash = pc(other_possessions=["old key", "old key", "map"]), PartyStash()
    assert ps.deposit(spec, stash, "possession", "1", text="old key", data=data) == "old key"
    assert spec.other_possessions == ["old key", "map"] and stash.other_possessions == ["old key"]
    assert ps.withdraw(spec, stash, "possession", "0", CARRIED, text="old key", data=data) == "old key"
    assert spec.other_possessions == ["old key", "map", "old key"] and stash.other_possessions == []


def test_possession_stale_index_or_text_is_gone_and_nothing_changes(data):
    spec, stash = pc(other_possessions=["map"]), PartyStash(other_possessions=["old key"])
    before = (spec.model_dump(), stash.model_dump())
    for ref_id, text in (("3", "old key"), ("0", "other"), ("x", "old key"), ("0", None)):
        with pytest.raises(ps.GoneError):
            ps.withdraw(spec, stash, "possession", ref_id, CARRIED, text=text, data=data)
        with pytest.raises(ps.GoneError):
            ps.deposit(spec, stash, "possession", ref_id, text=text, data=data)
    assert (spec.model_dump(), stash.model_dump()) == before


def test_listing_shows_possessions(data):
    rows = ps.listing(PartyStash(other_possessions=["deed"]), data)
    assert {"category": "possession", "instance_id": "0", "count": 1, "inside": "",
            "unidentified": False, "name": "deed"}.items() <= rows[-1].items()


def test_mithral_armour_weighs_half_moving_to_and_from_the_stash(data):
    def mithral_plate():
        return {"instance_id": "pm", "catalog_id": "plate_mail", "material_id": "mithral"}
    assert ps._weight("item", PartyStash(items=[mithral_plate()]).items[0], 1, data) == 250
    from aose.engine.companions import animal_status
    # a mule with 3600 cn of coin aboard takes half-weight mithral plate (250 cn)
    # and can still move...
    mule_coins = [{"denom": "gp", "count": 3600, "location": {"kind": "animal", "id": "mule"}}]
    spec = pc(animals=[{"instance_id": "mule", "catalog_id": "mule"}], coins=mule_coins)
    stash = PartyStash(items=[mithral_plate()])
    ps.withdraw(spec, stash, "item", "pm", L(kind="animal", id="mule"), data=data)
    assert [i.material_id for i in spec.items] == ["mithral"] and not stash.items
    assert animal_status(spec, spec.animals[0], data).state == "encumbered"
    # ...but steel plate (500 cn) leaves it over capacity
    spec = pc(animals=[{"instance_id": "mule", "catalog_id": "mule"}], coins=mule_coins)
    stash = PartyStash(items=[{"instance_id": "pm", "catalog_id": "plate_mail"}])
    ps.withdraw(spec, stash, "item", "pm", L(kind="animal", id="mule"), data=data)
    assert animal_status(spec, spec.animals[0], data).over_by_cn == 100
    # and back into the stash it goes as itself
    spec = pc(items=[mithral_plate()])
    stash = PartyStash()
    ps.deposit(spec, stash, "item", "pm", data=data)
    assert [i.material_id for i in stash.items] == ["mithral"]
