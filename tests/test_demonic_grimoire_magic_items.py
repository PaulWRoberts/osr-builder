"""Demonic Grimoire catalog coverage and real acquisition/derivation behavior."""
from pathlib import Path
import random
import re

import pytest

from aose.data.loader import GameData
from aose.engine import enchant, magic
from aose.engine.items import effective_item
from aose.engine.attacks import attack_profiles
from aose.engine.armor_class import armor_class
from aose.engine.attack_bonus import thac0
from aose.engine.equip import equip
from aose.engine.shop import shop_categories
from aose.engine.sources import source_content_categories
from aose.models import Ability, CharacterSpec, ClassEntry, ItemInstance, RuleSet
from aose.sheet.view import build_sheet
from tests.acquire_helpers import acquire, acquire_item
from tests.content_helpers import ALL_SOURCES, sources_except
from aose.paths import game_dir

DG = "ose_demonic_grimoire"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def data():
    return GameData.load(game_dir("ose"))


def pc(**kwargs):
    return CharacterSpec(name="Magic test", race_id="human", alignment="chaos",
                         abilities={a: 10 for a in Ability},
                         classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
                         **kwargs)


def test_catalog_covers_all_source_tables(data):
    items = [i for i in data.items.values() if i.source == DG and i.magic]
    assert len(items) == 48
    assert {category: sum(i.category == category for i in items) for category in
            ("miscellaneous_magic_items", "magic_potions", "magic_rings",
             "magic_rods_staves_wands", "scrolls")} == {
                 "miscellaneous_magic_items": 21, "magic_potions": 8,
                 "magic_rings": 8, "magic_rods_staves_wands": 8, "scrolls": 3}
    assert len([e for e in data.enchantments.values() if e.source == DG]) == 27
    assert all(i.description and i.cost_gp == 0 for i in items)
    assert {"demon_talisman_lesser", "demon_talisman_greater", "demon_talisman_demon_lord",
            "demonic_ichor_lesser", "demonic_ichor_greater", "ring_soul_trapping_empty",
            "ring_soul_trapping_occupied", "scroll_torment_lesser", "scroll_torment_greater"} <= data.items.keys()


def test_source_toggles_hide_both_catalog_and_enchantments(data):
    from aose.engine.acquire import catalog, sheet_context
    from aose.models import Ability, CharacterSpec, ClassEntry, RuleSet as _RS

    def _enchant_choices(d, rules=None):
        spec = CharacterSpec(name="x", alignment="neutral", abilities={a: 10 for a in Ability}, race_id="human",
                             classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
                             ruleset=rules or _RS(content_sources=ALL_SOURCES))
        return [e.model_dump() for e in catalog(d, sheet_context(spec, d)).enchant]
    assert "magic_items" in source_content_categories(data)[DG]
    rules = RuleSet(content_sources=ALL_SOURCES)
    assert any(i.id == "cloak_flayed_skin" for c in shop_categories(data, rules) for i in c.items)
    assert any(c["id"] == "chainmail_man_trap" for c in _enchant_choices(data, rules))
    rules.content_sources = sources_except(DG)
    assert not any(i.id == "cloak_flayed_skin" for c in shop_categories(data, rules) for i in c.items)
    assert not any(c["id"] == "chainmail_man_trap" for c in _enchant_choices(data, rules))


@pytest.mark.parametrize("ench_id,base,bonus", [
    ("chainmail_man_trap", "chain_mail", 1), ("armour_bleeding", "leather_armor", -1),
    ("leather_hell_wolf", "leather_armor", 1), ("leather_shardblast", "leather_armor", 2),
    ("plate_demon_skin", "plate_mail", 2), ("plate_martyr", "plate_mail", 2),
    ("shield_chaos", "shield", 1), ("shield_hungering", "shield", 2),
    ("sword_brimstone", "sword", 1), ("sword_soul_taker", "sword", 2),
    ("sword_imp_blade", "two_handed_sword", 2), ("axe_hells_midwife", "battle_axe", 2),
    ("chain_infernal", "chain", 1), ("dagger_berserker", "dagger", 1),
    ("dagger_bloody_eye", "dagger", 1), ("dagger_inquisitor", "dagger", 1),
    ("mace_crushing", "mace", 1), ("spear_demon_barb", "spear", 1),
    ("whip_serpentine", "whip", 1),
])
def test_enchantments_compose_on_correct_bases(data, ench_id, base, bonus):
    inst = enchant.new_enchanted_instance(base, ench_id, data)
    resolved = effective_item(inst, data)
    assert resolved.magic_bonus == bonus
    assert resolved.magic
    if ench_id.startswith(("chainmail", "armour", "leather", "plate")):
        assert resolved.weight_multiplier == 0.5
    if base not in {"dagger"}:
        assert not enchant.is_compatible(data.items["dagger"], data.enchantments[ench_id])


