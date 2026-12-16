"""The book-shaped optional-rules catalogue (data/optional_rules.yaml) and the
rule form it drives."""
import shutil
import typing

import pytest
import yaml
from fastapi.testclient import TestClient
from starlette.datastructures import FormData

from aose.data.loader import GameData
from aose.models import RuleSet
from aose.models.optional_rules import FILTER_FIELDS
from aose.web.app import create_app
from tests.settings_helpers import parse_form
from aose.paths import game_dir

DATA_DIR = game_dir("ose")


@pytest.fixture(scope="module")
def game_data():
    return GameData.load(DATA_DIR)


@pytest.fixture
def client(tmp_path):
    examples_dir = tmp_path / "examples"
    examples_dir.mkdir()
    app = create_app(
        data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
        drafts_dir=tmp_path / "drafts", examples_dir=examples_dir,
        settings_path=tmp_path / "settings.json",
    )
    return TestClient(app, follow_redirects=False)


def _bool_fields():
    return {name for name, f in RuleSet.model_fields.items() if f.annotation is bool}


def _supplement_fields():
    from aose.models.optional_rules import supplement_bool_nodes
    return {n["field"] for n in supplement_bool_nodes()}


# ── Catalogue shape ─────────────────────────────────────────────────────────

def test_catalogue_groups_in_book_order(game_data):
    assert [g.id for g in game_data.optional_rules.groups] == [
        "armour_class", "demihumans", "character_customisation", "class_capabilities",
        "survivability", "advancement", "adventuring", "combat_options", "magic_items"]


def test_built_groups_hide_unbuilt(game_data):
    built = game_data.optional_rules.built_groups()
    assert "magic_items" not in [g.id for g in built]
    names = [r.name for g in built for r in g.rules]
    assert "Training" in names and "High-level play" in names
    assert "Morale" not in names
    assert "Secondary skills" in names


def test_built_groups_prune_children_without_a_setting(game_data):
    built = {g.id: g for g in game_data.optional_rules.built_groups()}
    cc = {r.id: r for r in built["character_customisation"].rules}
    assert [c.setting for c in cc["weapon_proficiency"].children] == [
        "non_proficient_attacks", "weapon_specialisation"]
    assert [c.id for c in cc["weapon_proficiency"].children[0].children] == []
    assert [c.setting for c in cc["lift_demihuman_restrictions"].children] == [
        "human_racial_abilities"]
    # The full catalogue still lists the unbuilt children.
    full = {g.id: g for g in game_data.optional_rules.groups}
    wp = next(r for r in full["character_customisation"].rules if r.id == "weapon_proficiency")
    assert [c.name for c in wp.children] == ["Non-proficient attacks", "Weapon specialisation"]
    assert [c.name for c in wp.children[0].children] == ["Using restricted weapons"]


def test_every_rule_field_bound_once(game_data):
    catalogue = game_data.optional_rules.bound_settings()
    supplements = _supplement_fields()
    pinned = set(game_data.game.pinned_rules)   # rules OSE doesn't offer
    assert not catalogue & supplements and not pinned & (catalogue | supplements)
    assert _bool_fields() - pinned - FILTER_FIELDS == (
        (catalogue | supplements) - {"ac_system", "demihumans", "encumbrance"})
    assert {"ac_system", "demihumans", "encumbrance"} <= catalogue


def test_tags_are_the_enum(game_data):
    def rows(rules):
        for r in rules:
            yield r
            yield from rows(getattr(r, "children", []))
    tags = set()
    for g in game_data.optional_rules.groups:
        tags |= {o.tag for o in g.options}
        for r in rows(g.rules):
            tags.add(getattr(r, "tag", None))
            tags |= {o.tag for o in getattr(r, "options", [])}
    assert tags == {None, "bx", "adnd"}


def test_choice_options_match_the_ruleset_literals(game_data):
    groups = {g.id: g for g in game_data.optional_rules.groups}
    for gid, field in (("armour_class", "ac_system"), ("demihumans", "demihumans")):
        assert groups[gid].setting == field
        assert [o.id for o in groups[gid].options] == list(
            typing.get_args(RuleSet.model_fields[field].annotation))
    enc = next(r for r in groups["adventuring"].rules if r.id == "encumbrance")
    assert [o.id for o in enc.options] == ["none", "basic", "detailed", "slots"]
    assert [o.tag for o in enc.options] == [None, "bx", "bx", None]


