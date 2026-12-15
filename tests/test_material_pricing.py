"""Material prices, buying and the shop/enchant catalog (CC5 p16-17, spec §4/§8)."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.loader import GameData
from aose.engine import acquire, shop
from aose.engine.attacks import attack_profiles
from aose.engine.currency import RATES
from aose.engine.items import effective_item, instance_price_cp, item_weight_cn, unit_price_cp
from aose.models import CharacterSpec, ClassEntry, CoinStack, ItemInstance, RuleSet
from aose.models.acquisition import AcquisitionLine
from aose.models.storage import StorageLocation
from aose.web.app import create_app
from tests.acquire_helpers import acquire as post_acquire
from tests.content_helpers import ALL_SOURCES
from aose.paths import game_dir

DATA_DIR = game_dir("ose")

BRONZE_AGE = dict(weaker_materials=True, dominant_material="bronze",
                  enhanced_materials=True, content_sources=ALL_SOURCES)


@pytest.fixture(scope="module")
def game_data():
    return GameData.load(DATA_DIR)


def _inst(cid, **kw):
    return ItemInstance(instance_id=uuid4().hex, catalog_id=cid, **kw)


def _spec(items=(), ruleset=None, coins=None):
    return CharacterSpec(
        name="Hero", abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10,
                                "CON": 10, "CHA": 10}, race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        alignment="neutral", items=list(items), ruleset=ruleset or RuleSet(),
        coins=coins if coins is not None else [CoinStack(denom="gp", count=100)])


def _carried_cp(spec):
    return sum(c.count * RATES[c.denom] for c in spec.coins if c.location.kind == "carried")


def _row(catalog, item_id):
    return next(i for cat in catalog.shop for i in cat.items if i.id == item_id)


# ── unit prices ──────────────────────────────────────────────────────────────

def test_silver_dagger_costs_30(game_data):
    assert unit_price_cp("dagger", "silver", game_data, RuleSet()) == 3000


def test_silver_arrow_costs_5_each(game_data):
    assert unit_price_cp("arrow", "silver", game_data, RuleSet()) == 500


def test_silver_bolt_rounds_up_to_copper(game_data):
    assert unit_price_cp("crossbow_bolt", "silver", game_data, RuleSet(enhanced_materials=True)) == 660


def test_bronze_dominant_prices(game_data):
    r = RuleSet(weaker_materials=True, dominant_material="bronze", enhanced_materials=True,
                content_sources=ALL_SOURCES)
    assert unit_price_cp("sword", None, game_data, r) == 5000          # steel ×5
    assert unit_price_cp("sword", "bronze", game_data, r) == 1000
    assert unit_price_cp("sword", "adamantine", game_data, r) == 500000


def test_non_material_items_keep_catalog_price_in_a_bronze_world(game_data):
    r = RuleSet(weaker_materials=True, dominant_material="bronze", content_sources=ALL_SOURCES)
    assert unit_price_cp("rope_50ft", None, game_data, r) == \
        game_data.items["rope_50ft"].cost_gp * 100
    assert unit_price_cp("leather_armor", None, game_data, r) == 2000
    assert unit_price_cp("shield", None, game_data, r) == 1000
    assert unit_price_cp("arrow", None, game_data, r) == 500          # bundle price
    assert unit_price_cp("chain_mail", None, game_data, r) == 20000   # steel ×5


def test_bone_dagger_in_a_steel_world_is_fractional(game_data):
    r = RuleSet(weaker_materials=True)
    assert unit_price_cp("dagger", "bone", game_data, r) == 150


def test_destroyed_is_worthless(game_data):
    dagger = _inst("dagger", material_id="silver")
    assert instance_price_cp(dagger, game_data, RuleSet()) == 3000
    broken = dagger.model_copy(update={"condition": "broken"})
    assert instance_price_cp(broken, game_data, RuleSet()) == 3000
    gone = dagger.model_copy(update={"condition": "destroyed"})
    assert instance_price_cp(gone, game_data, RuleSet()) == 0
    for mode in ("sell", "refund"):
        spec = _spec([gone.model_copy()])
        before = _carried_cp(spec)
        shop.sell_instance(spec, gone.instance_id, mode, game_data)
        assert _carried_cp(spec) == before and not spec.items


def test_instance_price_ignores_enchantment(game_data):
    sword = _inst("sword", enchantment_id="sword_plus_1")
    assert instance_price_cp(sword, game_data, RuleSet()) == 1000


# ── shop catalog ─────────────────────────────────────────────────────────────

def test_shop_row_defaults_to_dominant(game_data):
    ctx = acquire.wizard_context(RuleSet(**BRONZE_AGE), ["fighter"], game_data)
    catalog = acquire.catalog(game_data, ctx)
    sword = _row(catalog, "sword")
    assert sword.materials[0].id == "" and sword.materials[0].name == "Steel"
    assert sword.materials[0].cost_gp == 50
    by_id = {m.id: m for m in sword.materials}
    assert {"bone", "bronze", "stone", "adamantine", "mithral", "silver"} <= set(by_id)
    assert by_id["bronze"].cost_gp == 10 and by_id["adamantine"].cost_gp == 5000
    assert [m.id for m in sword.materials if m.default] == ["bronze"]
    assert sword.cost_gp == 50
    assert _row(catalog, "leather_armor").materials == []
    # each option weighs what that material makes it: mithral halves
    two_hander = {m.id: m.weight_cn for m in _row(catalog, "two_handed_sword").materials}
    assert two_hander[""] == two_hander["bronze"] == 150 and two_hander["mithral"] == 75


def test_shop_row_steel_world_offers_silver_on_dagger_and_arrow(game_data):
    catalog = acquire.catalog(game_data, acquire.wizard_context(RuleSet(), ["fighter"], game_data))
    dagger = _row(catalog, "dagger")
    assert [(m.id, m.name, m.cost_gp, m.default) for m in dagger.materials] == [
        ("", "Steel", 3, True), ("silver", "Silver", 30, False)]
    arrow = _row(catalog, "arrow")
    assert [(m.id, m.cost_gp, m.bundle_count) for m in arrow.materials] == [
        ("", 5, 20), ("silver", 5, 1)]
    assert _row(catalog, "sword").materials == []
    assert _row(catalog, "rope_50ft").materials == []


def test_enchant_bases_carry_materials(game_data):
    ctx = acquire.sheet_context(_spec(ruleset=RuleSet(**BRONZE_AGE)), game_data)
    choice = next(c for c in acquire.catalog(game_data, ctx).enchant if c.id == "sword_plus_1")
    base = next(b for b in choice.bases if b.id == "sword")
    assert base.materials[0].id == ""
    assert "adamantine" in {m.id for m in base.materials}


# ── validate / buy ───────────────────────────────────────────────────────────

def test_validate_material(game_data):
    ctx = acquire.sheet_context(_spec(), game_data)
    bad = AcquisitionLine(kind="catalog", catalog_id="sword", material_id="bronze")
    with pytest.raises(acquire.AcquisitionError, match="Bronze is not available under these rules."):
        acquire.validate(bad, game_data, ctx, "add")
    bronze_ctx = acquire.sheet_context(_spec(ruleset=RuleSet(**BRONZE_AGE)), game_data)
    with pytest.raises(acquire.AcquisitionError, match="Bronze cannot be used for Shield."):
        acquire.validate(AcquisitionLine(kind="catalog", catalog_id="shield",
                                         material_id="bronze"), game_data, bronze_ctx, "add")
    with pytest.raises(acquire.AcquisitionError):
        acquire.validate(AcquisitionLine(kind="catalog", catalog_id="rope_50ft",
                                         material_id="silver"), game_data, ctx, "add")
    with pytest.raises(acquire.AcquisitionError):
        acquire.validate(AcquisitionLine(kind="catalog", catalog_id="dagger",
                                         material_id="unobtainium"), game_data, ctx, "add")
    acquire.validate(AcquisitionLine(kind="catalog", catalog_id="dagger",
                                     material_id="silver"), game_data, ctx, "buy")
    with pytest.raises(acquire.AcquisitionError, match="1 at a time"):
        acquire.validate(AcquisitionLine(kind="catalog", catalog_id="arrow", count=20,
                                         material_id="silver"), game_data, ctx, "buy")
    with pytest.raises(acquire.AcquisitionError):
        acquire.validate(AcquisitionLine(kind="enchanted", catalog_id="sword",
                                         enchantment_id="sword_plus_1", material_id="bronze"),
                         game_data, ctx, "add")


def test_buy_fractional_price_with_gold_only_makes_change(game_data):
    spec = _spec(ruleset=RuleSet(enhanced_materials=True, content_sources=ALL_SOURCES),
                 coins=[CoinStack(denom="gp", count=10)])
    line = AcquisitionLine(kind="catalog", catalog_id="crossbow_bolt", material_id="silver")
    acquire.buy(spec, line, game_data, spec.ruleset)
    assert _carried_cp(spec) == 1000 - 660
    [bolt] = spec.items
    assert (bolt.catalog_id, bolt.material_id, bolt.count) == ("crossbow_bolt", "silver", 1)


def test_enchanted_line_keeps_material(game_data):
    spec = _spec(ruleset=RuleSet(**BRONZE_AGE))
    acquire.apply(spec, AcquisitionLine(kind="enchanted", catalog_id="sword",
                                        enchantment_id="sword_plus_1",
                                        material_id="adamantine"), game_data)
    [sword] = spec.items
    assert sword.material_id == "adamantine"
    assert effective_item(sword, game_data).name == "Adamantine Sword +1"


def test_spend_cp_pays_exact_and_makes_small_change(game_data):
    spec = _spec(coins=[CoinStack(denom="sp", count=3), CoinStack(denom="gp", count=2)])
    shop.spend_cp(spec, 150)
    assert _carried_cp(spec) == 230 - 150


def test_owned_bronze_sword_survives_rule_off(game_data):
    sword = _inst("sword", material_id="bronze")
    mail = _inst("chain_mail", material_id="bronze")
    assert effective_item(sword, game_data).name == "Bronze Sword"
    assert effective_item(mail, game_data).ac_descending == 6
    catalog = acquire.catalog(game_data, acquire.sheet_context(_spec([sword, mail]), game_data))
    assert "bronze" not in {m.id for m in _row(catalog, "sword").materials}
    assert _row(catalog, "chain_mail").materials == []
    # still worth its (steel-dominant) bronze price: 10 gp × ¾
    assert instance_price_cp(sword, game_data, RuleSet()) == 750


def test_sell_value_follows_dominant_change(game_data):
    sword = _inst("sword", material_id="bronze")
    spec = _spec([sword.model_copy()], ruleset=RuleSet(weaker_materials=True,
                                                         dominant_material="bronze",
                                                         content_sources=ALL_SOURCES))
    before = _carried_cp(spec)
    shop.sell_instance(spec, sword.instance_id, "sell", game_data)
    assert _carried_cp(spec) - before == 500                 # half of 10 gp
    spec = _spec([sword.model_copy()], ruleset=RuleSet(weaker_materials=True))
    shop.sell_instance(spec, sword.instance_id, "sell", game_data)
    assert _carried_cp(spec) - before == 375                 # half of 7½ gp, exact
    spec = _spec([sword.model_copy()], ruleset=RuleSet(weaker_materials=True))
    shop.sell_instance(spec, sword.instance_id, "refund", game_data)
    assert _carried_cp(spec) - before == 750


def test_plain_bundle_sell_and_refund(game_data):
    spec = _spec([_inst("arrow", count=20)])
    iid = spec.items[0].instance_id
    before = _carried_cp(spec)
    shop.sell_instance(spec, iid, "sell", game_data, count=4)   # 4 × 12.5 cp
    assert _carried_cp(spec) - before == 50
    shop.sell_instance(spec, iid, "refund", game_data, count=16)  # no whole bundle left
    assert _carried_cp(spec) - before == 50


# ── weight helper ────────────────────────────────────────────────────────────

def test_item_weight_cn_same_carried_or_in_a_container(game_data):
    from aose.engine.encumbrance import equipment_weight_cn
    from aose.engine.storage import location_load_cn
    from aose.models import ContainerInstance
    r = RuleSet(enhanced_materials=True, content_sources=ALL_SOURCES)
    sword = _inst("sword", material_id="mithral")
    assert item_weight_cn(effective_item(sword, game_data)) == \
        game_data.items["sword"].weight_cn // 2
    assert equipment_weight_cn(_spec([sword], ruleset=r), game_data) == \
        game_data.items["sword"].weight_cn // 2
    sack = ContainerInstance(instance_id="sack", catalog_id="sack_large")
    inside = sword.model_copy(update={"location": StorageLocation(kind="container", id="sack")})
    spec = _spec([inside], ruleset=r)
    spec.containers.append(sack)
    assert location_load_cn(spec, StorageLocation(kind="container", id="sack"), game_data) == \
        game_data.items["sword"].weight_cn // 2


# ── names everywhere ─────────────────────────────────────────────────────────

def test_inventory_rows_use_effective_name_and_material_price(game_data):
    from aose.sheet.view import _instance_row
    r = RuleSet(weaker_materials=True, dominant_material="bronze", content_sources=ALL_SOURCES)
    row = _instance_row(_inst("dagger", material_id="silver"), game_data, ruleset=RuleSet())
    assert (row.name, row.cost_gp, row.sell_gp) == ("Silver Dagger", 30, 15)
    row = _instance_row(_inst("sword", material_id="bronze", condition="bent"), game_data,
                        ruleset=r)
    assert (row.name, row.cost_gp, row.sell_gp) == ("Bronze Sword (bent)", 10, 5)
    row = _instance_row(_inst("sword", material_id="bronze", condition="bent"), game_data,
                        ruleset=RuleSet(weaker_materials=True))
    assert (row.cost_gp, row.sell_gp) == (7.5, 3.75)


def test_party_stash_and_award_names_show_material(game_data):
    from aose.campaigns.awards import AwardsService
    from aose.engine import party_stash
    dagger = _inst("dagger", material_id="silver")
    assert party_stash._name(dagger, game_data) == "Silver Dagger"
    service = AwardsService.__new__(AwardsService)
    service.data = game_data
    line = AcquisitionLine(kind="catalog", catalog_id="dagger", material_id="silver")
    assert service._line_name(line) == ("Silver Dagger", None)
    line = AcquisitionLine(kind="enchanted", catalog_id="sword", enchantment_id="sword_plus_1",
                           material_id="bronze", identified=False)
    name, disguise = service._line_name(line)
    assert name == "Bronze Sword +1" and disguise == "Unidentified Bronze Sword"


# ── routes ───────────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path):
    characters_dir = tmp_path / "characters"
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    app = create_app(
        data_dir=DATA_DIR, characters_dir=characters_dir, drafts_dir=tmp_path / "drafts",
        examples_dir=examples_dir, settings_path=tmp_path / "settings.json",
    )
    c = TestClient(app, follow_redirects=False)
    c._characters_dir = characters_dir
    return c


def test_buy_rejects_material_when_rule_off(client):
    save_character("hero", _spec(), client._characters_dir)
    r = post_acquire(client, "/character/hero", mode="buy", kind="catalog",
                     catalog_id="sword", material_id="bronze")
    assert r.status_code == 400
    assert r.json()["detail"] == "Bronze is not available under these rules."
    r = post_acquire(client, "/character/hero", mode="buy", kind="catalog",
                     catalog_id="dagger", material_id="silver")
    assert r.status_code == 303
    spec = load_character("hero", client._characters_dir)
    assert [(i.catalog_id, i.material_id) for i in spec.items] == [("dagger", "silver")]
    assert _carried_cp(spec) == 7000


def test_silver_arrows_merge_and_stay_apart_from_plain(client, game_data):
    save_character("hero", _spec(), client._characters_dir)
    assert post_acquire(client, "/character/hero", mode="buy", kind="catalog",
                        catalog_id="arrow", count=20).status_code == 303
    for _ in range(2):
        r = post_acquire(client, "/character/hero", mode="buy", kind="catalog",
                         catalog_id="arrow", material_id="silver")
        assert r.status_code == 303, r.text
    assert post_acquire(client, "/character/hero", mode="buy", kind="catalog",
                        catalog_id="arrow", material_id="silver", count=20).status_code == 400
    assert post_acquire(client, "/character/hero", kind="catalog",
                        catalog_id="short_bow").status_code == 303
    spec = load_character("hero", client._characters_dir)
    arrows = sorted((i.material_id or "", i.count) for i in spec.items if i.catalog_id == "arrow")
    assert arrows == [("", 20), ("silver", 2)]
    assert _carried_cp(spec) == 10000 - 500 - 2 * 500
    bow = next(i for i in spec.items if i.catalog_id == "short_bow")
    silver = next(i for i in spec.items if i.material_id == "silver")
    assert client.post("/character/hero/ammo/load", data={
        "weapon_instance_id": bow.instance_id,
        "ammo_instance_id": silver.instance_id}).status_code == 303
    spec = load_character("hero", client._characters_dir)
    next(i for i in spec.items if i.catalog_id == "short_bow").equip = "main_hand"
    profile = next(p for p in attack_profiles(spec, game_data) if not p.unarmed)
    assert any(n.startswith("Silver") for n in profile.notes)


def test_wizard_buy_keeps_copper_change(tmp_path):
    from aose.characters.drafts import load_draft, save_draft
    from tests.wizard_helpers import drive_wizard_to_equipment, wizard_client
    client = wizard_client(tmp_path)
    draft_id = drive_wizard_to_equipment(client, tmp_path)
    draft = load_draft(draft_id, tmp_path / "drafts")
    draft["gold"] = 100
    draft["ruleset"] = {**draft.get("ruleset", {}), "weaker_materials": True,
                        "content_sources": ALL_SOURCES}
    save_draft(draft_id, draft, tmp_path / "drafts")
    r = post_acquire(client, f"/wizard/{draft_id}", mode="buy", kind="catalog",
                     catalog_id="dagger", material_id="bone")        # 1½ gp
    assert r.status_code == 303, r.text
    draft = load_draft(draft_id, tmp_path / "drafts")
    assert (draft["gold"], draft["change"]) == (98, {"sp": 5})
    payload = client.get(f"/wizard/{draft_id}/equipment",
                         headers={"X-AOSE-SPA": "1"}).json()["data"]
    assert payload["gold"] == 98.5
    assert client.post(f"/wizard/{draft_id}/finalize").status_code == 303
    cid = next(client._characters_dir.iterdir()).stem
    spec = load_character(cid, client._characters_dir)
    assert _carried_cp(spec) == 9850
    assert [(i.catalog_id, i.material_id) for i in spec.items] == [("dagger", "bone")]


def test_insufficient_funds_message_shows_fractional_gp(game_data):
    spec = _spec(ruleset=RuleSet(enhanced_materials=True, content_sources=ALL_SOURCES),
                 coins=[CoinStack(denom="gp", count=6)])
    with pytest.raises(shop.InsufficientFunds, match=r"need 6\.6 gp; only 6 gp on hand"):
        acquire.buy(spec, AcquisitionLine(kind="catalog", catalog_id="crossbow_bolt",
                                          material_id="silver"), game_data, spec.ruleset)
    assert _carried_cp(spec) == 600 and not spec.items


# ── the CC5 rules do nothing without the CC5 book ───────────────────────────

def test_cc5_rules_without_the_book_change_nothing(game_data):
    off = RuleSet(weaker_materials=True, dominant_material="bronze", enhanced_materials=True)
    assert unit_price_cp("sword", None, game_data, off) == unit_price_cp(
        "sword", None, game_data, RuleSet())
    ctx = acquire.sheet_context(_spec(ruleset=off), game_data)
    catalog = acquire.catalog(game_data, ctx)
    assert {m.id for m in _row(catalog, "sword").materials} <= {""}
    assert [m.id for m in _row(catalog, "dagger").materials if m.id] == ["silver"]
    assert [m.id for m in _row(catalog, "arrow").materials if m.id] == ["silver"]
    with pytest.raises(acquire.AcquisitionError, match="Silver cannot be used for Sword."):
        acquire.validate(AcquisitionLine(kind="catalog", catalog_id="sword",
                                         material_id="silver"), game_data, ctx, "add")
    # with the book in play, the rules bite again
    on = RuleSet(**BRONZE_AGE)
    assert unit_price_cp("sword", None, game_data, on) == 5 * unit_price_cp(
        "sword", None, game_data, RuleSet())
    ids = {m.id for m in _row(acquire.catalog(
        game_data, acquire.sheet_context(_spec(ruleset=on), game_data)), "sword").materials}
    assert {"bone", "bronze", "stone", "silver", "adamantine", "mithral"} <= ids


# ── worn and wielded rows weigh what the instance weighs ────────────────────

def test_worn_and_wielded_rows_show_effective_weight(game_data):
    from aose.sheet.view import build_sheet
    rules = RuleSet(enhanced_materials=True, content_sources=ALL_SOURCES)
    mail = _inst("chain_mail", material_id="mithral", equip="armor")
    sword = _inst("sword", material_id="mithral", equip="main_hand")
    sheet = build_sheet(_spec([mail, sword], ruleset=rules), game_data)
    carried = next(g for g in sheet.inventory_groups if g.kind == "carried")
    [worn] = [e for e in carried.equipped_worn if e.slot == "armor"]
    assert worn.weight_cn == game_data.items["chain_mail"].weight_cn // 2
    [atk] = [a for a in carried.equipped_attacks if a.weapon_id == "sword"]
    assert atk.weight_cn == game_data.items["sword"].weight_cn // 2
    assert all("weight_cn" not in m.model_dump() for m in sheet.item_meta.values())