def test_cursed_entries_and_fire_save(data):
    assert all(data.enchantments[e].cursed for e in
               ("armour_bleeding", "plate_demon_skin", "sword_soul_taker"))
    from aose.engine.saves import situational_save_bonuses
    inst = enchant.new_enchanted_instance("plate_mail", "plate_demon_skin", data)
    character = pc(items=[inst])
    before = armor_class(character, data)
    equip(character, inst.instance_id, data=data)
    assert armor_class(character, data)[0] < before[0]
    assert any(b.bonus == 2 and "fire" in b.things for b in situational_save_bonuses(character, data))


def test_mask_modifies_melee_only_and_unequip_removes_bonus(data):
    mask = magic.new_magic_instance("mask_were_beast", data)
    character = pc(magic_items=[mask])
    before = attack_profiles(character, data)[0]
    character.magic_items = magic.equip_magic(character.magic_items, mask.instance_id, data)
    after = attack_profiles(character, data)[0]
    assert after.to_hit_ascending == before.to_hit_ascending + 2
    assert after.damage == "1d2+2"
    bow = ItemInstance(instance_id="bow", catalog_id="short_bow", equip="main_hand")
    character.items = [bow]
    assert attack_profiles(character, data)[1].to_hit_ascending == before.to_hit_ascending
    character.magic_items = magic.unequip_magic(character.magic_items, mask.instance_id)
    assert attack_profiles(character, data)[0].damage == before.damage


def test_gauntlets_thac0_never_worsens_better_attacker(data):
    inst = magic.new_magic_instance("gauntlets_unholy_strength", data)
    inst.equipped = True
    character = pc(magic_items=[inst])
    assert thac0(character, data) == 11
    character.classes[0].level = 14
    assert thac0(character, data) < 11


@pytest.mark.parametrize("item_id,low,high", [
    ("cloak_flayed_skin", 2, 20), ("rod_biting_blade", 1, 10), ("rod_chains", 1, 10),
    ("staff_demonic_power", 3, 30), ("staff_hellfire", 3, 30), ("staff_rot", 3, 30),
    ("wand_fleshwarping", 2, 20), ("wand_slime", 2, 20), ("wand_torment", 2, 20),
    ("cloak_shadows", 1, 1), ("ring_corrosion", 1, 1), ("ring_venom", 1, 1),
    ("demon_hand", 1, 1),
])
def test_charge_pools_are_per_instance_and_spendable(data, item_id, low, high):
    inst = magic.new_magic_instance(item_id, data, rng=random.Random(1))
    assert low <= inst.charges_max <= high
    used = magic.use_charge([inst], inst.instance_id)[0]
    assert used.charges_remaining == inst.charges_max - 1
    assert inst.charges_remaining == inst.charges_max


def test_unholy_reaver_does_not_grant_conditional_powers_unconditionally(data):
    from aose.engine.saves import saving_throws_detail
    inst = enchant.new_enchanted_instance("sword", "sword_unholy_reaver", data)
    character = pc(items=[inst])
    equip(character, inst.instance_id, data=data)
    profile = attack_profiles(character, data)[1]
    assert profile.to_hit_ascending == 1
    saves = saving_throws_detail(character, data)
    assert all(s.modified == s.base for s in saves.values())
    assert any(line.bonus == 4 and line.conditional for s in saves.values() for line in s.lines)


