"""Final whole-branch review fixes for the OSE 2026 rules options.

Strict Mode HP lock (cancel), attack-matrix per-weapon cells and the print
sheet's matrix, order-insensitive campaign rule saves, the hosted-draft
migration write, the preset fallback, race-and-class-only human abilities,
and the server-side Strict refusal of "forget spell".
"""
import json
import logging
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.characters.storage import load_character, save_character
from aose.data.loader import GameData
from aose.models import CharacterSpec, RuleSet
from aose.models.character import ClassEntry
from aose.web.app import create_app
from tests.test_campaign_routes import hosted  # noqa: F401
from tests.test_campaign_strict import _stamp, referee_and_player  # noqa: F401
from aose.paths import game_dir

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = game_dir("ose")
SPA = {"X-AOSE-SPA": "1", "Accept": "application/json"}


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


@pytest.fixture
def local(tmp_path):
    app = create_app(data_dir=DATA_DIR, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", examples_dir=tmp_path / "examples",
                     settings_path=tmp_path / "settings.json")
    client = TestClient(app, follow_redirects=False)
    client.characters_dir = tmp_path / "characters"
    return client


def _spec(**overrides) -> CharacterSpec:
    values = dict(
        name="Brakka", race_id="human",
        abilities={"STR": 16, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        alignment="neutral",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[8])],
        ruleset=RuleSet(),
        race_method="race_and_class",
    )
    values.update(overrides)
    return CharacterSpec(**values)


# ── 1. Strict Mode: cancel must not discard a locked level-up HP roll ──────

def test_engine_cancel_keeps_locked_pending_roll(data):
    from aose.engine.leveling import cancel_pending_level_up, roll_pending_hp
    spec = _spec()
    spec.classes[0].xp = 2500
    cancel_pending_level_up(spec, "fighter", strict=True)        # nothing pending: fine
    rolled = roll_pending_hp(spec, data, "fighter")
    with pytest.raises(ValueError, match="locked"):
        cancel_pending_level_up(spec, "fighter", strict=True)
    assert spec.pending_level_up == {"fighter": rolled}
    cancel_pending_level_up(spec, "fighter")                      # not strict: discards
    assert spec.pending_level_up == {}


def test_strict_campaign_roll_cancel_roll_keeps_hp(referee_and_player):  # noqa: F811
    """The binding example: the referee turns Strict Mode on, the player levels
    up, and cannot re-roll HP, not even by cancelling the level-up first."""
    from aose.characters.database import HostedCharacters
    app, clients, service, cid, thorin = referee_and_player
    bob = clients["bob"]
    owner = HostedCharacters(app.state.database, "uid-bob")
    service.set_strict(cid, "uid-alice", True)
    lu = f"/character/{thorin}/level-up/fighter"
    assert bob.post(f"{lu}/roll", data=_stamp(bob, thorin)).status_code == 303
    pending = load_character(thorin, owner).pending_level_up["fighter"]

    cancel = bob.post(f"{lu}/cancel", data=_stamp(bob, thorin))
    assert cancel.status_code == 400
    assert "locked" in cancel.text
    assert load_character(thorin, owner).pending_level_up == {"fighter": pending}

    assert bob.post(f"{lu}/roll", data=_stamp(bob, thorin)).status_code == 400
    after = load_character(thorin, owner)
    assert after.pending_level_up == {"fighter": pending}
    assert after.classes[0].level == 1

    # The sheet offers no Cancel once the strict roll is made (Confirm only).
    page = bob.get(f"/character/{thorin}").text
    assert f"{lu}/confirm" in page
    assert f"{lu}/cancel" not in page


def test_cancel_still_offered_and_works_when_not_strict(referee_and_player):  # noqa: F811
    app, clients, service, cid, thorin = referee_and_player
    bob = clients["bob"]
    lu = f"/character/{thorin}/level-up/fighter"
    assert bob.post(f"{lu}/roll", data=_stamp(bob, thorin)).status_code == 303
    assert f"{lu}/cancel" in bob.get(f"/character/{thorin}").text
    assert bob.post(f"{lu}/cancel", data=_stamp(bob, thorin)).status_code == 303