def test_weapon_proficiency_rules_are_split_and_adnd(game_data):
    """PB p25: the penalty and specialisation are their own rules, nested under
    Weapon proficiency, and all three are AD&D-inspired."""
    groups = {g.id: g for g in game_data.optional_rules.groups}
    wp = next(r for r in groups["character_customisation"].rules if r.id == "weapon_proficiency")
    kids = {c.id: c for c in wp.children}
    assert {"non_proficient_attacks", "weapon_specialisation"} <= kids.keys()
    for rule in (wp, kids["non_proficient_attacks"], kids["weapon_specialisation"]):
        assert rule.tag == "adnd" and rule.setting == rule.id and rule.covered_by is None


def test_builtin_presets_declared(game_data):
    assert [p.id for p in game_data.optional_rules.presets] == [
        "beginner", "pure_bx", "adnd_hybrid"]


# ── Load-time validation ────────────────────────────────────────────────────

def _copy_data(tmp_path):
    target = tmp_path / "data"
    shutil.copytree(DATA_DIR, target)
    return target


def _edit_catalogue(data_dir, edit):
    path = data_dir / "optional_rules.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    edit(raw)
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")


def _rule(raw, group_id, rule_id):
    group = next(g for g in raw["groups"] if g["id"] == group_id)
    return next(r for r in group["rules"] if r["id"] == rule_id)


def test_validator_rejects_unknown_setting(tmp_path):
    data_dir = _copy_data(tmp_path)
    _edit_catalogue(data_dir, lambda raw: _rule(raw, "advancement",
                                                "training").update(setting="nope"))
    with pytest.raises(ValueError, match="nope"):
        GameData.load(data_dir)


def test_validator_rejects_unknown_choice_option(tmp_path):
    data_dir = _copy_data(tmp_path)
    _edit_catalogue(data_dir, lambda raw: raw["groups"][0]["options"].append(
        {"id": "sideways", "name": "Sideways AC", "page": "PB p1"}))
    with pytest.raises(ValueError, match="sideways"):
        GameData.load(data_dir)


def test_validator_rejects_a_setting_bound_twice(tmp_path):
    data_dir = _copy_data(tmp_path)
    _edit_catalogue(data_dir, lambda raw: _rule(raw, "advancement",
                                                "training").update(setting="secondary_skills"))
    with pytest.raises(ValueError, match="secondary_skills"):
        GameData.load(data_dir)


def test_validator_rejects_an_unbound_rule_field(tmp_path):
    data_dir = _copy_data(tmp_path)
    _edit_catalogue(data_dir, lambda raw: _rule(raw, "character_customisation",
                                                "secondary_skills").pop("setting"))
    with pytest.raises(ValueError, match="secondary_skills"):
        GameData.load(data_dir)


def test_validator_rejects_covered_by_an_unbuilt_rule(tmp_path):
    data_dir = _copy_data(tmp_path)
    _edit_catalogue(data_dir, lambda raw: _rule(raw, "character_customisation",
                                                "secondary_skills").update(covered_by="xp_for_magic_items"))
    with pytest.raises(ValueError, match="xp_for_magic_items"):
        GameData.load(data_dir)


def test_validator_rejects_setting_under_unbuilt_ancestor(tmp_path):
    data_dir = _copy_data(tmp_path)
    _edit_catalogue(data_dir, lambda raw: _rule(raw, "advancement",
        "xp_for_magic_items").update(children=[{"id": "kid", "name": "Kid", "setting": "cantrips"}]))
    with pytest.raises(ValueError, match="unbuilt ancestor"):
        GameData.load(data_dir)


def test_validator_requires_every_literal_value_to_have_an_option(tmp_path):
    data_dir = _copy_data(tmp_path)
    _edit_catalogue(data_dir, lambda raw: raw["groups"][0]["options"].pop())
    with pytest.raises(ValueError, match="descending_thac0"):
        GameData.load(data_dir)


def test_validator_requires_every_nested_choice_value(tmp_path):
    data_dir = _copy_data(tmp_path)
    _edit_catalogue(data_dir, lambda raw: _rule(raw, "adventuring", "encumbrance")["options"].pop())
    with pytest.raises(ValueError, match="slots"):
        GameData.load(data_dir)


