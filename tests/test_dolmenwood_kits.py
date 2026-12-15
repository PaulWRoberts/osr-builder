"""Dolmenwood's starting kits and trinkets (two games, Phase 2b Task 4).

Rules: the Dolmenwood Player's Book (DPB). p19 Roll Equipment (the kit is the
standard way; Buying Equipment is the optional rule), the class kits (fighter
p64, hunter p68, knight p70, thief p74), the kindred trinkets (d100, e.g.
breggle p34) and the mossling's rolled armour (p49)."""
import json
import random

import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character
from aose.characters.drafts import load_draft, save_draft
from aose.data.games import Games
from aose.data.loader import _validate_kits
from aose.engine import quick_equipment as qe
from aose.engine.presets import builtin_presets, preset_summary
from aose.models import CharacterSpec, RuleSet
from aose.models.kit import KitData
from aose.models.storage import StorageLocation
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR

SPA = {"X-AOSE-SPA": "1"}
CARRIED = StorageLocation(kind="carried")
ABILITIES = {"STR": 15, "INT": 11, "WIS": 12, "DEX": 13, "CON": 14, "CHA": 13}
SHIELD_ROWS = (2, 4, 6)


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


def first_grant(row) -> str:
    return row.grants[0].item_id


def table_ids(table) -> list[tuple[int, list[str]]]:
    return [(r.span, [g.item_id for g in r.grants]) for r in table.rows]


# ── The data, checked against the book ─────────────────────────────────────

def test_adventuring_items_table(dw):
    t = dw.quick_equipment.tables["adventuring_items"]
    assert (t.dice(), len(t.rows)) == ("1d20", 20)
    assert first_grant(t.rows[0]) == "bedroll" and first_grant(t.rows[12]) == "rope"
    assert [g.item_id for g in t.rows[7].grants] == ["ink", "quill", "paper"]
    assert (t.rows[18].grants[0].item_id, t.rows[18].grants[0].n) == ("torches", 3)


def test_the_general_kit_follows_p19(dw):
    kit = dw.quick_equipment
    assert kit.default_method == "kit"
    assert [s.step for s in kit.steps] == ["items", "items", "gold", "class", "choose", "race"]
    general, backpack, gold = kit.steps[:3]
    assert [g.item_id for g in general.items] == ["clothes_common", "belt_pouch"]
    assert [(g.item_id, g.n) for g in backpack.items] == [
        ("backpack", 1), ("rations_preserved", 2), ("waterskin", 1), ("tinder_box", 1)]
    assert backpack.into == "backpack"
    assert (gold.dice, gold.into) == ("3d6", "belt_pouch")
    choose = kit.steps[4]
    assert (choose.table, choose.picks, choose.up_to) == ("adventuring_items", 4, True)


def test_fighter_armour_and_weapon_tables(dw):
    kit = dw.classes["fighter"].kit
    assert [(s.step, s.id, getattr(s, "rolls", None)) for s in kit.steps] == [
        ("roll", "armour", 1), ("roll", "weapons", 2)]
    assert table_ids(kit.tables["armour"]) == [
        (1, ["leather_armour"]), (1, ["leather_armour", "shield"]), (1, ["chainmail"]),
        (1, ["chainmail", "shield"]), (1, ["plate_mail"]), (1, ["plate_mail", "shield"])]
    assert table_ids(kit.tables["weapons"]) == [
        (1, ["crossbow", "quarrels"]), (1, ["dagger"]), (1, ["longsword"]), (1, ["mace"]),
        (1, ["shortsword"]), (1, ["spear"])]
    assert kit.tables["weapons"].rows[0].grants[1].n == 20


def test_hunter_and_knight_kits_substitute_for_small_characters(dw):
    hunter, knight = dw.classes["hunter"].kit, dw.classes["knight"].kit
    assert table_ids(hunter.tables["armour"]) == [(3, ["leather_armour"]),
                                                  (3, ["leather_armour", "shield"])]
    assert table_ids(hunter.tables["weapons"]) == [
        (1, ["dagger"]), (1, ["longsword"]), (2, ["longbow", "arrows"]), (1, ["shortsword"]),
        (1, ["sling", "sling_stones"])]
    assert hunter.tables["weapons"].rows[2].grants[0].by_size == {"small": "shortbow"}
    assert table_ids(knight.tables["armour"]) == [
        (1, ["chainmail"]), (2, ["chainmail", "shield"]), (1, ["plate_mail"]),
        (2, ["plate_mail", "shield"])]
    assert table_ids(knight.tables["weapons"]) == [
        (1, ["dagger"]), (3, ["lance"]), (1, ["longsword"]), (1, ["mace"])]
    assert knight.tables["weapons"].rows[1].grants[0].by_size == {"small": "spear"}