# ── 2. Per-weapon attack-matrix cells (PB p239/p245) ────────────────────────

def test_weapon_matrix_row_applies_modifier_after_the_row_lookup():
    from aose.engine.attack_bonus import attack_matrix_row, weapon_matrix_row
    plus_two = dict(weapon_matrix_row(19, 17))      # THAC0 19, +2 to hit
    assert dict(attack_matrix_row(19))[-3] == 20
    assert plus_two[-3] == 18                       # was clamp(17 + 3) = 20
    assert plus_two[9] == 8
    minus_one = dict(weapon_matrix_row(10, 11))     # THAC0 10, -1 to hit
    assert dict(attack_matrix_row(10))[9] == 2
    assert minus_one[9] == 3                        # was clamp(11 - 9) = 2
    assert dict(weapon_matrix_row(10, 7))[9] == 2   # never below 2 (natural 1 misses)
    assert dict(weapon_matrix_row(19, 23))[-3] == 20  # never above 20 (natural 20 hits)
    assert weapon_matrix_row(19, 19) == attack_matrix_row(19)


def test_attack_profiles_carry_matrix_cells_only_in_matrix_mode(data):
    from aose.engine.attacks import attack_profiles
    matrix = attack_profiles(_spec(ruleset=RuleSet(ac_system="descending_matrix")), data)
    unarmed = matrix[0]
    assert unarmed.to_hit_thac0 == 17                # STR 16: +2
    assert len(unarmed.matrix) == 13
    assert unarmed.matrix[-1] == 18                  # AC -3
    assert attack_profiles(_spec(), data)[0].matrix == []


def test_sheet_payload_carries_the_base_matrix_row(data):
    from aose.engine.attack_bonus import attack_matrix_row
    from aose.sheet.view import build_sheet
    sheet = build_sheet(_spec(ruleset=RuleSet(ac_system="descending_matrix")), data)
    assert [(c.ac, c.roll) for c in sheet.attack_matrix] == attack_matrix_row(19)
    assert build_sheet(_spec(), data).attack_matrix == []


