"""quick_equipment.yaml against Carcass Crawler 2, "Quick Equipment" (CC2 pp16-17,
PDF pp18-19)."""
from aose.data.loader import GameData
from aose.models.kit import ItemsStep, RollStep
from aose.paths import game_dir

DATA = GameData.load(game_dir("ose"))
QE = DATA.quick_equipment

# CC2 p16, Equipment by Class: armour, weapons, extra items.
BY_CLASS = {
    "acrobat": ("leather_armor", "acrobat 1d4 ×2", []),
    "assassin": ("leather_armor", "general 1d12 ×2", []),
    "barbarian": ("1d4", "general 1d12 ×2", []),
    "bard": ("1d4, ignore shields", "bard 1d4 ×2", []),
    "cleric": ("1d6", "cleric 1d4 ×2", ["holy_symbol"]),
    "drow": ("1d6", "general 1d12 ×2", ["holy_symbol"]),
    "druid": ("leather_armor", "druid 1d4 ×2", ["sprig_of_mistletoe"]),
    "duergar": ("1d6", "general 1d12 ×2", []),
    "dwarf": ("1d6", "general 1d12 ×2", []),
    "elf": ("1d6", "general 1d12 ×2", []),
    "fighter": ("1d6", "general 1d12 ×2", []),
    "gnome": ("leather_armor", "general 1d12 ×2", []),
    "halfling": ("1d6", "general 1d12 ×2", []),
    "half_elf": ("1d6", "general 1d12 ×2", []),
    "half_orc": ("1d4", "general 1d12 ×2", []),
    "illusionist": (None, "dagger", []),
    "knight": ("1d4+2", "knight 1d4 ×2", []),
    "magic_user": (None, "dagger", []),
    "paladin": ("1d6", "general 1d12 ×2", ["holy_symbol"]),
    "ranger": ("1d4", "general 1d12 ×2", []),
    "svirfneblin": ("1d6", "general 1d12 ×2", []),
    "thief": ("leather_armor", "general 1d12 ×2", ["thieves_tools"]),
}


def _row(kit) -> tuple:
    steps = {s.id: s for s in kit.steps}
    armour = steps.get("armour")
    if isinstance(armour, RollStep):
        armour = ((armour.die or QE.tables[armour.table].dice())
                  + (f"+{armour.modifier}" if armour.modifier else "")
                  + (", ignore shields" if armour.ignore_shields else ""))
    elif isinstance(armour, ItemsStep):
        armour = armour.items[0].item_id
    weapons = steps["weapons"]
    weapons = (f"{weapons.table} {QE.tables[weapons.table].dice()} ×{weapons.rolls}"
               if isinstance(weapons, RollStep) else weapons.items[0].item_id)
    extras = [g.item_id for g in steps["extras"].items] if "extras" in steps else []
    return armour, weapons, extras


def test_every_class_row_matches_cc2():
    for class_id, row in BY_CLASS.items():
        assert _row(QE.classes[class_id]) == row, class_id


def test_only_cc2_classes_and_the_arcane_bard_have_rows():
    assert set(QE.classes) == set(BY_CLASS) | {"arcane_bard"}
    assert _row(QE.classes["arcane_bard"]) == BY_CLASS["bard"]


def test_the_pack_steps_match_cc2_p16():
    assert [getattr(s, "id", s.step) for s in QE.steps] == ["basic", "gold", "class", "gear"]
    assert [(g.item_id, g.n) for g in QE.steps[0].items] == [
        ("backpack", 1), ("tinder_box", 1), ("torch", "1d6"), ("waterskin", 1), ("iron_rations", "1d6")]
    assert QE.steps[1].dice == "3d6"
    assert (QE.steps[3].table, QE.steps[3].rolls, QE.tables["adventuring_gear"].dice()) == (
        "adventuring_gear", 2, "1d12")


def test_the_tables_match_cc2_p17():
    ids = lambda t: [[g.item_id for g in r.grants] for r in QE.tables[t].rows]
    assert ids("armour_d6") == [["leather_armor"], ["leather_armor", "shield"], ["chain_mail"],
                                ["chain_mail", "shield"], ["plate_mail"], ["plate_mail", "shield"]]
    assert len(ids("general")) == 12 and ids("general")[7] == ["dagger"]
    assert QE.tables["general"].rows[7].grants[0].material == "silver"
    assert [len(ids(t)) for t in ("acrobat", "bard", "cleric", "druid", "knight")] == [4] * 5
