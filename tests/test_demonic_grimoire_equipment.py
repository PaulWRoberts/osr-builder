"""Equipment and class dependencies from the supplied Demonic Grimoire excerpt."""

import pytest

from aose.data.loader import GameData
from aose.engine.attacks import attack_profiles
from aose.engine.equip import equip, WieldError
from aose.engine.proficiency import allowed_weapon_ids
from aose.engine.shop import shop_categories
from tests.acquire_helpers import buy_item
from aose.engine.sources import source_content_categories
from aose.models import Ability, CharacterSpec, ClassEntry, CoinStack, RuleSet
from tests.acquire_helpers import acquire_item
from aose.paths import game_dir


DG = "ose_demonic_grimoire"
CC3 = "carcass_crawler_3"
SHARED = {"candles", "chalk", "paper", "garotte", "whip"}
NEW = {"brazier_brass", "candle_ritual", "chain"}


@pytest.fixture(scope="module")
def data():
    return GameData.load(game_dir("ose"))


def pc(class_id="cultist", **kwargs):
    return CharacterSpec(name="Equipment test", alignment="chaos", race_id="human",
                         abilities={a: 10 for a in Ability},
                         classes=[ClassEntry(class_id=class_id, level=1, hp_rolls=[4])],
                         coins=[CoinStack(denom="gp", count=100)], **kwargs)


@pytest.mark.parametrize("disabled,expected", [
    ([], SHARED | NEW),
    ([CC3], SHARED | NEW),
    ([DG], SHARED),
    ([DG, CC3], set()),
])
def test_independent_equipment_sources(data, disabled, expected):
    # Reprinted gear (SHARED) stays while either book is on.
    rules = RuleSet(content_sources=[s for s in (DG, CC3) if s not in disabled])
    ids = [i.id for c in shop_categories(data, rules) for i in c.items]
    assert set(ids) & (SHARED | NEW) == expected
    assert len(ids) == len(set(ids))


def test_equipment_source_registration(data):
    assert "equipment" in source_content_categories(data)[DG]
    assert {i.id for i in data.items.values()
            if not i.magic and DG in [i.source, *getattr(i, "additional_sources", [])]} == SHARED | NEW


@pytest.mark.parametrize("item_id,cost,count", [
    ("brazier_brass", 25, 1), ("candles", 1, 10), ("candle_ritual", 10, 1),
    ("chalk", 1, 10), ("paper", 1, 2),
])
def test_ritual_gear_purchase_bundles(data, item_id, cost, count):
    character = pc()
    buy_item(character, item_id, data)
    assert [(i.catalog_id, i.count) for i in character.items] == [(item_id, count)]
    assert sum(c.count for c in character.coins if c.denom == "gp") == 100 - cost
    assert data.items[item_id].weight_cn == 0


@pytest.mark.parametrize("item_id,cost,weight,damage,hands,qualities", [
    ("chain", 2, 100, "1d4+1", 2, {"blunt", "entangle", "two_handed"}),
    ("garotte", 1, 5, "1d4", 2, {"melee", "stealth", "strangle", "two_handed"}),
    ("whip", 10, 50, "1d2", 1, {"melee", "entangle"}),
])
def test_weapon_statistics(data, item_id, cost, weight, damage, hands, qualities):
    weapon = data.items[item_id]
    assert (weapon.cost_gp, weapon.weight_cn, weapon.damage.variable, weapon.hands) == (
        cost, weight, damage, hands)
    assert weapon.damage.default == "1d6"
    assert qualities <= weapon.quality_ids
    assert weapon.melee
    assert weapon.description


def test_cultist_garotte_equip_and_attack(data):
    character = pc(ruleset=RuleSet(variable_weapon_damage=True))
    allowed = allowed_weapon_ids([data.classes["cultist"]], data, character.ruleset)
    assert allowed.listed == {"dagger", "garotte", "staff"}
    buy_item(character, "garotte", data)
    equip(character, character.items[0].instance_id, data=data, allowed_weapons=allowed)
    profile = next(p for p in attack_profiles(character, data) if p.weapon_id == "garotte")
    assert profile.damage == "1d4"
    for item_id in ("chain", "whip", "sword"):
        buy_item(character, item_id, data)
        with pytest.raises(ValueError, match="cannot use"):
            equip(character, character.items[-1].instance_id, data=data, allowed_weapons=allowed)


