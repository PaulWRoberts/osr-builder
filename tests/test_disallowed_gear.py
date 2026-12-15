"""Using disallowed weapons and armour (DPB p119): under the rule the class and
kindred bars stop refusing; a disallowed weapon attacks at −4; disallowed
armour and a disallowed shield cost −2 AC each (A88); and while either is
worn, spell casting and magical capabilities are refused."""
import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.data.games import Games, pinned_spec
from aose.data.loader import GameData
from aose.engine.armor_class import armor_class, armor_class_detail
from aose.engine.attacks import attack_profiles
from aose.engine.proficiency import (DisallowedGear, disallowed_gear, equip_gates,
                                     gear_blocks_magic)
from aose.models import CharacterSpec, ClassEntry, ItemInstance, RuleSet, SpellSlot
from aose.models.optional_rules import RuleCatalogue  # noqa: F401
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR

GAMES = Games.load(DATA_ROOT)
ABILITIES = {"STR": 10, "INT": 13, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10}


@pytest.fixture(scope="module")
def dw():
    return GAMES.get("dolmenwood")


@pytest.fixture(scope="module")
def ose_games():
    return GAMES


@pytest.fixture
def client_dw(tmp_path):
    app = create_app(games=GAMES, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters_dir = tmp_path / "characters"
    return c


def magician(race="human", disallowed_gear=False, items=(), **extra):
    spec = CharacterSpec(
        name="Morwen", race_id=race, alignment="neutral", abilities=dict(ABILITIES),
        race_method="race_and_class",
        classes=[ClassEntry(class_id="magician", level=1, hp_rolls=[4],
                            spellbook=["ignite_extinguish"],
                            slots=[SpellSlot(level=1, spell_id="ignite_extinguish")])],
        items=[ItemInstance(instance_id=f"i_{cid}", catalog_id=cid, equip=slot)
               for cid, slot in items],
        ruleset=RuleSet(game="dolmenwood", disallowed_gear=disallowed_gear), **extra)
    return pinned_spec(spec, GAMES.get("dolmenwood"))


def grimalkin_magician(**kw):
    return magician(race="grimalkin", **kw)


def allows(allowance, weapon):
    return allowance.allows(weapon)


def test_profile_block_and_pins(dw):
    rules = dw.game.disallowed_gear
    assert (rules.page, rules.attack, rules.ac) == ("DPB p119", -4, -2)
    assert GAMES.get("ose").game.disallowed_gear is None
    assert "disallowed_gear" not in dw.game.pinned_rules
    row = next(r for g in dw.optional_rules.groups for r in g.rules
               if r.id == "dw_disallowed_weapons_armour")
    assert row.setting == "disallowed_gear"


def test_ruleset_omits_the_field_while_off():
    assert "disallowed_gear" not in RuleSet().model_dump()
    assert RuleSet(disallowed_gear=True).model_dump()["disallowed_gear"] is True


def test_rule_lifts_class_and_kindred_bars(dw):           # grimalkin magician
    spec = grimalkin_magician(disallowed_gear=True)
    assert allows(equip_gates(spec, dw)["allowed_weapons"], dw.items["longbow"])      # Large + class-barred
    assert equip_gates(spec, dw)["allowed_armor"] == "all"
    assert equip_gates(spec, dw)["allow_shields"] is True
    assert not allows(equip_gates(grimalkin_magician(), dw)["allowed_weapons"], dw.items["longbow"])


def test_sheet_offers_equip_for_barred_gear_under_the_rule(dw):
    on = build_sheet(magician(disallowed_gear=True, items=[("longsword", None)]), dw)
    off = build_sheet(magician(items=[("longsword", None)]), dw)

    def allowed(sheet):
        rows = [r for g in sheet.inventory_groups for r in g.loose if r.id == "longsword"]
        return rows[0].class_allowed
    assert allowed(on) is True and allowed(off) is False


def test_disallowed_weapon_attacks_at_minus_4(dw):
    on = magician(disallowed_gear=True, items=[("longsword", "main_hand")])
    assert disallowed_gear(on, dw) == DisallowedGear(weapons=frozenset({"longsword"}),
                                                     armour=False, shield=False)
    row = next(p for p in attack_profiles(on, dw) if p.weapon_id == "longsword")
    staff = magician(disallowed_gear=True, items=[("staff", "main_hand")])
    staff_row = next(p for p in attack_profiles(staff, dw) if p.weapon_id == "staff")
    assert row.to_hit_ascending == staff_row.to_hit_ascending - 4
    assert "Disallowed weapon −4" in row.notes
    assert "Disallowed weapon −4" not in staff_row.notes


def test_disallowed_armour_and_shield_cost_2_ac_each(dw):
    worn = [("leather_armour", "armor"), ("shield", "off_hand")]
    on = magician(disallowed_gear=True, items=worn)
    plain = magician(disallowed_gear=False, items=worn)       # rule off: as the data says
    gear = disallowed_gear(on, dw)
    assert gear.armour and gear.shield and gear_blocks_magic(on, dw)
    assert armor_class(on, dw)[1] == armor_class(plain, dw)[1] - 4
    assert armor_class(on, dw)[0] == armor_class(plain, dw)[0] + 4
    lines = {(ln.source, ln.effect) for ln in armor_class_detail(on, dw).lines}
    assert {("Disallowed armour", "−2"), ("Disallowed shield", "−2")} <= lines
    assert disallowed_gear(plain, dw) == DisallowedGear()
    sheet = build_sheet(on, dw)
    assert sheet.gear_warning.startswith("Disallowed armour or shield")
    assert "DPB p119" in sheet.gear_warning
    assert "gear_warning" not in build_sheet(plain, dw).model_dump()


def test_disallowed_armour_blocks_magic_until_removed(client_dw):   # Review Focus 4
    spec = magician(race="elf", disallowed_gear=True, items=[("leather_armour", "armor")],
                    feature_choices={"kindred_glamour": ["fairy_dust"]})
    save_character("morwen", spec, client_dw.characters_dir)
    cast = {"class_id": "magician", "slot_index": "0"}
    r = client_dw.post("/character/morwen/spells/cast", data=cast)
    assert r.status_code == 400
    assert r.json()["detail"] == ("Disallowed armour or shield: no spell casting or "
                                  "glamours (DPB p119).")
    r = client_dw.post("/character/morwen/innate/spend", data={"ability_id": "fairy_dust"})
    assert r.status_code == 400
    r = client_dw.post("/character/morwen/inventory/unequip",
                       data={"category": "item", "instance_id": "i_leather_armour"})
    assert r.status_code == 303
    assert client_dw.post("/character/morwen/spells/cast", data=cast).status_code == 303
    assert client_dw.post("/character/morwen/innate/spend",
                          data={"ability_id": "fairy_dust"}).status_code == 303
    saved = load_character("morwen", client_dw.characters_dir)
    assert saved.classes[0].slots[0].spent and saved.innate_uses == {"fairy_dust": 1}


def test_magical_features_and_tables_are_marked(dw):
    assert all(GAMES.get("dolmenwood").choice_tables[t].magical
               for t in ("glamours", "lesser_runes", "greater_runes", "mighty_runes"))
    # Knacks are "a special magical talent" (DPB p112): magical, tiers too.
    assert dw.choice_tables["knacks"].magical
    knack = next(g for g in dw.races["mossling"].feature_choices if g.id == "knack")
    assert all(o.magical and all(t.magical for t in o.tiers) for o in knack.options)
    # A94: the grimalkin's Wilder form is a fey shape-change (DPB p41).
    assert {f.id: f for f in dw.races["grimalkin"].features}["wilder"].magical
    assert {f.id: f for f in dw.classes["grimalkin"].features}["wilder"].magical
    feats = {f.id: f for f in dw.races["woodgrue"].features}
    assert feats["mad_revelry"].magical
    assert {f.id: f for f in dw.classes["bard"].features}["enchantment"].magical
    assert {f.id: f for f in dw.races["breggle"].features}["gaze"].magical
    elf_group = next(g for g in dw.races["elf"].feature_choices if g.id == "kindred_glamour")
    assert all(o.magical for o in elf_group.options)


@pytest.mark.parametrize("race, ability_id, choices", [
    ("woodgrue", "mad_revelry", {}),                         # D-4b-2
    ("grimalkin", "wilder", {}),                             # A94 (DPB p41)
    ("mossling", "root_friend_root_question", {"knack": ["root_friend"]}),   # DPB p112
])
def test_magical_kindred_power_refused_in_barred_armour(client_dw, dw, race, ability_id, choices):
    refusal = "Disallowed armour or shield: no spell casting or glamours (DPB p119)."
    bare = magician(race=race, disallowed_gear=True, feature_choices=choices)
    save_character("bare", bare, client_dw.characters_dir)
    r = client_dw.post("/character/bare/innate/spend", data={"ability_id": ability_id})
    assert r.status_code == 303, r.text                      # the control: unarmoured
    assert load_character("bare", client_dw.characters_dir).innate_uses == {ability_id: 1}
    spec = magician(race=race, disallowed_gear=True, items=[("leather_armour", "armor")],
                    feature_choices=choices)
    save_character("pip", spec, client_dw.characters_dir)
    r = client_dw.post("/character/pip/innate/spend", data={"ability_id": ability_id})
    assert r.status_code == 400 and refusal in r.text
    assert load_character("pip", client_dw.characters_dir).innate_uses == {}


def test_ose_pins_disallowed_gear_off(ose_games):
    ose = ose_games.get("ose")
    assert ose.game.pinned_rules["disallowed_gear"] is False


def test_loader_requires_the_block_when_bound(tmp_path):
    import shutil

    import yaml
    from tests.twin import FIXTURE_PACK
    pack = tmp_path / "pack"
    shutil.copytree(FIXTURE_PACK, pack)
    game = yaml.safe_load((pack / "game.yaml").read_text(encoding="utf-8"))
    del game["pinned_rules"]["disallowed_gear"]
    (pack / "game.yaml").write_text(yaml.safe_dump(game), encoding="utf-8")
    rules = yaml.safe_load((pack / "optional_rules.yaml").read_text(encoding="utf-8"))
    rules["groups"].append({"id": "gear", "name": "Gear", "kind": "pick_any", "rules": [
        {"id": "gear_rule", "name": "Disallowed gear", "page": "DPB p119",
         "setting": "disallowed_gear"}]})
    (pack / "optional_rules.yaml").write_text(yaml.safe_dump(rules), encoding="utf-8")
    with pytest.raises(ValueError, match="disallowed_gear"):
        GameData.load(pack)


def test_gear_warning_names_a_standing_magical_capability(dw):
    """A95: the bard's Counter Charm (DPB p58, magical music) has no use to
    refuse, so the barred-armour warning names it."""
    bard = pinned_spec(CharacterSpec(
        name="Lark", race_id="human", alignment="neutral", abilities=dict(ABILITIES),
        race_method="race_and_class",
        classes=[ClassEntry(class_id="bard", level=1, hp_rolls=[4])],
        items=[ItemInstance(instance_id="i_plate", catalog_id="plate_mail", equip="armor")],
        ruleset=RuleSet(game="dolmenwood", disallowed_gear=True)), dw)
    warning = build_sheet(bard, dw).gear_warning
    assert "Counter Charm" in warning and "DPB p119" in warning
    assert "Enchantment" not in warning                  # refused at its use instead
    bard.items[0].equip = None
    assert build_sheet(bard, dw).gear_warning == ""
    other = magician(disallowed_gear=True, items=[("leather_armour", "armor")])
    assert "Counter Charm" not in build_sheet(other, dw).gear_warning


def test_the_golden_loadout_is_reachable_through_the_equip_route(client_dw, dw):
    """Review M5: the golden spec holds only gear the equip route lets on."""
    from tests.golden_specs import _dw_optional_rule_specs
    spec = _dw_optional_rule_specs(dw)["grimalkin-thief-L3-disallowed"]
    wanted = {i.instance_id: i.equip for i in spec.items if i.equip}
    gear = disallowed_gear(spec, dw)
    assert gear.weapons and gear.armour and gear.shield       # all three penalties
    for item in spec.items:
        item.equip = None
    save_character("tib", spec, client_dw.characters_dir)
    for instance_id, slot in wanted.items():
        r = client_dw.post("/character/tib/inventory/equip",
                           data={"category": "item", "instance_id": instance_id, "slot": slot})
        assert r.status_code == 303, r.text
    saved = load_character("tib", client_dw.characters_dir)
    assert {i.instance_id: i.equip for i in saved.items if i.equip} == wanted