def test_thief_kit_has_thieves_tools(dw):
    kit = dw.classes["thief"].kit
    items = next(s for s in kit.steps if s.step == "items")
    assert [g.item_id for g in items.items] == ["thieves_tools"]
    assert table_ids(kit.tables["armour"]) == [(3, []), (3, ["leather_armour"])]
    daggers = kit.tables["weapons"].rows[1].grants[0]
    assert (daggers.item_id, daggers.n) == ("dagger", 3)


def test_every_kindred_kit_has_a_trinket_note(dw):
    assert set(dw.races) == {"breggle", "elf", "grimalkin", "human", "mossling", "woodgrue"}
    pages = {}
    for race_id, race in dw.races.items():
        [note] = [s for s in race.kit.steps if s.step == "note"]
        assert note.die == "1d100" and note.table is None     # entries not imported (spec §9)
        pages[race_id] = note.page
    assert pages == {"breggle": "DPB p34", "elf": "DPB p38", "grimalkin": "DPB p42",
                     "human": "DPB p46", "mossling": "DPB p50", "woodgrue": "DPB p54"}


def test_woodgrue_starts_with_a_wind_instrument_and_mossling_swaps_armour(dw):
    items = next(s for s in dw.races["woodgrue"].kit.steps if s.step == "items")
    assert [g.item_id for g in items.items] == ["musical_instrument_wind"]
    assert dw.races["mossling"].kit_swaps == {"chainmail": ["bark_armour", "pinecone_armour"],
                                              "plate_mail": ["pinecone_armour"]}
    assert all(not r.kit_swaps for rid, r in dw.races.items() if rid != "mossling")


def test_a_kit_into_must_name_a_container_it_grants(dw):
    bad = KitData.model_validate({"steps": [
        {"step": "items", "id": "a", "items": [{"id": "rope"}], "into": "backpack"},
        {"step": "gold", "id": "g", "dice": "3d6", "into": "sack"},
        {"step": "items", "id": "b", "items": [{"id": "rope"}], "into": "rope"}]})
    with pytest.raises(ValueError) as err:
        _validate_kits(bad, dw.items, {}, {})
    text = str(err.value)
    assert "step 'a': into 'backpack' is not a container this step grants" in text
    assert "step 'g': into 'sack' is not a container the kit grants" in text
    assert "step 'b': into 'rope' is not a container" in text


# ── The preset leaves buying off ───────────────────────────────────────────

def test_dw_standard_leaves_buying_off_and_pins_the_kit(dw, games):
    (preset,) = builtin_presets(dw)
    assert (preset.ruleset.buy_equipment, preset.ruleset.quick_equipment) == (False, True)
    assert "quick_equipment" in dw.game.pinned_rules
    assert "buy_equipment" not in dw.game.pinned_rules
    # OSE pins buying on, so every OSE preset keeps it.
    assert all(p.ruleset.buy_equipment for p in builtin_presets(games.get("ose")))
    # The pinned kit isn't an optional rule in Dolmenwood: no "more rules", and
    # no CC2 "Quick equipment" on the sheet.
    assert preset_summary(preset.ruleset, dw) == "All core content · Weight Encumbrance"
    spec = CharacterSpec(name="K", abilities=dict(ABILITIES), race_id="human",
                         classes=[{"class_id": "fighter"}], alignment="neutral",
                         ruleset=preset.ruleset, race_method="race_and_class")
    assert build_sheet(spec, dw).enabled_optional_rules == []


# ── Through the wizard ─────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    client = TestClient(app, follow_redirects=False)
    client.tmp = tmp_path
    return client


def roll_feature_choices(client, draft_id) -> None:
    """Roll every Class Setup choice group still open: the elf's and
    grimalkin's glamour, the mossling's knack and Symbiotic Flesh (3b Task 8)."""
    draft = load_draft(draft_id, client.tmp / "drafts")
    for gid in draft.get("_feature_choice_group_ids", []):
        if gid not in draft.get("feature_choices", {}):
            r = client.post(f"/wizard/{draft_id}/feature-choices/roll", data={"group_id": gid})
            assert r.status_code == 303, r.text


