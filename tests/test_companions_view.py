from aose.data.loader import GameData
from aose.sheet.companions_view import companions_block
from aose.models import CharacterSpec, AnimalInstance, VehicleInstance
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))


def _spec(**kw):
    return CharacterSpec(
        name="H", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10,
                             "CON": 10, "CHA": 10},
        race_id="human", classes=[{"class_id": "fighter"}],
        alignment="neutral", **kw)


def test_empty_when_no_companions():
    assert companions_block(_spec(), DATA) is None


def test_animal_card_derives_stats():
    spec = _spec(animals=[AnimalInstance(instance_id="a1", catalog_id="war_horse",
                                         armor_id="horse_barding")])
    block = companions_block(spec, DATA)
    card = block.animals[0]
    assert card.name == "War horse"
    assert card.ac_descending == 5         # barding overrides natural 7
    assert card.thac0 == 17                # HD 3
    assert card.saves["death"] == 12       # save-as 2 → band 1-3
    assert card.hp_current == 13 and card.hp_max == 13


def test_vehicle_card_capacity_meter():
    spec = _spec(vehicles=[VehicleInstance(instance_id="v1", catalog_id="cart",
                                           hull_max=4)])
    block = companions_block(spec, DATA)
    card = block.vehicles[0]
    # No team hitched: it cannot be pulled, so it has no capacity to move with.
    assert card.cargo_capacity is None
    assert card.status.state == "unhitched" and not card.status.can_move
    assert card.cargo_used == 0
    assert card.hull_current == 4


def test_vehicle_card_team_and_hitch_options():
    spec = _spec(
        vehicles=[VehicleInstance(instance_id="v1", catalog_id="cart", hull_max=4)],
        animals=[AnimalInstance(instance_id="h", catalog_id="draft_horse", hitched_to="v1"),
                 AnimalInstance(instance_id="m", catalog_id="mule"),
                 AnimalInstance(instance_id="d", catalog_id="hunting_dog")])
    block = companions_block(spec, DATA)
    card = block.vehicles[0]
    assert card.cargo_capacity == 4000 and card.status.state == "ready"
    assert [t["instance_id"] for t in card.team] == ["h"]
    # the mule may join (2 + 1 <= 4 units); the dog is not a draft animal
    assert [(o["instance_id"], o["blocked"]) for o in card.hitch_options] == [("m", "")]
    horse = next(a for a in block.animals if a.instance_id == "h")
    assert horse.hitched_to_name == "Cart" and horse.status.state == "hitched"
    dog = next(a for a in block.animals if a.instance_id == "d")
    assert not dog.can_pull and dog.hitch_options == []


def test_animal_contents_rows_carry_instance_id():
    """Items inside an animal must expose their real instance_id so the modal's
    move/sell forms target them (regression: bug 2 'no item instance')."""
    from aose.models import ItemInstance
    from aose.models.storage import StorageLocation
    here = StorageLocation(kind="animal", id="mule1")
    spec = _spec(
        animals=[AnimalInstance(instance_id="mule1", catalog_id="mule")],
        items=[ItemInstance(instance_id="rations-iid", catalog_id="iron_rations",
                            count=5, location=here)],
    )
    block = companions_block(spec, DATA)
    card = next(a for a in block.animals if a.instance_id == "mule1")
    row = next(r for r in card.contents if r.id == "iron_rations")
    assert row.instance_id == "rations-iid"
    assert row.category == "item"