@pytest.mark.parametrize("enchantment_id", ["arrow_infernal", "arrow_heart_seeking"])
def test_arrow_picker_grant_loading_and_details(data, enchantment_id):
    from aose.engine.acquire import catalog, sheet_context
    from aose.models import Ability, CharacterSpec, ClassEntry, RuleSet as _RS

    def _enchant_choices(d, rules=None):
        spec = CharacterSpec(name="x", alignment="neutral", abilities={a: 10 for a in Ability}, race_id="human",
                             classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
                             ruleset=rules or _RS(content_sources=ALL_SOURCES))
        return [e.model_dump() for e in catalog(d, sheet_context(spec, d)).enchant]
    choice = next(c for c in _enchant_choices(data) if c["id"] == enchantment_id)
    assert "arrow" in {b["id"] for b in choice["bases"]}
    assert "crossbow_bolt" not in {b["id"] for b in choice["bases"]}
    inst = enchant.new_enchanted_instance("arrow", enchantment_id, data)
    assert inst.count == 1
    bow = ItemInstance(instance_id="bow", catalog_id="short_bow", equip="main_hand",
                       loaded_ammo_id=inst.instance_id)
    character = pc(items=[bow, inst])
    sheet = build_sheet(character, data)
    assert len(sheet.ammo) == 1
    assert data.enchantments[enchantment_id].description in sheet.ammo[0].detail.description
    carried = next(g for g in sheet.inventory_groups if g.kind == "carried")
    assert not carried.enchanted
    assert len(carried.ammo) == 1
    if enchantment_id == "arrow_infernal":
        assert attack_profiles(character, data)[1].to_hit_ascending == 1


def test_existing_magic_ammunition_can_be_granted_in_enchant_picker(data):
    from aose.engine.acquire import catalog, sheet_context
    from aose.models import Ability, CharacterSpec, ClassEntry, RuleSet as _RS

    def _enchant_choices(d, rules=None):
        spec = CharacterSpec(name="x", alignment="neutral", abilities={a: 10 for a in Ability}, race_id="human",
                             classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
                             ruleset=rules or _RS(content_sources=ALL_SOURCES))
        return [e.model_dump() for e in catalog(d, sheet_context(spec, d)).enchant]
    assert any(c["id"] == "arrows_plus_1" for c in _enchant_choices(data))
    assert enchant.new_enchanted_instance("arrow", "arrows_plus_1", data).count == 1


def _magic_modal(tmp_path, inst):
    """The rendered sheet's modal for one magic item (its row actions)."""
    from fastapi.testclient import TestClient
    from aose.characters import save_character
    from aose.web.app import create_app
    (tmp_path / "examples").mkdir(parents=True, exist_ok=True)
    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=tmp_path / "settings.json")
    save_character("magic", pc(magic_items=[inst]), tmp_path / "characters")
    html = TestClient(app).get("/character/magic").text
    start = html.index(f'id="modal-magic-{inst.instance_id}"')
    end = html.find('class="overlay', start)
    return html[start:end if end != -1 else len(html)]


@pytest.mark.parametrize("item_id", ["rod_chains", "staff_hellfire", "wand_slime"])
def test_nonwearable_charged_items_have_usable_controls(data, item_id, tmp_path):
    from aose.models.storage import StorageLocation
    inst = magic.new_magic_instance(item_id, data)
    html = _magic_modal(tmp_path / "full", inst)
    assert "/inventory/equip" not in html
    assert "/inventory/charge" in html
    assert "Use one" in html
    assert 'name="op" value="reset"' in html
    inst.charges_remaining = 0
    assert re.search(r"disabled[^>]*>Use one", _magic_modal(tmp_path / "empty", inst))
    stashed = magic.new_magic_instance(item_id, data)
    stashed.location = StorageLocation(kind="stashed")
    assert "Use one" not in _magic_modal(tmp_path / "stashed", stashed)


def test_daily_use_can_be_reset_after_spending(data, tmp_path):
    inst = magic.new_magic_instance("ring_venom", data)
    inst.equipped = True
    inst.charges_remaining = 0
    html = _magic_modal(tmp_path, inst)
    assert re.search(r"disabled[^>]*>Use one", html)
    assert 'name="op" value="reset"' in html