def new_dw_draft(client, race_id: str, class_id: str, *, buy_equipment=None) -> str:
    """A new Dolmenwood character (the dw_standard preset) at the equipment step."""
    r = client.get("/wizard/new?game=dolmenwood")
    assert r.status_code == 303, r.text
    draft_id = r.headers["location"].strip("/").split("/")[1]
    drafts = client.tmp / "drafts"
    draft = load_draft(draft_id, drafts)
    draft["abilities"] = dict(ABILITIES)
    if buy_equipment is not None:
        draft["ruleset"]["buy_equipment"] = buy_equipment
    save_draft(draft_id, draft, drafts)
    for step, form in (("abilities", {}), ("method", {"race_method": "race_and_class"}),
                       ("race", {"race_id": race_id}),
                       ("class", {"class_id": class_id}), ("adjust", {}), ("hp/roll", None),
                       ("hp", None), ("identity/age-roll", None)):
        assert client.post(f"/wizard/{draft_id}/{step}", data=form).status_code == 303, step
    roll_feature_choices(client, draft_id)
    client.post(f"/wizard/{draft_id}/identity/lifespan-roll")   # 400 for immortal kindreds
    r = client.post(f"/wizard/{draft_id}/identity", data={"name": "Wren", "alignment": "neutral"})
    assert r.status_code == 303 and r.headers["location"].endswith("/equipment"), r.text
    return draft_id


def equipment_view(client, draft_id) -> dict:
    return client.get(f"/wizard/{draft_id}/equipment", headers=SPA).json()["data"]


def draft_of(client, draft_id) -> dict:
    return load_draft(draft_id, client.tmp / "drafts")


def roll(client, draft_id, part: str) -> None:
    assert client.post(f"/wizard/{draft_id}/kit/roll", data={"part": part}).status_code == 303


def roll_until(client, draft_id, part: str, rows) -> None:
    """Roll a one-pick part (rerolls are free outside Strict) until it lands on ``rows``."""
    for _ in range(200):
        roll(client, draft_id, part)
        if draft_of(client, draft_id)["kit"]["parts"][part]["picks"][0]["row"] in rows:
            return
    pytest.fail(f"{part} never rolled a row in {rows}")


def apply_and_finalize(client, draft_id, *keys) -> CharacterSpec:
    for key in keys:
        roll(client, draft_id, key)
    r = client.post(f"/wizard/{draft_id}/kit/apply")
    assert r.status_code == 303, r.text
    assert client.post(f"/wizard/{draft_id}/equipment").status_code == 303
    r = client.post(f"/wizard/{draft_id}/finalize")
    assert r.status_code == 303, r.text
    return load_character(r.headers["location"].rsplit("/", 1)[1], client.tmp / "characters")


@pytest.mark.parametrize("class_id", ["fighter", "hunter", "knight", "thief"])
def test_dolmenwood_starts_with_the_kit(client, class_id):
    draft_id = new_dw_draft(client, "human", class_id)
    assert draft_of(client, draft_id)["ruleset"]["buy_equipment"] is False
    view = equipment_view(client, draft_id)
    gear = view["gear"]
    assert [o["id"] for o in gear["options"]] == ["kit"] and gear["method"] == "kit"
    keys = [p["key"] for p in view["kit"]["parts"]]
    assert keys[:3] == ["pack.general", "pack.backpack", "pack.gold"]
    assert f"class.{class_id}.armour" in keys and f"class.{class_id}.weapons" in keys
    assert keys[-2:] == ["pack.adventuring", "race.human.trinket"]
    r = client.post(f"/wizard/{draft_id}/gear-method", data={"method": "buy"})
    assert r.status_code == 400 and "Buying equipment isn't used" in r.text


def test_buying_is_offered_once_the_rule_is_on(client):
    draft_id = new_dw_draft(client, "human", "fighter", buy_equipment=True)
    gear = equipment_view(client, draft_id)["gear"]
    assert [o["id"] for o in gear["options"]] == ["buy", "kit"]
    assert (gear["method"], gear["chosen"]) == ("kit", False)       # the kit is preselected
    assert client.post(f"/wizard/{draft_id}/gear-method", data={"method": "buy"}).status_code == 303
    assert client.post(f"/wizard/{draft_id}/equipment/roll-gold").status_code == 303
    assert 30 <= draft_of(client, draft_id)["gold"] <= 180         # 3d6 x 10 gp (p19)


