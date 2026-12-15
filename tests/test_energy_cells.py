"""Power cells: separate, whole-moving, unlimited ammo; consume a quantity
(spec §5)."""
import pytest

from aose.engine import acquire, shop, storage
from aose.engine.attacks import attack_profiles
from aose.engine.identify import identify
from aose.models import AcquisitionLine, StorageLocation
from tests.energy_helpers import ENERGY, game_data, inst, make_client, spec

STASH = StorageLocation(kind="stashed")
CARRIED = StorageLocation(kind="carried")


def _cells(s, cid="electric_cell"):
    return [i for i in s.items if i.catalog_id == cid]


def test_buy_two_cells_two_stacks():
    s = spec(items=[])
    for _ in range(2):
        acquire.buy(s, AcquisitionLine(kind="catalog", catalog_id="electric_cell", count=15),
                    game_data(), ENERGY)
    assert sorted(c.count for c in _cells(s)) == [15, 15]


def test_add_thirty_charges_is_two_cells():
    s = spec(items=[])
    acquire.apply(s, AcquisitionLine(kind="catalog", catalog_id="electric_cell", count=30),
                  game_data())
    assert sorted(c.count for c in _cells(s)) == [15, 15]


def test_cells_never_merge_on_move():
    a, b = inst("electric_cell", count=15), inst("electric_cell", count=7)
    s = spec(items=[a, b])
    storage.move_item(s, a.instance_id, STASH, data=game_data())
    moved = next(c for c in _cells(s) if c.location.kind == "stashed")
    storage.move_item(s, moved.instance_id, CARRIED, data=game_data())
    assert sorted(c.count for c in _cells(s)) == [7, 15]


def test_partial_move_of_cell_moves_whole_cell():
    a = inst("electric_cell", count=15)
    s = spec(items=[a])
    storage.move_item(s, a.instance_id, STASH, count=5, data=game_data())
    assert [(c.location.kind, c.count) for c in _cells(s)] == [("stashed", 15)]


def test_partial_sell_of_cell_sells_whole_cell():
    a = inst("electric_cell", count=15)
    s = spec(items=[a], coins_gp=0)
    shop.sell_instance(s, a.instance_id, "sell", game_data(), count=5)
    assert not _cells(s)
    # half price per unit: 10gp / 15 charges / 2 x 15 = 5gp
    assert sum(c.count * {"gp": 100, "sp": 10, "cp": 1}.get(c.denom, 0) for c in s.coins) == 500


def test_identify_does_not_fold_cells():
    a = inst("electric_cell", count=15)
    b = inst("electric_cell", count=15, identified=False, appearance="odd box")
    s = spec(items=[a, b])
    identify(s, b.instance_id, game_data())
    assert len(_cells(s)) == 2


def test_consume_count():
    cell = inst("electric_cell", count=15)
    dagger = inst("ion_dagger", equip="main_hand", loaded_ammo_id=cell.instance_id)
    s = spec(items=[dagger, cell])
    storage.consume_item(s, cell.instance_id, 3, data=game_data())
    assert cell.count == 12
    storage.consume_item(s, cell.instance_id, 99, data=game_data())
    assert not _cells(s) and dagger.loaded_ammo_id is None


def test_consume_default_one_unchanged():
    arrows = inst("arrow", count=20)
    s = spec(items=[arrows])
    storage.consume_item(s, arrows.instance_id)
    assert arrows.count == 19


def test_void_cell_unlimited():
    void = inst("void_cell", count=1)
    rifle = inst("laser_rifle", equip="main_hand", loaded_ammo_id=void.instance_id)
    s = spec(items=[rifle, void])
    with pytest.raises(storage.StorageError):
        storage.consume_item(s, void.instance_id, data=game_data())
    row = next(r for r in attack_profiles(s, game_data()) if r.weapon_id == "laser_rifle")
    assert not row.unloaded