@pytest.mark.parametrize("edit,match", [
    (lambda p: p["choices"].update(ac_system="sideways"), "sideways"),
    (lambda p: p["choices"].update(variable_weapon_damage="x"), "variable_weapon_damage"),
    (lambda p: p.update(rules=["xp_for_magic_items"]), "xp_for_magic_items"),
    (lambda p: p.update(include_tags=["zzz"]), "zzz"),
])
def test_validator_rejects_bad_presets(tmp_path, edit, match):
    data_dir = _copy_data(tmp_path)
    _edit_catalogue(data_dir, lambda raw: edit(raw["presets"][0]))
    with pytest.raises(ValueError, match=match):
        GameData.load(data_dir)


# ── Rendering ───────────────────────────────────────────────────────────────

def test_settings_page_never_shows_unbuilt_rules(client):   # replaces the pending-badge guard
    text = client.get("/settings?new=1").text
    for name in ("XP for magic items", "Morale", "Parrying"):
        assert name not in text
    assert "†" not in text
    # The only B/X on the page is the core content choice and the "B/X
    # Options Only" switch, never a rule's tag.
    for phrase in ("B/X content", "Basic/Expert", "B/X Options Only", "B/X play",
                   "B/X magic items"):
        text = text.replace(phrase, "")
    assert "B/X" not in text


def test_settings_page_shows_grouped_core_rules(client):
    text = client.get("/settings?new=1").text
    for name in ("Armour Class and Attack Rolls", "Demihuman Characters",
                 "Character Customisation", "Class Capabilities", "Survivability",
                 "Advancement", "Adventuring", "Combat Options"):
        assert name in text
    assert "Magic Items</legend>" not in text
    assert "PB p25" in text                       # page refs shown
    assert 'name="ac_system"' in text and 'value="descending_matrix"' in text
    assert 'name="demihumans"' in text and 'value="both"' in text
    assert 'name="ascending_ac"' not in text and 'name="separate_race_class"' not in text


def test_payload_core_groups_carry_no_tags(client):
    payload = client.get("/settings?new=1", headers={"X-AOSE-SPA": "1"}).json()["data"]
    assert "classic_source_id" not in payload
    assert [g["id"] for g in payload["core_groups"]] == [
        "armour_class", "demihumans", "character_customisation", "class_capabilities",
        "survivability", "advancement", "adventuring", "combat_options"]
    assert "tag" not in repr(payload["core_groups"])
    row = payload["core_groups"][2]["rules"][0]
    assert {"name", "page", "description"} <= set(row)
    # Shelves hold the other books only: the core game has its own section.
    assert [s["id"] for s in payload["shelves"]] == ["supplement", "carcass_crawler", "adventure"]
    assert "ose_core" not in repr(payload["shelves"])


# ── Form parsing ────────────────────────────────────────────────────────────

def test_form_requires_and_children():
    rs = parse_form(FormData([("demihumans", "demihuman_classes"),
        ("lift_demihuman_restrictions", "on"), ("human_racial_abilities", "on"),
        ("multiclassing", "on"), ("ac_system", "descending_matrix")]))
    assert not rs.lift_demihuman_restrictions and not rs.human_racial_abilities
    assert not rs.multiclassing and rs.ac_system == "descending_matrix"


def test_form_requires_met_under_both():
    rs = parse_form(FormData([("demihumans", "both"),
        ("lift_demihuman_restrictions", "on"), ("human_racial_abilities", "on"),
        ("multiclassing", "on")]))
    assert rs.demihumans == "both"
    assert rs.lift_demihuman_restrictions and rs.human_racial_abilities and rs.multiclassing


def test_form_child_off_when_parent_off():
    rs = parse_form(FormData([("human_racial_abilities", "on")]))
    assert not rs.human_racial_abilities


def test_form_radios_by_field_name():
    rs = parse_form(FormData([("ac_system", "ascending"),
        ("demihumans", "both"), ("encumbrance", "none")]))
    assert (rs.ac_system, rs.demihumans, rs.encumbrance) == ("ascending", "both", "none")