def test_small_hunter_gets_a_shortbow(client):
    draft_id = new_dw_draft(client, "grimalkin", "hunter")
    roll_until(client, draft_id, "class.hunter.weapons", rows={3})     # the longbow row (3-4)
    parts = {p["key"]: p for p in equipment_view(client, draft_id)["kit"]["parts"]}
    lines = parts["class.hunter.weapons"]["lines"]
    assert "Shortbow" in lines and "Longbow" not in lines
    spec = apply_and_finalize(client, draft_id, "class.hunter.armour", "pack.gold",
                              "race.grimalkin.trinket")
    ids = {i.catalog_id for i in spec.items}
    assert {"shortbow", "arrows"} <= ids and "longbow" not in ids


@pytest.mark.parametrize("rows", [(1, 2), (3, 4)])
def test_mossling_knight_gets_pinecone_armour(client, rows):
    """DPB p49 swaps a mossling's chainmail for bark armour, but a knight wears
    only Medium and Heavy (p70): Ruling A65 gives it pinecone armour for either
    roll (rows 1-2 chainmail, 3-4 plate), worn."""
    draft_id = new_dw_draft(client, "mossling", "knight")
    roll_until(client, draft_id, "class.knight.armour", rows=set(rows))
    parts = {p["key"]: p for p in equipment_view(client, draft_id)["kit"]["parts"]}
    assert "Pinecone Armour" in parts["class.knight.armour"]["lines"]
    spec = apply_and_finalize(client, draft_id, "class.knight.weapons", "pack.gold",
                              "race.mossling.trinket")
    ids = {i.catalog_id for i in spec.items}
    assert "pinecone_armour" in ids
    assert not {"chainmail", "plate_mail", "bark_armour", "lance"} & ids
    assert {i.catalog_id: i.equip for i in spec.items if i.equip}["pinecone_armour"] == "armor"


def test_mossling_fighter_still_gets_bark_armour_for_chainmail(dw):
    """The book's swap stands for a class that can wear Light armour (DPB p49)."""
    from aose.models.kit import KitGrant
    fighter = qe.race_for_class(dw.races["mossling"], "fighter", dw)
    knight = qe.race_for_class(dw.races["mossling"], "knight", dw)
    assert qe.resolve_grant(KitGrant(armor="chainmail"), fighter).item_id == "bark_armour"
    assert qe.resolve_grant(KitGrant(armor="chainmail"), knight).item_id == "pinecone_armour"
    assert qe.resolve_grant(KitGrant(armor="plate_mail"), knight).item_id == "pinecone_armour"


def test_kit_gear_lands_in_the_backpack_and_gold_in_the_pouch(client):
    draft_id = new_dw_draft(client, "breggle", "thief")
    roll(client, draft_id, "pack.gold")
    gold = draft_of(client, draft_id)["kit"]["parts"]["pack.gold"]["gold"]
    assert 3 <= gold <= 18
    assert client.post(f"/wizard/{draft_id}/kit/note",
                       data={"part": "race.breggle.trinket", "text": ""}).status_code == 400
    roll(client, draft_id, "race.breggle.trinket")
    assert client.post(f"/wizard/{draft_id}/kit/note", data={
        "part": "race.breggle.trinket", "text": "A jester's hat"}).status_code == 303
    spec = apply_and_finalize(client, draft_id, "class.thief.armour", "class.thief.weapons")
    assert spec.ruleset.encumbrance == "detailed"                     # weight (Decision D1)
    by_id = {c.catalog_id: c for c in spec.containers}
    assert set(by_id) == {"backpack", "belt_pouch"}                  # the waterskin is gear (I4)
    assert all(c.location == CARRIED for c in spec.containers)
    pack = StorageLocation(kind="container", id=by_id["backpack"].instance_id)
    pouch = StorageLocation(kind="container", id=by_id["belt_pouch"].instance_id)
    where = {i.catalog_id: (i.location, i.count) for i in spec.items}
    assert where["rations_preserved"] == (pack, 2) and where["tinder_box"] == (pack, 1)
    assert where["waterskin"] == (pack, 1)                           # DPB p19
    assert where["clothes_common"][0] == CARRIED and where["thieves_tools"][0] == CARRIED
    assert [(c.denom, c.count, c.location) for c in spec.coins] == [("gp", gold, pouch)]
    [trinket] = spec.other_possessions
    assert trinket.startswith("Breggle trinket ") and trinket.endswith("(DPB p34): A jester's hat")