def test_contained_arrows_keep_special_rules_without_duplicate_gear(data):
    from aose.models import ContainerInstance
    from aose.models.storage import StorageLocation
    arrow = enchant.new_enchanted_instance("arrow", "arrow_infernal", data)
    arrow.location = StorageLocation(kind="container", id="bag")
    character = pc(items=[arrow], containers=[ContainerInstance(instance_id="bag", catalog_id="backpack")])
    carried = next(g for g in build_sheet(character, data).inventory_groups if g.kind == "carried")
    bag = carried.containers[0]
    assert not carried.ammo and not carried.enchanted and not bag.stowed_enchanted
    assert len(bag.stowed_ammo) == 1
    assert "each individual creature at most once per round" in bag.stowed_ammo[0].detail.description


def test_all_items_can_be_granted_and_managed_through_app(data, tmp_path):
    from fastapi.testclient import TestClient
    from aose.characters import load_character, save_character
    from aose.engine.magic import needs_instance
    from aose.web.app import create_app

    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=tmp_path / "examples", seed_from_examples=False)
    save_character("magic", pc(ruleset=RuleSet(content_sources=ALL_SOURCES)), tmp_path / "characters")
    catalog = [i for i in data.items.values() if i.source == DG and i.magic]
    enchantments = [e for e in data.enchantments.values() if e.source == DG]
    with TestClient(app, follow_redirects=False) as client:
        for item in catalog:
            response = acquire_item(client, "/character/magic", item.id, mode="add")
            assert response.status_code == 303, response.text
        for ench in enchantments:
            base = enchant.compatible_bases(ench, data)[0]
            response = acquire(client, "/character/magic", kind="enchanted", catalog_id=base.id, enchantment_id=ench.id)
            assert response.status_code == 303, response.text
        saved = load_character("magic", tmp_path / "characters")
        assert len(saved.magic_items) == sum(needs_instance(i) for i in catalog)
        assert len([i for i in saved.items if i.enchantment_id]) == 27
        mask = next(i for i in saved.magic_items if i.catalog_id == "mask_were_beast")
        response = client.post("/character/magic/inventory/equip",
                               data={"category": "magic", "instance_id": mask.instance_id})
        assert response.status_code == 303
        assert attack_profiles(load_character("magic", tmp_path / "characters"), data)[0].damage == "1d2+2"
        for category, instance_id in [
            ("magic", next(i.instance_id for i in saved.magic_items if i.catalog_id == "ring_venom")),
            ("enchanted", next(i.instance_id for i in saved.items if i.enchantment_id == "chainmail_man_trap")),
        ]:
            form = {"category": category, "instance_id": instance_id}
            assert client.post("/character/magic/inventory/charge", data=form).status_code == 303
            assert client.post("/character/magic/inventory/charge", data=form).status_code == 400
            assert client.post("/character/magic/inventory/charge", data={**form, "op": "reset"}).status_code == 303
        assert acquire_item(client, "/character/magic", "short_bow", mode="add").status_code == 303
        saved = load_character("magic", tmp_path / "characters")
        bow = next(i for i in saved.items if i.catalog_id == "short_bow")
        arrow = next(i for i in saved.items if i.enchantment_id == "arrow_infernal")
        assert client.post("/character/magic/inventory/equip",
                           data={"category": "item", "instance_id": bow.instance_id}).status_code == 303
        assert client.post("/character/magic/ammo/load", data={"weapon_instance_id": bow.instance_id,
                           "ammo_instance_id": arrow.instance_id}).status_code == 303
        assert attack_profiles(load_character("magic", tmp_path / "characters"), data)[1].to_hit_ascending == 1
        for suffix in ("", "/print"):
            response = client.get("/character/magic" + suffix)
            assert response.status_code == 200, response.text
            assert "Mask of the Were-Beast" in response.text
            assert "Arrow +1, Infernal" in response.text
        response = client.get("/character/magic")
        assert "each individual creature at most once per round" in response.text
        assert 'id="modal-magic-' + arrow.instance_id + '"' not in response.text
        assert 'name="source_ose_demonic_grimoire"' in client.get("/settings?new=1").text