def test_blade_loads_cell():
    from aose.sheet.view import build_sheet
    dagger = inst("ion_dagger", equip="main_hand")
    cell = inst("electric_cell", count=15)
    s = spec(items=[dagger, cell])
    row = next(r for r in attack_profiles(s, game_data()) if r.weapon_id == "ion_dagger")
    assert row.unloaded
    sheet = build_sheet(s, game_data())
    assert dagger.instance_id in sheet.ammo_load_options
    dagger.loaded_ammo_id = cell.instance_id
    row = next(r for r in attack_profiles(s, game_data()) if r.weapon_id == "ion_dagger")
    assert not row.unloaded


def test_ammo_rows_flag_cells():
    from aose.sheet.view import build_sheet
    cell, void, arrows = inst("electric_cell", count=15), inst("void_cell"), inst("arrow", count=20)
    rows = {r.instance_id: r for r in build_sheet(spec(items=[cell, void, arrows]), game_data()).ammo}
    assert rows[cell.instance_id].whole_stack and not rows[cell.instance_id].unlimited
    assert rows[void.instance_id].whole_stack and rows[void.instance_id].unlimited
    assert not rows[arrows.instance_id].whole_stack


def test_consume_route_count(tmp_path):
    from aose.characters import load_character, save_character
    client = make_client(tmp_path)
    cell = inst("electric_cell", count=15)
    save_character("hero", spec(items=[cell]), client.characters_dir)
    r = client.post("/character/hero/inventory/consume",
                    data={"instance_id": cell.instance_id, "count": "3"})
    assert r.status_code == 303, r.text
    assert next(i for i in load_character("hero", client.characters_dir).items
                if i.instance_id == cell.instance_id).count == 12


def _modal(html, modal_id):
    import re
    m = re.search(rf'id="{modal_id}".*?</div>\s*</div>\s*</div>', html, re.S)
    assert m, modal_id
    return m.group(0)


def test_cell_modal_uses_quantity_and_moves_whole(tmp_path):
    import re
    from aose.characters import save_character
    client = make_client(tmp_path)
    cell, void = inst("electric_cell", count=15), inst("void_cell")
    save_character("hero", spec(items=[cell, void]), client.characters_dir)
    html = client.get("/character/hero").text
    modal = _modal(html, f"modal-ammo-{cell.instance_id}")
    assert re.search(r'class="stack-qty"[^>]*value="1"|value="1"[^>]*class="stack-qty"', modal)
    assert "Use 1" in modal and "Use one" not in modal
    move = re.search(r'class="inline-form move-form".*?</form>', modal, re.S).group(0)
    assert 'name="count" value="15"' in move
    consume = re.search(r'action="[^"]*/inventory/consume".*?</form>', modal, re.S).group(0)
    assert 'name="count" value="1"' in consume
    vmodal = _modal(html, f"modal-ammo-{void.instance_id}")
    assert "/inventory/consume" not in vmodal and 'class="stack-qty"' not in vmodal
    assert "∞" in vmodal


def test_arrow_modal_unchanged(tmp_path):
    from aose.characters import save_character
    client = make_client(tmp_path)
    arrows = inst("arrow", count=20)
    save_character("hero", spec(items=[arrows]), client.characters_dir)
    modal = _modal(client.get("/character/hero").text, f"modal-ammo-{arrows.instance_id}")
    assert "Use one" in modal and 'value="20"' in modal


def test_cells_in_a_container_keep_their_flags():
    """A cell stowed in a backpack is still a whole-stack (and a void cell an
    unlimited) row (energy weapons final review)."""
    from aose.models import StorageLocation as Loc
    from aose.sheet.view import build_sheet
    pack = inst("backpack")
    cell = inst("electric_cell", count=15, location=Loc(kind="container", id=pack.instance_id))
    void = inst("void_cell", location=Loc(kind="container", id=pack.instance_id))
    s = spec(items=[cell, void], containers=[])
    from aose.models import ContainerInstance
    s.containers = [ContainerInstance(instance_id=pack.instance_id, catalog_id="backpack")]
    sheet = build_sheet(s, game_data())
    rows = {r.instance_id: r for g in sheet.inventory_groups for c in g.containers
            for r in c.stowed_ammo}
    assert rows[cell.instance_id].whole_stack and not rows[cell.instance_id].unlimited
    assert rows[void.instance_id].unlimited