def test_a_dolmenwood_retainer_carries_its_pouch_gold(dw):
    spec = CharacterSpec(name="R", abilities={a: 10 for a in ABILITIES}, race_id="human",
                         classes=[{"class_id": "fighter"}], alignment="neutral",
                         ruleset=RuleSet(game="dolmenwood"))
    kit = qe.roll_kit("fighter", dw, rng=random.Random(3))
    assert kit.gold == 0 and 3 <= kit.stowed_gold["belt_pouch"] <= 18
    qe.apply_kit(spec, kit, dw)
    assert [(c.denom, c.count, c.location) for c in spec.coins] == [
        ("gp", kit.stowed_gold["belt_pouch"], CARRIED)]


# ── Fix wave (Phase 2b review I1, I2) ──────────────────────────────────────

def apply_kit_only(client, draft_id, class_id: str, race_id: str) -> None:
    for key in (f"class.{class_id}.armour", f"class.{class_id}.weapons", "pack.gold",
                f"race.{race_id}.trinket"):
        roll(client, draft_id, key)
    r = client.post(f"/wizard/{draft_id}/kit/apply")
    assert r.status_code == 303, r.text


def buy(client, draft_id, catalog_id: str, count: int = 1):
    line = json.dumps({"kind": "catalog", "catalog_id": catalog_id, "count": count})
    return client.post(f"/wizard/{draft_id}/acquire", data={"line": line, "mode": "buy"})


def pouch_gp(client, draft_id) -> int:
    return sum(c["count"] for c in draft_of(client, draft_id).get("stowed_coins", [])
               if c["denom"] == "gp")


def test_with_buying_off_the_kit_gold_buys_nothing(client):
    """I1: DPB p19 makes buying the optional rule. Off, there is no shop after
    the kit: buying and selling answer 400, and the payload says where the
    gold is."""
    draft_id = new_dw_draft(client, "human", "fighter")
    apply_kit_only(client, draft_id, "fighter", "human")
    gold = pouch_gp(client, draft_id)
    assert 3 <= gold <= 18
    view = equipment_view(client, draft_id)
    assert view["gear"]["buying"] is False
    assert view["purse_note"] == f"Your {gold} gp is in your belt pouch."
    for item_id, n in (("chalk", 10), ("raft_makeshift", 1)):
        r = buy(client, draft_id, item_id, n)
        assert r.status_code == 400 and "Buying equipment isn't used" in r.text, item_id
    tinder = next(i for i in draft_of(client, draft_id)["items"] if i["catalog_id"] == "tinder_box")
    r = client.post(f"/wizard/{draft_id}/inventory/sell", data={
        "category": "item", "instance_id": tinder["instance_id"], "mode": "sell"})
    assert r.status_code == 400 and "Buying equipment isn't used" in r.text
    assert pouch_gp(client, draft_id) == gold and draft_of(client, draft_id)["gold"] == 0


def test_with_buying_on_the_shop_spends_the_pouch_gold(client):
    """I1 / D3: with the optional rule on, the kit's 3d6 gp in the belt pouch
    buys at creation: chalk (10 sticks for 1 gp, DPB p116) comes out of it."""
    draft_id = new_dw_draft(client, "human", "fighter", buy_equipment=True)
    apply_kit_only(client, draft_id, "fighter", "human")
    gold = pouch_gp(client, draft_id)
    view = equipment_view(client, draft_id)
    assert view["gear"]["buying"] is True and view["gold"] == gold
    r = buy(client, draft_id, "chalk", 10)
    assert r.status_code == 303, r.text
    assert pouch_gp(client, draft_id) == gold - 1
    assert equipment_view(client, draft_id)["gold"] == gold - 1
    chalk = [i for i in draft_of(client, draft_id)["items"] if i["catalog_id"] == "chalk"]
    assert sum(i["count"] for i in chalk) >= 10


def redo_race(client, draft_id, race_id: str, class_id: str) -> str:
    """Pick another race and run back to the next step; the redirect after identity."""
    assert client.post(f"/wizard/{draft_id}/race", data={"race_id": race_id}).status_code == 303
    for step, form in (("class", {"class_id": class_id}), ("adjust", {}), ("hp/roll", None),
                       ("hp", None), ("identity/age-roll", None)):
        assert client.post(f"/wizard/{draft_id}/{step}", data=form).status_code == 303, step
    roll_feature_choices(client, draft_id)
    client.post(f"/wizard/{draft_id}/identity/lifespan-roll")   # 400 for immortal kindreds
    r = client.post(f"/wizard/{draft_id}/identity", data={"name": "Wren", "alignment": "neutral"})
    assert r.status_code == 303, r.text
    return r.headers["location"]


