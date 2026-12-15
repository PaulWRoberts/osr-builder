import pytest

from aose.characters import load_character, save_character
from aose.characters.drafts import load_draft, save_draft
from aose.engine import acquire, companions
from aose.engine.acquire import default_count
from aose.engine.slots import carried_load
from aose.models import AnimalInstance
from aose.models.acquisition import AcquisitionLine
from aose.models.storage import StorageLocation
from aose.sheet.companions_view import _armor_options
from tests.acquire_helpers import acquire_item
from tests.slot_helpers import CARRIED, dw, hero, inside, item, ose, pack
from tests.test_acquire_routes import client  # noqa: F401  (fixture)
from tests.test_wizard_acquire import _equipment_draft


def _get(spec, data, item_id):
    acquire.apply(spec, AcquisitionLine(kind="catalog", catalog_id=item_id,
                                        count=default_count(data.items[item_id])), data)


def _where(spec, item_id):
    return [i.location for i in spec.items if i.catalog_id == item_id]


def test_gear_goes_to_the_backpack_before_a_sack():
    data = ose()
    spec = hero(data, containers=[pack("sack_large", "sk"), pack("backpack", "bp")])
    _get(spec, data, "rope_50ft")
    assert _where(spec, "rope_50ft") == [inside("bp")]


def test_weapons_armour_ammo_and_worn_magic_land_carried():
    data = ose()
    spec = hero(data, containers=[pack("backpack", "bp")])
    for item_id in ("sword", "chain_mail", "shield", "arrow"):
        _get(spec, data, item_id)
        assert _where(spec, item_id) == [CARRIED]
    _get(spec, data, "ring_protection_plus_1")
    assert [m.location for m in spec.magic_items] == [CARRIED]
    _get(spec, data, "potion_healing")
    assert _where(spec, "potion_healing") == [inside("bp")]


def test_gear_before_backpack_lands_loose_and_stays():      # Review Focus 1
    data = ose()
    spec = hero(data)
    _get(spec, data, "torch")
    _get(spec, data, "backpack")
    assert _where(spec, "torch") == [CARRIED]
    assert carried_load(spec, data).equipped == 2


def test_full_containers_fall_through_then_land_loose():    # Review Focus 1, twin capacity 10
    data = dw()
    spec = hero(data, containers=[pack("backpack", "bp"), pack("sack_small", "sk")],
                items=[item("crowbar", 10, at=inside("bp"))])
    _get(spec, data, "lantern")
    assert _where(spec, "lantern") == [inside("sk")]
    spec.items.append(item("crowbar", 9, at=inside("sk")))
    _get(spec, data, "pole_10ft")
    assert _where(spec, "pole_10ft") == [CARRIED]


def test_outside_slot_mode_everything_lands_carried():
    data = ose()
    spec = hero(data, encumbrance="detailed", containers=[pack("backpack", "bp")])
    _get(spec, data, "rope_50ft")
    assert _where(spec, "rope_50ft") == [CARRIED]


def test_sheet_buy_stows(client):
    save_character("hero", hero(ose(), coins=100, containers=[pack("backpack", "bp")]),
                   client._characters_dir)
    assert acquire_item(client, "/character/hero", "rope_50ft", mode="buy").status_code == 303
    assert _where(load_character("hero", client._characters_dir), "rope_50ft") == [inside("bp")]


def test_wizard_buy_stows(tmp_path):
    client, draft_id = _equipment_draft(tmp_path)
    draft = load_draft(draft_id, tmp_path / "drafts")
    draft["ruleset"]["encumbrance"] = "slots"
    save_draft(draft_id, draft, tmp_path / "drafts")
    for item_id in ("backpack", "rope_50ft"):
        assert acquire_item(client, f"/wizard/{draft_id}", item_id, mode="buy").status_code == 303
    draft = load_draft(draft_id, tmp_path / "drafts")
    pack_id = draft["containers"][0]["instance_id"]
    assert [i["location"] for i in draft["items"] if i["catalog_id"] == "rope_50ft"] == [
        {"kind": "container", "id": pack_id}]


def test_barding_lands_carried_and_goes_on_the_horse():         # phase review I1
    data = ose()
    spec = hero(data, containers=[pack("backpack", "bp")])
    _get(spec, data, "riding_horse")
    _get(spec, data, "horse_barding")
    assert _where(spec, "horse_barding") == [CARRIED]
    horse = spec.animals[0].instance_id
    spec.items, spec.animals = companions.assign_armor(
        spec.items, spec.animals, horse, "horse_barding", data, containers=spec.containers)
    assert spec.animals[0].armor_id == "horse_barding"
    assert _where(spec, "horse_barding") == []


