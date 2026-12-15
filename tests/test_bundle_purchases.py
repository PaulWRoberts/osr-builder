"""Bundle purchase / per-unit sell / whole-stack refund coverage."""
from aose.engine.proficiency import ProfileAllowance, WeaponAllowance
from aose.data.loader import GameData
from aose.models import AdventuringGear


def test_adventuring_gear_has_bundle_count_default_one():
    g = AdventuringGear(
        id="crowbar", name="Crowbar", category="adventuring_gear",
        item_type="gear", cost_gp=10,
    )
    assert g.bundle_count == 1


def test_adventuring_gear_accepts_bundle_count():
    g = AdventuringGear(
        id="torch", name="Torch", category="adventuring_gear",
        item_type="gear", cost_gp=1, bundle_count=6,
    )
    assert g.bundle_count == 6


def _fake_data():
    """Tiny GameData stand-in: one bundle gear item, one single gear item."""
    return GameData(items={
        "torch": AdventuringGear(
            id="torch", name="Torch", category="adventuring_gear",
            item_type="gear", cost_gp=1, bundle_count=6,
        ),
        "crowbar": AdventuringGear(
            id="crowbar", name="Crowbar", category="adventuring_gear",
            item_type="gear", cost_gp=10,  # bundle_count defaults to 1
        ),
    })


from aose.engine.shop import shop_categories, inventory_view


def test_shop_item_exposes_bundle_count():
    cats = shop_categories(_fake_data())
    items = {i.id: i for c in cats for i in c.items}
    assert items["torch"].bundle_count == 6
    assert items["crowbar"].bundle_count == 1


def test_inventory_row_per_unit_sell_and_refund_flags():
    view = inventory_view(["torch"] * 6, [], {}, [], _fake_data())
    torch_row = next(r for r in view.carried if r.id == "torch")
    assert torch_row.bundle_count == 6
    assert torch_row.sell_gp == 0.08       # half of 100 cp / 6, floored to the copper
    assert torch_row.can_refund is True    # 6 >= 6


def test_inventory_row_cannot_refund_partial_stack():
    view = inventory_view(["torch"] * 5, [], {}, [], _fake_data())
    torch_row = next(r for r in view.carried if r.id == "torch")
    assert torch_row.can_refund is False   # 5 < 6


def _fake_data_with_gear_and_arms():
    """Gear + one weapon + one armour, for class-allowance / magic filtering tests."""
    from aose.models import Weapon, Armor
    return GameData(items={
        "torch": AdventuringGear(
            id="torch", name="Torch", category="adventuring_gear",
            item_type="gear", cost_gp=1, bundle_count=6,
        ),
        "dagger": Weapon(
            id="dagger", name="Dagger", category="weapons",
            item_type="weapon", cost_gp=3,
        ),
        "plate_mail": Armor(
            id="plate_mail", name="Plate Mail", category="armour",
            item_type="armor", cost_gp=60, ac_descending=3,
        ),
    })


def test_shop_categories_include_magic_default_true_keeps_magic():
    from aose.models import AdventuringGear as _AG
    data = GameData(items={
        "torch": _AG(id="torch", name="Torch", category="adventuring_gear",
                     item_type="gear", cost_gp=1),
        "ring": _AG(id="ring", name="Ring of X", category="magic_items",
                    item_type="gear", cost_gp=0, magic=True),
    })
    ids = {i.id for c in shop_categories(data) for i in c.items}
    assert "ring" in ids


def test_shop_categories_include_magic_false_drops_magic():
    from aose.models import AdventuringGear as _AG
    data = GameData(items={
        "torch": _AG(id="torch", name="Torch", category="adventuring_gear",
                     item_type="gear", cost_gp=1),
        "ring": _AG(id="ring", name="Ring of X", category="magic_items",
                    item_type="gear", cost_gp=0, magic=True),
    })
    ids = {i.id for c in shop_categories(data, include_magic=False) for i in c.items}
    assert "torch" in ids
    assert "ring" not in ids


def test_shop_item_class_allowed_defaults_true():
    cats = shop_categories(_fake_data_with_gear_and_arms())
    items = {i.id: i for c in cats for i in c.items}
    assert items["plate_mail"].class_allowed is True  # no allowance args -> all allowed
    assert items["torch"].class_allowed is True


def test_shop_item_class_allowed_flags_disallowed_arms():
    data = _fake_data_with_gear_and_arms()
    cats = shop_categories(
        data,
        allowed_weapons=WeaponAllowance((ProfileAllowance(frozenset({"dagger"})),)),   # base weapon id set
        allowed_armor=set(),          # no armour allowed (e.g. magic-user)
        allow_shields=False,
    )
    items = {i.id: i for c in cats for i in c.items}
    assert items["plate_mail"].class_allowed is False
    assert items["dagger"].class_allowed is True
    assert items["torch"].class_allowed is True   # non-equippable gear always True