def test_live_sheet_matrix_cells_are_adjusted_per_weapon(local):
    """SSR markup: the Unarmed row (+2 STR) reads 18 against AC -3."""
    spec = _spec(ruleset=RuleSet(ac_system="descending_matrix"))
    save_character("brakka", spec, local.characters_dir)
    html = local.get("/character/brakka").text
    row = re.search(r'<tr class="w[^"]*"[^>]*>\s*<td class="l">Unarmed.*?</tr>', html, re.S)
    assert row is not None
    cells = [re.sub(r"<[^>]+>", "", c).strip()   # Dmg and Hit hold roll buttons
             for c in re.findall(r'<td class="m[^"]*">(.*?)</td>', row.group(0), re.S)]
    # damage, hit bonus, then AC 9 .. -3
    assert cells[1] == "+2"
    assert cells[2:] == ["8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "18", "18"]


# ── 3. Print / share / campaign sheet shows the matrix ─────────────────────

def test_print_sheet_shows_attack_matrix_row(local):
    spec = _spec(ruleset=RuleSet(ac_system="descending_matrix"))
    save_character("brakka", spec, local.characters_dir)
    html = local.get("/character/brakka/print").text
    assert "Attack matrix: THAC0 19 row" in html
    assert '<table class="attack-matrix">' in html
    table = html[html.index('<table class="attack-matrix">'):]
    table = table[:table.index("</table>")]
    heads = re.findall(r'<th class="num">([^<]*)</th>', table)
    rolls = re.findall(r'<td class="num">([^<]*)</td>', table)
    assert heads == ["9", "8", "7", "6", "5", "4", "3", "2", "1", "0", "−1", "−2", "−3"]
    assert rolls == ["10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "20", "20"]


def test_print_sheet_without_matrix_mode_keeps_thac0(local):
    save_character("brakka", _spec(), local.characters_dir)
    html = local.get("/character/brakka/print").text
    assert "Attack matrix" not in html
    assert '<table class="attack-matrix">' not in html


def test_campaign_view_attack_profiles_use_per_weapon_matrix(data):
    from aose.sheet.view import build_sheet
    from aose.web.print_render import render_print_sheet
    sheet = build_sheet(_spec(ruleset=RuleSet(ac_system="descending_matrix")), data)
    html = render_print_sheet(sheet, game=data.game, auto_print=False, campaign_view=True)
    table = html[html.index("Roll needed to hit AC"):]
    unarmed = table[table.index("<td>Unarmed</td>"):]
    unarmed = unarmed[:unarmed.index("</tr>")]
    # Unarmed (+2): AC -3 reads 18, not clamp(17 + 3) = 20.
    rolls = re.findall(r'<td class="num">([^<]*)</td>', unarmed)
    assert rolls == ["8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "18", "18"]


# ── 4. Strict-only campaign save ignores content_sources order ─────────────

def test_strict_only_save_with_reordered_content_sources_keeps_revision(hosted):  # noqa: F811
    from aose.campaigns.service import CampaignService
    from tests.conftest import create_campaign_as
    app, _clients = hosted
    service = CampaignService(app.state.database, app.state.games)
    keys = ["carcass_crawler_1", "carcass_crawler_3"]
    cid = create_campaign_as(service, "uid-alice", "Order Keep", "Alice",
                             RuleSet(content_sources=keys))["id"]
    with app.state.database.connect() as conn:
        before = conn.execute("SELECT rules_revision FROM campaigns WHERE id=?", (cid,)).fetchone()[0]
    service.update_rules(cid, "uid-alice", RuleSet(content_sources=list(reversed(keys))),
                         expected_revision=before)
    with app.state.database.connect() as conn:
        after = conn.execute("SELECT rules_revision FROM campaigns WHERE id=?", (cid,)).fetchone()[0]
    assert after == before


# ── 5. Hosted-draft migration: a failed write never stops startup ──────────

def test_draft_migration_write_error_is_logged_and_skipped(tmp_path, monkeypatch, caplog):
    from aose.characters import shape_migration
    drafts = tmp_path / "users" / "uid-x" / "drafts"
    drafts.mkdir(parents=True)
    old = {"ruleset": {"separate_race_class": True}}
    (drafts / "a.json").write_text(json.dumps(old), encoding="utf-8")
    (drafts / "b.json").write_text(json.dumps(old), encoding="utf-8")
    real = shape_migration._write_json
    calls = []

    def flaky(path, value):
        calls.append(path.name)
        if path.name == "a.json":
            raise OSError("disk full")
        real(path, value)

    monkeypatch.setattr(shape_migration, "_write_json", flaky)
    conn = sqlite3.connect(":memory:")
    with caplog.at_level(logging.WARNING, logger=shape_migration.__name__):
        changed = shape_migration.migrate_stored_shapes(conn, None, users_root=tmp_path / "users")
    assert calls == ["a.json", "b.json"]
    assert changed == 1
    assert "a.json" in caplog.text
    assert "separate_race_class" not in json.loads((drafts / "b.json").read_text())["ruleset"]


# ── 6. No presets at all: callers still get a ruleset ──────────────────────

def test_default_preset_falls_back_to_plain_ruleset_without_presets(data):
    import dataclasses
    from aose.characters.settings import (UserSettings, default_preset, default_ruleset)
    bare = dataclasses.replace(
        data, optional_rules=data.optional_rules.model_copy(update={"presets": []}))
    preset = default_preset(bare, UserSettings())
    assert preset is not None and preset.ruleset == RuleSet()
    assert default_ruleset(bare, Path("no-such-settings.json")) == RuleSet()


def test_default_preset_falls_back_to_first_available(data):
    import dataclasses
    from aose.characters.settings import UserPreset, UserSettings, default_preset
    bare = dataclasses.replace(
        data, optional_rules=data.optional_rules.model_copy(update={"presets": []}))
    own = UserPreset(id="mine", name="Mine", ruleset=RuleSet(ac_system="ascending"))
    assert default_preset(bare, UserSettings(presets=[own])).id == "mine"


# ── 7/8. Human racial abilities: race and class + the rule only ────────────

HUMAN_RULES = RuleSet(lift_demihuman_restrictions=True, human_racial_abilities=True,
                      multiclassing=True, individual_initiative=True)


def _human(ruleset, method="race_and_class"):
    return _spec(ruleset=ruleset, race_method=method,
                 abilities={"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10})


def _human_feature_effects(spec, data):
    from aose.engine.features import feature_modifiers
    from aose.engine.retainers import initial_loyalty
    from aose.sheet.view import build_sheet
    init = [m for m in feature_modifiers(spec, data) if m.target == "initiative"]
    sheet = build_sheet(spec, data)
    names = {f.name for f in sheet.race_features}
    return init, initial_loyalty(spec, "human", data), names


def test_human_abilities_apply_with_rule_and_race_and_class(data):
    from aose.engine import ability_mods
    init, loyalty, names = _human_feature_effects(_human(HUMAN_RULES), data)
    assert [m.source for m in init] == ["Decisiveness"]
    assert loyalty == ability_mods.base_loyalty(10) + 1
    assert {"Blessed", "Decisiveness", "Leadership"} <= names


@pytest.mark.parametrize("spec", [
    _human(HUMAN_RULES.model_copy(update={"human_racial_abilities": False})),
    _human(HUMAN_RULES, method="demihuman_class"),
], ids=["rule-off", "demihuman-class"])
def test_human_abilities_do_not_apply(spec, data):
    from aose.engine import ability_mods
    init, loyalty, names = _human_feature_effects(spec, data)
    assert init == []
    assert loyalty == ability_mods.base_loyalty(10)
    assert not names & {"Blessed", "Decisiveness", "Leadership", "Ability Modifiers (Optional Rule)"}


def test_demihuman_class_sheet_does_not_list_race_and_class_rules(data):
    from aose.sheet.view import build_sheet
    catalogue = {r.setting: r.name for r in data.optional_rules.rows()
                 if getattr(r, "setting", None)}
    race_and_class_only = {catalogue[k] for k in
                           ("lift_demihuman_restrictions", "human_racial_abilities", "multiclassing")}
    split = build_sheet(_human(HUMAN_RULES), data).enabled_optional_rules
    assert race_and_class_only <= set(split)
    dh = build_sheet(_human(HUMAN_RULES, method="demihuman_class"), data).enabled_optional_rules
    assert not race_and_class_only & set(dh)
    assert catalogue["individual_initiative"] in dh


# ── 9. Strict Mode refuses "forget spell" on the server ───────────────────

def _caster(local):
    spec = _spec(classes=[ClassEntry(class_id="magic_user", level=1, hp_rolls=[3],
                                     spellbook=["sleep", "read_magic"])])
    save_character("mage", spec, local.characters_dir)
    return {"class_id": "magic_user", "spell_id": "sleep"}


def test_forget_spell_refused_under_strict(local, strict):
    form = _caster(local)
    response = local.post("/character/mage/spells/forget", data=form)
    assert response.status_code == 400
    assert "Strict" in response.json()["detail"]
    assert "sleep" in load_character("mage", local.characters_dir).classes[0].spellbook


def test_forget_spell_allowed_without_strict(local):
    form = _caster(local)
    assert local.post("/character/mage/spells/forget", data=form).status_code == 303
    assert "sleep" not in load_character("mage", local.characters_dir).classes[0].spellbook