def test_a_race_change_rerolls_kit_parts_for_the_new_race(client):
    """I2 Repro A: a human hunter's longbow roll doesn't survive a change to a
    Small grimalkin, who gets a shortbow for that row (DPB p68)."""
    draft_id = new_dw_draft(client, "human", "hunter")
    roll_until(client, draft_id, "class.hunter.weapons", rows={3})
    assert redo_race(client, draft_id, "grimalkin", "hunter").endswith("/equipment")
    assert not (draft_of(client, draft_id).get("kit") or {}).get("parts")
    roll_until(client, draft_id, "class.hunter.weapons", rows={3})
    spec = apply_and_finalize(client, draft_id, "class.hunter.armour", "pack.gold",
                              "race.grimalkin.trinket")
    ids = {i.catalog_id for i in spec.items}
    assert "shortbow" in ids and "longbow" not in ids


def test_a_race_change_drops_an_applied_kit(client):
    """I2 Repro B: a human knight's applied kit goes with the race; the mossling
    knight rolls again and wears pinecone armour, never chainmail (DPB p49, p70)."""
    draft_id = new_dw_draft(client, "human", "knight")
    roll_until(client, draft_id, "class.knight.armour", rows={1, 2})      # chainmail
    apply_kit_only(client, draft_id, "knight", "human")
    assert redo_race(client, draft_id, "mossling", "knight").endswith("/equipment")
    draft = draft_of(client, draft_id)
    assert not draft.get("items") and "kit" not in draft and "gold" not in draft
    roll_until(client, draft_id, "class.knight.armour", rows={1, 2})
    spec = apply_and_finalize(client, draft_id, "class.knight.weapons", "pack.gold",
                              "race.mossling.trinket")
    worn = {i.catalog_id for i in spec.items if i.equip == "armor"}
    assert worn == {"pinecone_armour"}


def test_kit_labels_count_bundles_not_pieces(dw, games):
    """Review M2: 12 iron spikes are one "Iron Spikes (12)", not "×12"; a name
    with no bundle (OSE's "Iron Spike") keeps the piece count."""
    from aose.models.kit import KitGrant
    from aose.web.wizard_kit import _grant_label
    label = lambda data, item_id, n: _grant_label(KitGrant(id=item_id, n=n), data)
    assert label(dw, "iron_spikes", 12) == "Iron Spikes (12)"
    assert label(dw, "marbles", 20) == "Marbles (bag of 20)"
    assert label(dw, "torches", 6) == "Torches (3) ×2"
    assert label(games.get("ose"), "iron_spike", 12) == "Iron Spike ×12"


def test_strict_mode_drives_the_dolmenwood_kit(client, strict):
    """Review D5: under Strict the preselected kit (DPB p19) asks no method
    first, each rolled part locks, Apply waits for every part, and after it
    nothing rerolls and (buying off) nothing is bought."""
    draft_id = new_dw_draft(client, "human", "fighter")
    view = equipment_view(client, draft_id)
    assert view["gear"]["must_choose"] is False and view["gear"]["method"] == "kit"
    roll(client, draft_id, "pack.gold")
    gold = draft_of(client, draft_id)["kit"]["parts"]["pack.gold"]["gold"]
    r = client.post(f"/wizard/{draft_id}/kit/roll", data={"part": "pack.gold"})
    assert r.status_code == 400 and "locked in Strict Mode" in r.text
    assert client.post(f"/wizard/{draft_id}/kit/apply").status_code == 400     # parts unrolled
    for key in ("class.fighter.armour", "class.fighter.weapons", "race.human.trinket"):
        roll(client, draft_id, key)
    assert client.post(f"/wizard/{draft_id}/kit/apply").status_code == 303
    assert pouch_gp(client, draft_id) == gold
    assert client.post(f"/wizard/{draft_id}/kit/roll",
                       data={"part": "class.fighter.armour"}).status_code == 400
    assert buy(client, draft_id, "chalk", 10).status_code == 400
    assert client.post(f"/wizard/{draft_id}/equipment").status_code == 303