@pytest.mark.parametrize("class_id", ["chaos_knight", "demon_hunter", "tiefling_demonic_grimoire"])
@pytest.mark.parametrize("item_id", ["chain", "garotte", "whip"])
def test_other_demonic_classes_can_equip_weapons(data, class_id, item_id):
    character = pc(class_id)
    buy_item(character, item_id, data)
    equip(character, character.items[0].instance_id, data=data,
          allowed_weapons=allowed_weapon_ids([data.classes[class_id]], data, character.ruleset))
    assert character.items[0].equip == "main_hand"


@pytest.mark.parametrize("item_id", ["chain", "garotte"])
def test_two_handed_weapons_reject_shield(data, item_id):
    character = pc("chaos_knight")
    buy_item(character, "shield", data)
    equip(character, character.items[0].instance_id, data=data)
    buy_item(character, item_id, data)
    with pytest.raises(WieldError):
        equip(character, character.items[-1].instance_id, data=data)


def test_chain_is_not_utility_chain_and_is_cleric_usable(data):
    assert data.items["chain_10ft"].item_type == "gear"
    assert "chain" in allowed_weapon_ids([data.classes["cleric"]], data, RuleSet()).listed


def test_entangle_quality_includes_complete_rules(data):
    note = data.qualities["entangle"].description.lower()
    assert "paralysis" in note
    assert "-2 ac" in note
    assert "cannot attack" in note


def test_wizard_and_live_equipment_with_cc3_disabled(data, tmp_path):
    from fastapi.testclient import TestClient
    from aose.characters import load_character, load_draft, save_character, save_draft
    from aose.web.app import create_app

    app = create_app(data_dir=game_dir("ose"),
                     characters_dir=tmp_path / "characters", drafts_dir=tmp_path / "drafts",
                     settings_path=tmp_path / "settings.json", examples_dir=tmp_path / "examples",
                     seed_from_examples=False)
    rules = RuleSet(weapon_proficiency=True, variable_weapon_damage=True,
                    content_sources=[DG])
    with TestClient(app, follow_redirects=False) as client:
        save_draft("cultist", dict(name="Equipment test", ruleset=rules.model_dump(), class_id="cultist",
                                  race_id="human", abilities={a.value: 10 for a in Ability},
                                  abilities_confirmed=True, ability_adjustments={},
                                  alignment="chaos", hp_roll=4, gold=100), tmp_path / "drafts")
        response = client.get("/wizard/cultist/class_setup")
        assert response.status_code == 200
        assert 'value="garotte"' in response.text
        response = client.post("/wizard/cultist/proficiencies",
                               data={"weapon": ["dagger", "garotte", "staff"]})
        assert response.status_code == 303
        for item_id in sorted(SHARED | NEW):
            response = acquire_item(client, "/wizard/cultist", item_id, mode="buy")
            assert response.status_code == 303
        draft = load_draft("cultist", tmp_path / "drafts")
        assert {i["catalog_id"] for i in draft["items"]} == SHARED | NEW

        character = pc(ruleset=rules, weapon_proficiencies=["dagger", "garotte", "staff"])
        save_character("cultist", character, tmp_path / "characters")
        response = acquire_item(client, "/character/cultist", "garotte", mode="buy")
        assert response.status_code == 303
        saved = load_character("cultist", tmp_path / "characters")
        response = client.post("/character/cultist/inventory/equip",
                               data={"category": "item", "instance_id": saved.items[0].instance_id})
        assert response.status_code == 303
        assert load_character("cultist", tmp_path / "characters").items[0].equip == "main_hand"
        for suffix in ("", "/print"):
            response = client.get(f"/character/cultist{suffix}")
            assert response.status_code == 200
            assert "Garotte" in response.text
            if not suffix:  # the live sheet includes weapon-quality reference notes
                assert "Strangle" in response.text
        response = client.get("/settings?new=1")
        assert 'name="source_ose_demonic_grimoire"' in response.text
