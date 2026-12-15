
from fastapi.testclient import TestClient

from aose.models import (AnimalInstance, CharacterSpec, ClassEntry, CoinStack,
                         ContainerInstance, ItemInstance, Retainer)
from aose.models.storage import StorageLocation
from aose.web.app import create_app
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


def _make_app(tmp_path):
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    return create_app(
        data_dir=DATA_DIR,
        characters_dir=tmp_path / "characters",
        drafts_dir=tmp_path / "drafts",
        examples_dir=examples_dir,
        settings_path=tmp_path / "settings.json",
    )


def _spec():
    npc = CharacterSpec(
        name="Hireling",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[5])],
        alignment="neutral",
        items=[ItemInstance(instance_id="dagger", catalog_id="dagger")],
    )
    return CharacterSpec(
        name="Boxtest",
        abilities={"STR": 13, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        items=[
            ItemInstance(instance_id="sword", catalog_id="sword", equip="main_hand"),
            ItemInstance(instance_id="torch", catalog_id="torch",
                         location=StorageLocation(kind="container", id="c1")),
        ],
        coins=[CoinStack(denom="gp", count=5,
                         location=StorageLocation(kind="animal", id="a1"))],
        animals=[AnimalInstance(instance_id="a1", catalog_id="mule")],
        containers=[ContainerInstance(instance_id="c1", catalog_id="backpack",
                                      location=StorageLocation(kind="animal", id="a1"))],
        retainers=[Retainer(id="r1", spec=npc, loyalty=7)],
        other_possessions=["bronze key"],
    )


def test_inventory_box_renders_all_panes(tmp_path):
    from aose.characters import save_character
    app = _make_app(tmp_path)
    save_character("tc-inv", _spec(), tmp_path / "characters")
    body = TestClient(app, follow_redirects=False).get("/character/tc-inv").text

    assert "Other Possessions" in body
    assert "bronze key" in body
    # Coins shown on a carrier (the animal)
    assert "5" in body and "gp" in body
    # A move-dest control exists (generalized Move form)
    assert "move-dest" in body
    # Custom item add form lives only inside the Other Possessions pane
    assert body.count('name="text"') >= 1
    # Carried pane is open by default
    assert 'data-pane-kind="carried"' in body
    # Animal pane present
    assert 'data-pane-kind="animal"' in body
    # A retainer's gear is theirs: it lives on their own sheet (a client-side
    # view), not in the PC's location list — but they stay a Move destination.
    assert 'data-pane-kind="retainer"' not in body
    assert 'data-kind="retainer"' in body


def test_inventory_box_carried_shows_equipped_attacks(tmp_path):
    from aose.characters import save_character
    app = _make_app(tmp_path)
    save_character("tc-inv2", _spec(), tmp_path / "characters")
    body = TestClient(app, follow_redirects=False).get("/character/tc-inv2").text
    # Carried pane shows weapon attack row (sword equipped main hand)
    assert "Sword" in body or "sword" in body
    # Attack stats present (+N · dmg)
    assert "·" in body


def test_inventory_box_container_content_modal_exists(tmp_path):
    from aose.characters import save_character
    app = _make_app(tmp_path)
    save_character("tc-inv3", _spec(), tmp_path / "characters")
    body = TestClient(app, follow_redirects=False).get("/character/tc-inv3").text
    # Container content modal exists (torch inside container c1 on animal a1)
    assert 'id="modal-item-container-c1-torch"' in body


def test_container_content_row_trigger_matches_modal_id(tmp_path):
    """The container-content row's data-modal must target the modal's real id,
    which is keyed by instance_id — not catalog_id. Regression: items inside a
    container could not open their modal because the trigger used row.id
    (catalog_id) while item_modal keys the overlay by instance_id."""
    from aose.characters import save_character
    spec = CharacterSpec(
        name="Bagman",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        containers=[ContainerInstance(instance_id="c1", catalog_id="backpack",
                                      location=StorageLocation(kind="carried"))],
        items=[ItemInstance(instance_id="torch-iid", catalog_id="torch",
                            location=StorageLocation(kind="container", id="c1"))],
    )
    app = _make_app(tmp_path)
    save_character("tc-cc-trigger", spec, tmp_path / "characters")
    body = TestClient(app, follow_redirects=False).get("/character/tc-cc-trigger").text
    # Both the clickable row and its overlay must key on the instance_id.
    assert 'data-modal="modal-item-container-c1-torch-iid"' in body
    assert 'id="modal-item-container-c1-torch-iid"' in body


def test_toplevelgroup_has_caps_and_extra_collections():
    from aose.engine.shop import TopLevelGroup, OwnerCaps
    g = TopLevelGroup(kind="vehicle", label="Cart",
                      caps=OwnerCaps(has_equipped=False, can_wield=False,
                                     can_stash=False, bucket_label="Stowed"))
    assert g.caps.bucket_label == "Stowed"
    assert g.magic_items == [] and g.enchanted == []
    assert g.spell_sources == [] and g.ammo == []


def test_carried_caps_and_label_is_character_name():
    from aose.data.loader import GameData
    from aose.sheet.view import build_inventory_groups
    data = GameData.load(game_dir("ose"))
    spec = CharacterSpec(
        name="Aldric",
        abilities={"STR": 10, "DEX": 10, "CON": 10, "INT": 10, "WIS": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="neutral",
    )
    groups = build_inventory_groups(spec, data)
    carried = next(g for g in groups if g.kind == "carried")
    stashed = next(g for g in groups if g.kind == "stashed")
    assert carried.caps.has_equipped
    assert carried.caps.can_wield
    assert carried.caps.bucket_label == "Carried"
    assert carried.label == "Aldric"          # PC pane titled by character name
    assert not stashed.caps.can_wield
    assert stashed.caps.bucket_label == "Stowed"


def test_vehicle_group_stowed_animal_carried():
    from aose.data.loader import GameData
    from aose.sheet.view import build_inventory_groups
    from aose.models import AnimalInstance, VehicleInstance
    data = GameData.load(game_dir("ose"))
    spec = CharacterSpec(
        name="Traveler",
        abilities={"STR": 10, "DEX": 10, "CON": 10, "INT": 10, "WIS": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="neutral",
        animals=[AnimalInstance(instance_id="a1", catalog_id="mule")],
        vehicles=[VehicleInstance(instance_id="v1", catalog_id="cart", hull_max=10)],
    )
    groups = build_inventory_groups(spec, data)
    veh = next(g for g in groups if g.kind == "vehicle")
    ani = next(g for g in groups if g.kind == "animal")
    assert veh.caps.bucket_label == "Stowed" and not veh.caps.has_equipped
    assert ani.caps.bucket_label == "Carried" and ani.caps.has_equipped


def test_retainer_group_caps_and_containers():
    from aose.data.loader import GameData
    from aose.sheet.view import build_inventory_groups
    from aose.engine.shop import new_container_instance
    data = GameData.load(game_dir("ose"))
    npc = CharacterSpec(
        name="Henchman",
        abilities={"STR": 10, "DEX": 10, "CON": 10, "INT": 10, "WIS": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[5])],
        alignment="neutral",
    )
    npc.containers.append(new_container_instance("backpack", data))
    spec = CharacterSpec(
        name="Boss",
        abilities={"STR": 10, "DEX": 10, "CON": 10, "INT": 10, "WIS": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        retainers=[Retainer(id="r1", spec=npc, loyalty=7)],
    )
    groups = build_inventory_groups(spec, data)
    ret = next(g for g in groups if g.kind == "retainer")
    assert any(c.catalog_id == "backpack" for c in ret.containers)
    assert ret.caps.can_wield
    assert ret.caps.class_filter_equip is False


def test_attack_rows_have_expected_fields():
    """Characterization: attack_profiles returns AttackProfile with required fields."""
    from aose.data.loader import GameData
    from aose.engine.attacks import attack_profiles
    data = GameData.load(game_dir("ose"))
    spec = CharacterSpec(
        name="Swordsman",
        abilities={"STR": 13, "DEX": 10, "CON": 10, "INT": 10, "WIS": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        items=[ItemInstance(instance_id="sword", catalog_id="sword", equip="main_hand")],
    )
    profiles = attack_profiles(spec, data)
    sword_profiles = [p for p in profiles if p.weapon_id == "sword"]
    assert sword_profiles, "expected sword attack profile"
    p = sword_profiles[0]
    assert hasattr(p, "to_hit_ascending")
    assert hasattr(p, "damage")
    assert hasattr(p, "range_ft")


def test_inventory_box_retainer_item_modal_exists(tmp_path):
    from aose.characters import save_character
    app = _make_app(tmp_path)
    save_character("tc-inv4", _spec(), tmp_path / "characters")
    body = TestClient(app, follow_redirects=False).get("/character/tc-inv4").text
    # Retainer loose-item modal exists (dagger carried by retainer r1)
    assert 'id="modal-item-retainer-r1-dagger"' in body


def _treasure_spec():
    from aose.models import GemStack, JewelleryPiece
    return CharacterSpec(
        name="Croesus",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        items=[
            ItemInstance(instance_id="torch", catalog_id="torch"),
            ItemInstance(instance_id="sword", catalog_id="sword", equip="main_hand"),
        ],
        coins=[CoinStack(denom="gp", count=12,
                         location=StorageLocation(kind="carried"))],
        gems=[GemStack(instance_id="g1", value=100, count=2, label="ruby",
                       location=StorageLocation(kind="carried"))],
        jewellery=[JewelleryPiece(instance_id="j1", value=800, label="necklace",
                                  location=StorageLocation(kind="carried"))],
    )


def test_coin_row_clickable_and_modal_with_actions(tmp_path):
    from aose.characters import save_character
    app = _make_app(tmp_path)
    save_character("tc-coin", _treasure_spec(), tmp_path / "characters")
    body = TestClient(app, follow_redirects=False).get("/character/tc-coin").text
    # Carried gp stack is clickable and opens a coin modal
    assert 'data-modal="modal-coin-carried--gp"' in body
    assert 'id="modal-coin-carried--gp"' in body
    # Modal carries convert, move, and drop actions
    assert "/coins/convert" in body
    assert "/inventory/move" in body
    assert "/coins/add" in body


def test_gem_row_clickable_and_modal_with_actions(tmp_path):
    from aose.characters import save_character
    app = _make_app(tmp_path)
    save_character("tc-gem", _treasure_spec(), tmp_path / "characters")
    body = TestClient(app, follow_redirects=False).get("/character/tc-gem").text
    assert 'data-modal="modal-gem-g1"' in body
    assert 'id="modal-gem-g1"' in body
    for action in ("/gems/sell", "/gems/sell-all", "/gems/adjust",
                   "/gems/remove", "/inventory/move"):
        assert action in body, action


def test_jewellery_row_clickable_and_modal_with_actions(tmp_path):
    from aose.characters import save_character
    app = _make_app(tmp_path)
    save_character("tc-jewel", _treasure_spec(), tmp_path / "characters")
    body = TestClient(app, follow_redirects=False).get("/character/tc-jewel").text
    assert 'data-modal="modal-jewel-j1"' in body
    assert 'id="modal-jewel-j1"' in body
    for action in ("/jewellery/toggle-damaged", "/jewellery/sell",
                   "/jewellery/remove", "/inventory/move"):
        assert action in body, action


def test_carried_item_modal_has_sell_and_drop(tmp_path):
    from aose.characters import save_character
    app = _make_app(tmp_path)
    save_character("tc-sell", _treasure_spec(), tmp_path / "characters")
    body = TestClient(app, follow_redirects=False).get("/character/tc-sell").text
    # The carried torch modal exposes Sell (half/refund) and Drop
    assert 'id="modal-item-carried-torch"' in body
    assert "half price" in body
    assert "Sell…" in body


def test_drawer_treasure_tab_keeps_add_forms_only(tmp_path):
    from aose.characters import save_character
    app = _make_app(tmp_path)
    save_character("tc-drawer", _treasure_spec(), tmp_path / "characters")
    body = TestClient(app, follow_redirects=False).get("/character/tc-drawer").text
    # The Treasure tab keeps acquisition forms…
    assert 'data-pick="gem"' in body and ">Add gem<" in body
    assert 'data-pick="jewellery"' in body and ">Add jewellery<" in body
    # …but no longer renders the management table ("sell one" was table-only)
    assert "sell one" not in body


# ── Task 9: stowed pointer-types render inside container block ───────────────

def test_container_view_shows_stowed_coins_and_magic(tmp_path):
    from aose.characters import save_character
    from aose.models import (CharacterSpec, ClassEntry, CoinStack, ContainerInstance,
                             MagicItemInstance)
    from aose.models.storage import StorageLocation
    cont_loc = StorageLocation(kind="container", id="c1")
    spec = CharacterSpec(
        name="Bagman",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        containers=[ContainerInstance(instance_id="c1", catalog_id="backpack",
                                      location=StorageLocation(kind="carried"))],
        coins=[CoinStack(denom="gp", count=7, location=cont_loc)],
        magic_items=[MagicItemInstance(instance_id="m1",
                                       catalog_id="ring_protection_plus_1",
                                       location=cont_loc)],
    )
    app = _make_app(tmp_path)
    save_character("tc-stow", spec, tmp_path / "characters")
    body = TestClient(app, follow_redirects=False).get("/character/tc-stow").text
    assert "7 gp" in body            # stowed coins render inside the container block
    assert 'id="modal-magic-m1"' in body


def test_container_stowed_gem_and_jewellery_modals_exist(tmp_path):
    from aose.characters import save_character
    from aose.models import (CharacterSpec, ClassEntry, ContainerInstance,
                             GemStack, JewelleryPiece)
    from aose.models.storage import StorageLocation
    cont_loc = StorageLocation(kind="container", id="c1")
    spec = CharacterSpec(
        name="Hoarder",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        containers=[ContainerInstance(instance_id="c1", catalog_id="backpack",
                                      location=StorageLocation(kind="carried"))],
        gems=[GemStack(instance_id="g1", value=50, count=3, label="emerald",
                       location=cont_loc)],
        jewellery=[JewelleryPiece(instance_id="j1", value=600, label="tiara",
                                  location=cont_loc)],
    )
    app = _make_app(tmp_path)
    save_character("tc-stow-treasure", spec, tmp_path / "characters")
    body = TestClient(app, follow_redirects=False).get("/character/tc-stow-treasure").text
    # Rows inside the container are clickable…
    assert 'data-modal="modal-gem-g1"' in body
    assert 'data-modal="modal-jewel-j1"' in body
    # …and their modal overlays must actually be rendered (the reported bug)
    assert 'id="modal-gem-g1"' in body
    assert 'id="modal-jewel-j1"' in body


# ── Part D3: unified stack_actions component (ammo first consumer) ────────────

def test_stack_actions_quantity_box_and_no_ammo_stepper(tmp_path):
    from aose.characters import save_character
    spec = CharacterSpec(
        name="Archer",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        items=[ItemInstance(instance_id="ar", catalog_id="arrow", count=20,
                            location=StorageLocation(kind="carried"))],
    )
    app = _make_app(tmp_path)
    save_character("tc-stackqty", spec, tmp_path / "characters")
    html = TestClient(app, follow_redirects=False).get("/character/tc-stackqty").text
    # Quantity box present for the arrow stack, defaulting to the stack size:
    assert 'class="stack-qty"' in html
    assert 'value="20"' in html and 'max="20"' in html
    # The old +/- stepper form posting to /ammo/adjust is gone:
    assert "/ammo/adjust" not in html


# ── Task 10: magic/enchanted/ammo bucket by storage location ─────────────────

# ── Task 14: shared macros — magic Move control + no bare buttons ─────────────

# ── Task 11: spell sources bucket by location ─────────────────────────────────

def test_spell_source_buckets_under_its_location():
    from aose.data.loader import GameData
    from aose.sheet.view import build_inventory_groups
    from aose.models import SpellSource, SpellSourceEntry
    data = GameData.load(game_dir("ose"))
    stashed_loc = StorageLocation(kind="stashed")
    scroll = SpellSource(
        instance_id="sc1", kind="scroll", caster_type="arcane",
        entries=[SpellSourceEntry(spell_id="magic_missile")],
        location=stashed_loc,
    )
    spec = CharacterSpec(
        name="Mage",
        abilities={"STR": 10, "INT": 16, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="magic_user", level=1, hp_rolls=[4])],
        alignment="neutral",
        spell_sources=[scroll],
    )
    groups = build_inventory_groups(spec, data)
    carried = next(g for g in groups if g.kind == "carried")
    stashed = next(g for g in groups if g.kind == "stashed")
    carried_ids = {sv.instance_id for sv in carried.spell_sources}
    stashed_ids = {sv.instance_id for sv in stashed.spell_sources}
    assert "sc1" not in carried_ids, "stashed scroll leaked into carried group"
    assert "sc1" in stashed_ids, "stashed scroll missing from stashed group"


def test_magic_modal_has_move_control(tmp_path):
    from aose.characters import save_character
    from aose.models import CharacterSpec, ClassEntry, MagicItemInstance
    spec = CharacterSpec(
        name="Wiz", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        magic_items=[MagicItemInstance(instance_id="m1", catalog_id="ring_protection_plus_1")],
    )
    app = _make_app(tmp_path)
    save_character("tc-mm", spec, tmp_path / "characters")
    body = TestClient(app, follow_redirects=False).get("/character/tc-mm").text
    assert "/inventory/move" in body
    assert 'value="magic"' in body


def test_no_bare_button_in_inventory_action_rows(tmp_path):
    from aose.characters import save_character
    save_character("tc-bare", _treasure_spec(), tmp_path / "characters")
    app = _make_app(tmp_path)
    body = TestClient(app, follow_redirects=False).get("/character/tc-bare").text
    assert '<button type="submit">Unequip</button>' not in body
    assert '<button type="submit">Equip</button>' not in body


def test_wielded_weapon_not_in_equipped_worn():
    from aose.data.loader import GameData
    from aose.models import ItemInstance
    from aose.sheet.view import build_inventory_groups
    data = GameData.load(game_dir("ose"))
    spec = CharacterSpec(
        name="W", abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        items=[ItemInstance(instance_id="sw1", catalog_id="sword", equip="main_hand")],
    )
    groups = build_inventory_groups(spec, data)
    pc = next(g for g in groups if g.kind == "carried")
    worn_slots = {e.slot for e in pc.equipped_worn}
    assert "main_hand" not in worn_slots and "off_hand" not in worn_slots
    # the weapon still appears as an attack profile
    assert any(a.name.lower().startswith("sword") for a in pc.equipped_attacks)


def test_equipped_shield_shows_as_worn_row():
    """A shield sits in the off_hand slot but is not a weapon, so it makes no
    attack profile — it must render as a worn row or it vanishes from the sheet."""
    from aose.data.loader import GameData
    from aose.models import ItemInstance
    from aose.sheet.view import build_inventory_groups
    data = GameData.load(game_dir("ose"))
    spec = CharacterSpec(
        name="W", abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        items=[ItemInstance(instance_id="sw1", catalog_id="sword", equip="main_hand"),
               ItemInstance(instance_id="sh1", catalog_id="shield", equip="off_hand")],
    )
    groups = build_inventory_groups(spec, data)
    pc = next(g for g in groups if g.kind == "carried")
    assert [e.item_id for e in pc.equipped_worn] == ["sh1"]
    assert not any("shield" in a.name.lower() for a in pc.equipped_attacks)


def test_magic_on_carrier_buckets_under_carrier():
    from aose.data.loader import GameData
    from aose.sheet.view import build_inventory_groups
    from aose.models import (CharacterSpec, ClassEntry, AnimalInstance,
                             MagicItemInstance)
    from aose.models.storage import StorageLocation
    data = GameData.load(game_dir("ose"))
    mule = StorageLocation(kind="animal", id="mule1")
    spec = CharacterSpec(
        name="Packer",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        animals=[AnimalInstance(instance_id="mule1", catalog_id="mule")],
        magic_items=[MagicItemInstance(instance_id="m1",
                                       catalog_id="ring_protection_plus_1",
                                       location=mule)],
    )
    groups = build_inventory_groups(spec, data)
    carried = next(g for g in groups if g.kind == "carried")
    animal = next(g for g in groups if g.kind == "animal")
    assert all(mi.instance_id != "m1" for mi in carried.magic_items)   # not in PC
    assert any(mi.instance_id == "m1" for mi in animal.magic_items)    # under mule


# ── Part A: container/carrier contents carry real instance_id ─────────────────

def test_container_contents_rows_carry_instance_id():
    """A plain item inside a container must expose its real instance_id so the
    modal's move/sell/equip forms target it (regression: bug 2 'no item instance')."""
    from aose.data.loader import GameData
    from aose.models import ItemInstance
    from aose.engine.shop import new_container_instance
    from aose.sheet.view import build_inventory_groups
    data = GameData.load(game_dir("ose"))
    spec = CharacterSpec(
        name="Bagman",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
    )
    cont = new_container_instance("backpack", data)
    spec.containers.append(cont)
    here = StorageLocation(kind="container", id=cont.instance_id)
    spec.items.append(ItemInstance(instance_id="torch-iid", catalog_id="torch",
                                   count=3, location=here))

    groups = build_inventory_groups(spec, data)
    carried = next(g for g in groups if g.kind == "carried")
    view = next(c for c in carried.containers if c.instance_id == cont.instance_id)
    rows = [r for r in view.contents if r.id == "torch"]
    assert rows and rows[0].instance_id == "torch-iid"
    assert rows[0].category == "item"


def test_no_equip_action_for_stashed_weapon(tmp_path):
    """A weapon in the stash must not offer Equip (bug 1)."""
    import re
    from aose.characters import save_character
    spec = CharacterSpec(
        name="Stasher",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        items=[ItemInstance(instance_id="sling-stash", catalog_id="sling",
                            count=1, location=StorageLocation(kind="stashed"))],
    )
    app = _make_app(tmp_path)
    save_character("tc-stash-equip", spec, tmp_path / "characters")
    html = TestClient(app, follow_redirects=False).get("/character/tc-stash-equip").text
    # The stashed sling modal id:
    assert 'modal-item-stashed-sling-stash' in html
    # It is rendered (a form targets the stashed instance)…
    assert 'name="instance_id" value="sling-stash"' in html
    # …but no /equip form anywhere targets the stashed instance.
    equip_forms = re.findall(r'<form[^>]*action="[^"]*/equip"[^>]*>.*?</form>',
                             html, re.S)
    assert not any('value="sling-stash"' in f for f in equip_forms)


# ── Part D5: coins, gems, and plain item rows ride stack_actions ──────────────

def test_coins_use_stack_actions_with_drop(tmp_path):
    """Coins compose the shared stack_actions: a qty box (default = stack size)
    and a Drop (not Sell) control posting a negative count to /coins/add."""
    import re
    from aose.characters import save_character
    spec = CharacterSpec(
        name="Moneybags",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        coins=[CoinStack(denom="gp", count=50,
                         location=StorageLocation(kind="carried"))],
    )
    app = _make_app(tmp_path)
    save_character("tc-coin-stack", spec, tmp_path / "characters")
    html = TestClient(app, follow_redirects=False).get("/character/tc-coin-stack").text
    assert 'id="modal-coin-carried--gp"' in html
    # Coin modal composes the shared component: a qty box defaulting to 50.
    coin_modal = re.search(r'id="modal-coin-carried--gp".*?</div>\s*</div>\s*</div>',
                           html, re.S).group(0)
    assert 'class="stack-qty"' in coin_modal
    assert 'value="50"' in coin_modal and 'max="50"' in coin_modal
    # Drop posts a negative count to /coins/add (no Sell on coins).
    assert 'class="stack-neg-count"' in coin_modal
    assert 'value="-50"' in coin_modal
    # The bespoke Adjust box (value="-1") is gone; Convert stays.
    assert "/coins/convert" in coin_modal


def test_coin_modal_stack_actions_wrapped_in_row_actions(tmp_path):
    """The coin modal must wrap its stack_actions in a .row-actions container, the
    same composition items and gems use. Only that wrapper scopes the size CSS
    (.row-actions .btn{height:26px}) onto the Drop button so it matches the Qty
    box and Move select. Regression: coin Drop rendered out of size (btn-inline)
    because stack_actions sat bare in .ov-section."""
    import re
    from aose.characters import save_character
    spec = CharacterSpec(
        name="Moneybags",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        coins=[CoinStack(denom="gp", count=50,
                         location=StorageLocation(kind="carried"))],
    )
    app = _make_app(tmp_path)
    save_character("tc-coin-rowact", spec, tmp_path / "characters")
    html = TestClient(app, follow_redirects=False).get("/character/tc-coin-rowact").text
    coin_modal = re.search(r'id="modal-coin-carried--gp".*?</div>\s*</div>\s*</div>',
                           html, re.S).group(0)
    # stack_actions sits inside a .row-actions wrapper (same as item/gem modals).
    assert re.search(r'class="row-actions">\s*<div class="stack-actions"', coin_modal)


def test_gems_use_stack_actions_qty_box(tmp_path):
    """Gems compose stack_actions for the qty box + Move (sellable=False keeps the
    gem-specific sell routes)."""
    import re
    from aose.characters import save_character
    save_character("tc-gem-stack", _treasure_spec(), tmp_path / "characters")
    app = _make_app(tmp_path)
    html = TestClient(app, follow_redirects=False).get("/character/tc-gem-stack").text
    gem_modal = re.search(r'id="modal-gem-g1".*?</div>\s*</div>\s*</div>',
                          html, re.S).group(0)
    # Qty box defaulting to the gem stack size (2).
    assert 'class="stack-qty"' in gem_modal
    assert 'value="2"' in gem_modal and 'max="2"' in gem_modal
    # Move rides through stack_actions; gem-specific sell routes still present.
    assert "/inventory/move" in gem_modal
    assert "/gems/sell" in gem_modal


def test_plain_item_rows_have_stack_qty_and_consume(tmp_path):
    """A carried stacking item (torch) renders the shared qty box + a Consume
    (Use one) button via /inventory/consume."""
    import re
    from aose.characters import save_character
    spec = CharacterSpec(
        name="Torchbearer",
        abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        items=[ItemInstance(instance_id="torch5", catalog_id="torch", count=5,
                            location=StorageLocation(kind="carried"))],
    )
    app = _make_app(tmp_path)
    save_character("tc-item-stack", spec, tmp_path / "characters")
    html = TestClient(app, follow_redirects=False).get("/character/tc-item-stack").text
    modal = re.search(r'id="modal-item-carried-torch5".*?</div>\s*</div>\s*</div>',
                      html, re.S).group(0)
    assert 'class="stack-qty"' in modal
    assert 'value="5"' in modal and 'max="5"' in modal
    # Stacking items expose Consume (Use one) and Sell/Drop through the macro.
    assert "/inventory/consume" in modal
    assert "Sell…" in modal


def test_equippable_item_row_no_consume_count_one(tmp_path):
    """An equippable carried weapon rides stack_actions at count=1 with no Consume."""
    import re
    from aose.characters import save_character
    spec = CharacterSpec(
        name="Swordsman",
        abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        items=[ItemInstance(instance_id="sw1", catalog_id="sword",
                            location=StorageLocation(kind="carried"))],
    )
    app = _make_app(tmp_path)
    save_character("tc-weapon-stack", spec, tmp_path / "characters")
    html = TestClient(app, follow_redirects=False).get("/character/tc-weapon-stack").text
    modal = re.search(r'id="modal-item-carried-sw1".*?</div>\s*</div>\s*</div>',
                      html, re.S).group(0)
    # Equip is still offered (carried + equippable).
    assert "/equip" in modal
    # But no Consume for an equippable count-1 weapon.
    assert "/inventory/consume" not in modal
    # …and no quantity box: a count-1 non-stackable has nothing to pick a qty of.
    assert 'class="stack-qty"' not in modal


def test_non_stackable_item_modal_has_no_qty_box(tmp_path):
    """The shared qty box is for stacks only. Non-stackable rows (weapons,
    armour, enchanted) ride stack_actions at count=1 to get a uniform Move/Drop
    layout, but must NOT render a `.stack-qty` selector — there is no quantity
    to choose. Regression: every item modal showed a Qty box maxed at 1."""
    import re
    from aose.characters import save_character
    spec = CharacterSpec(
        name="Knight",
        abilities={"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral",
        items=[
            ItemInstance(instance_id="pl1", catalog_id="plate_mail",
                         location=StorageLocation(kind="carried")),
            ItemInstance(instance_id="sw1", catalog_id="sword",
                         location=StorageLocation(kind="stashed")),
        ],
    )
    app = _make_app(tmp_path)
    save_character("tc-noqty", spec, tmp_path / "characters")
    html = TestClient(app, follow_redirects=False).get("/character/tc-noqty").text
    for modal_id in ("modal-item-carried-pl1", "modal-item-stashed-sw1"):
        modal = re.search(rf'id="{modal_id}".*?</div>\s*</div>\s*</div>',
                          html, re.S).group(0)
        assert 'class="stack-qty"' not in modal, modal_id