def test_barding_in_a_backpack_or_the_stash_can_go_on_but_not_from_another_carrier():
    data = ose()
    stash = StorageLocation(kind="stashed")
    mule = StorageLocation(kind="animal", id="mule")
    spec = hero(data, containers=[pack("backpack", "bp"), pack("sack_large", "sk", at=mule)])
    spec.animals = [AnimalInstance(instance_id="horse", catalog_id="riding_horse"),
                    AnimalInstance(instance_id="mule", catalog_id="mule")]
    on_mule = [item("horse_barding", at=mule), item("horse_barding", at=inside("sk"))]
    spec.items = list(on_mule)
    with pytest.raises(ValueError, match="not in inventory"):
        companions.assign_armor(spec.items, spec.animals, "horse", "horse_barding", data,
                                containers=spec.containers)
    assert _armor_options(data.items["riding_horse"], spec, "horse", data) == []
    for where in (inside("bp"), stash):
        spec.items = [*on_mule, item("horse_barding", at=where)]
        assert _armor_options(data.items["riding_horse"], spec, "horse", data) == [
            ("horse_barding", "Horse barding")]
        items, animals = companions.assign_armor(spec.items, spec.animals, "horse",
                                                 "horse_barding", data, containers=spec.containers)
        assert animals[0].armor_id == "horse_barding"
        assert [i.location for i in items] == [mule, inside("sk")]


def test_putting_on_one_of_two_bardings_keeps_the_other():
    data = ose()
    spec = hero(data, items=[item("horse_barding", 2)])
    spec.animals = [AnimalInstance(instance_id="horse", catalog_id="riding_horse")]
    items, _ = companions.assign_armor(spec.items, spec.animals, "horse", "horse_barding", data)
    assert [(i.catalog_id, i.count) for i in items] == [("horse_barding", 1)]


def test_a_stack_tops_up_a_partial_bundle_before_skipping_a_container():   # review M5
    data = dw()                                     # twin: a torch bundle is 6, backpack 10
    spec = hero(data, containers=[pack("backpack", "bp"), pack("sack_small", "sk")],
                items=[item("crowbar", 9, at=inside("bp")), item("torch", 3, at=inside("bp"))])
    acquire.apply(spec, AcquisitionLine(kind="catalog", catalog_id="torch", count=3), data)
    assert [(i.location, i.count) for i in spec.items if i.catalog_id == "torch"] == [
        (inside("bp"), 6)]
    acquire.apply(spec, AcquisitionLine(kind="catalog", catalog_id="torch", count=1), data)
    assert [(i.location, i.count) for i in spec.items if i.catalog_id == "torch"] == [
        (inside("bp"), 6), (inside("sk"), 1)]


def _sources(spec):
    return [(s.kind, s.location) for s in spec.spell_sources]


def test_spell_books_scrolls_and_grimoires_are_stowed():         # review M2, spec §6a
    data = ose()
    spec = hero(data, containers=[pack("backpack", "bp")])
    spell = next(s for s in data.spells.values() if s.level == 1 and "magic_user" in s.spell_lists)
    for source_kind in ("spellbook", "scroll"):
        acquire.apply(spec, AcquisitionLine(kind="spell_source", source_kind=source_kind,
                                            caster_type="arcane", spell_ids=[spell.id]), data)
    acquire.apply(spec, AcquisitionLine(kind="catalog",
                                        catalog_id="grimoire_book_of_the_hideous_frog"), data)
    assert [loc for _, loc in _sources(spec)] == [inside("bp")] * 3
    assert carried_load(spec, data).packed == 3


def test_a_spell_book_skips_a_full_container_and_lands_carried_outside_slot_mode():
    data = dw()
    spec = hero(data, containers=[pack("backpack", "bp"), pack("sack_small", "sk")],
                items=[item("crowbar", 10, at=inside("bp"))])
    spell = next(s for s in data.spells.values() if s.level == 1 and "magic_user" in s.spell_lists)
    line = AcquisitionLine(kind="spell_source", source_kind="spellbook", caster_type="arcane",
                           spell_ids=[spell.id])
    acquire.apply(spec, line, data)
    assert _sources(spec) == [("spellbook", inside("sk"))]
    spec = hero(data, encumbrance="detailed", containers=[pack("backpack", "bp")])
    acquire.apply(spec, line, data)
    assert _sources(spec) == [("spellbook", CARRIED)]
