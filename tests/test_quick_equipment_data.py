from aose.data.loader import GameData
from aose.models.kit import ItemsStep, RollStep
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))
QE = DATA.quick_equipment


def _grant_ids(tables):
    for table in tables.values():
        for row in table.rows:
            for grant in row.grants:
                yield grant.item_id


def test_tables_reference_real_items():
    for item_id in _grant_ids(QE.tables):
        assert item_id in DATA.items, f"unknown item {item_id}"


def test_class_keys_are_real_classes():
    for class_id in QE.classes:
        assert class_id in DATA.classes, f"unknown class {class_id}"


def test_class_kits_resolve():
    for class_id, kit in QE.classes.items():
        for step in kit.steps:
            if isinstance(step, RollStep):
                assert step.table in QE.tables, f"{class_id} table {step.table}"
            if isinstance(step, ItemsStep):
                for grant in step.items:
                    assert grant.item_id in DATA.items, f"{class_id} item {grant.item_id}"


def test_sprig_of_mistletoe_added():
    assert "sprig_of_mistletoe" in DATA.items


def test_apply_kit_routes_containers_to_instances():
    from aose.engine.quick_equipment import QuickKit, apply_kit
    from aose.models import CharacterSpec, Container
    spec = CharacterSpec(name="K",
                         abilities={"STR": 10, "DEX": 10, "CON": 10,
                                    "INT": 10, "WIS": 10, "CHA": 10},
                         race_id="human",
                         classes=[{"class_id": "fighter", "level": 1}],
                         alignment="neutral")
    kit = QuickKit(inventory=["backpack", "torch", "torch"])
    apply_kit(spec, kit, DATA)
    assert not any(i.catalog_id == "backpack" for i in spec.items)   # promoted out of loose
    # Stackable non-containers merge into one instance via storage.add_item (bug 6).
    torches = [i for i in spec.items if i.catalog_id == "torch"]
    assert len(torches) == 1 and torches[0].count == 2
    assert [c.catalog_id for c in spec.containers] == ["backpack"]
    assert isinstance(DATA.items["backpack"], Container)  # guard the fixture id