def test_form_invalid_radio_falls_back_to_default():
    rs = parse_form(FormData([("ac_system", "sideways"),
                                           ("demihumans", "nope")]))
    assert rs.ac_system == RuleSet().ac_system and rs.demihumans == RuleSet().demihumans


def test_form_ignores_the_interim_checkbox_names():
    rs = parse_form(FormData([("ascending_ac", "on"),
                                           ("separate_race_class", "on")]))
    assert rs == RuleSet()


def test_form_bx_rules_only_turns_off_every_non_bx_rule():
    """Ticked, "B/X rules only" keeps only the rules the book marks B/X (an
    `adnd` or untagged rule posted anyway stays off) and keeps Encumbrance,
    whose options are B/X."""
    form = [("weapon_proficiency", "on"), ("no_alignment_languages", "on"),
            ("high_level_play", "on"), ("subduing", "on"), ("encumbrance", "detailed")]
    rs = parse_form(FormData([*form, ("bx_rules_only", "on"), ("core_content", "all"),
                              ("demihumans", "both"), ("ac_system", "ascending")]))
    assert rs.bx_rules_only
    assert not rs.weapon_proficiency and not rs.no_alignment_languages
    assert rs.high_level_play and rs.subduing and rs.encumbrance == "detailed"
    # "B/X Options Only": B/X content and the one B/X option of each
    # choose-one group (demihuman classes, the attack matrix).
    assert rs.core_content == "bx" and rs.demihumans == "demihuman_classes"
    assert rs.ac_system == "descending_matrix"
    none = parse_form(FormData([("encumbrance", "none"), ("bx_rules_only", "on")]))
    assert none.encumbrance == "none"
    off = parse_form(FormData(form))
    assert not off.bx_rules_only and off.weapon_proficiency and off.no_alignment_languages
    assert off.core_content == "all"


def test_form_bx_experience_leaves_rules_from_another_book():
    """A core rule with a `source` (the STR option of Slots, Carcass Crawler 2)
    is not filtered by "B/X Options Only", like a supplement rule."""
    rs = parse_form(FormData([("encumbrance", "slots"), ("slot_str_modifier", "on"),
                              ("bx_rules_only", "on")]))
    assert rs.encumbrance == "slots" and rs.slot_str_modifier


def test_payload_marks_rows_and_options_from_another_book(client):
    payload = client.get("/settings?new=1", headers={"X-AOSE-SPA": "1"}).json()["data"]
    adventuring = next(g for g in payload["core_groups"] if g["id"] == "adventuring")
    rows = {r["id"]: r for r in adventuring["rules"]}
    assert {o["id"]: o["source"] for o in rows["encumbrance"]["options"]} == {
        "none": None, "basic": None, "detailed": None, "slots": "carcass_crawler_2"}
    assert rows["slot_str_modifier"]["source"] == "carcass_crawler_2"
    demihumans = next(g for g in payload["core_groups"] if g["id"] == "demihumans")
    assert [o["id"] for o in demihumans["options"] if o["bx"]] == ["demihuman_classes"]
    armour = next(g for g in payload["core_groups"] if g["id"] == "armour_class")
    assert [o["id"] for o in armour["options"] if o["bx"]] == ["descending_matrix"]


def test_payload_rows_carry_the_bx_flag(client):
    payload = client.get("/settings?new=1", headers={"X-AOSE-SPA": "1"}).json()["data"]
    bx = {}

    def walk(rows):
        for row in rows:
            bx[row["id"]] = row["bx"]
            walk(row.get("children", []))
    for group in payload["core_groups"]:
        walk(group["rules"])
    assert {i for i, flag in bx.items() if flag} == {
        "reroll_1s_2s_hp_l1", "high_level_play", "encumbrance", "individual_initiative",
        "subduing", "variable_weapon_damage"}
    assert payload["rule_names"]["bx_rules_only"] == "B/X Options Only"


# ── Sheet labels ────────────────────────────────────────────────────────────

def test_sheet_rule_labels_come_from_the_catalogue(game_data):
    from aose.sheet.view import _enabled_optional_rules
    labels = _enabled_optional_rules(
        RuleSet(ac_system="ascending", secondary_skills=True, cantrips=True), game_data)
    assert "Ascending AC and attack bonus" in labels
    assert "Secondary skills" in labels
    assert "Cantrips" in labels
