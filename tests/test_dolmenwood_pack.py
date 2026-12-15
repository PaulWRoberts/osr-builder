"""The Dolmenwood pack (``data/dolmenwood/``) lands beside OSE: its profile,
catalogue and pins (two games, Phase 2a Task 2). Rules: the Dolmenwood
Player's Book (DPB)."""
import json

import pytest
import yaml
from fastapi.testclient import TestClient

from aose.characters import load_draft, save_draft
from aose.data.games import Games, apply_pins
from aose.data.loader import GameData
from aose.engine.ability_mods import (
    AdjustmentError, adjustable_abilities, validate_ability_adjustments)
from aose.models import RuleSet
from aose.models.omit import full_dump
from aose.paths import DATA_ROOT, PROJECT_ROOT, game_dir
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


@pytest.fixture
def client(tmp_path, games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    client = TestClient(app)
    client.drafts = tmp_path / "drafts"
    return client


def offered_fields(data) -> set[str]:
    """Every RuleSet field the pack's rules form offers."""
    out = set()
    for group in data.optional_rules.built_groups():
        if group.setting is not None:
            out.add(group.setting)

        def walk(rows):
            for row in rows:
                out.add(row.setting)
                walk(getattr(row, "children", []))
        walk(group.rules)
    return out


def test_dolmenwood_pack_loads_beside_ose(games, dw):
    assert games.available_ids == ("ose", "dolmenwood")
    game = dw.game
    assert game.terms.race == "Kindred" and game.terms.a_race == "a Kindred"
    assert [s.label for s in game.saves] == ["Doom", "Ray", "Hold", "Blast", "Spell"]
    assert [s.key for s in game.saves] == ["death", "wands", "paralysis", "breath", "spells"]
    assert game.adjustment.raise_cap == 13 and len(game.adjustment.lowerable) == 6
    assert [d.id for d in game.currency] == ["pp", "gp", "sp", "cp"]
    assert game.brand_name == "Dolmenwood" and game.movement_display == "speed"
    assert (game.misc_gear_cn, game.broken_speech_at) == (None, None)
    assert game.literacy == {3: "basic", 6: "literate"}
    assert [s.id for s in game.skills.general if not s.granted] == ["listen", "search", "survival"]
    assert game.core_source == "dpb" and set(dw.sources) == {"dpb", "dmb"}
    assert dw.has_bx_content is False
    assert dw.languages.alignment == {}
    assert dw.languages.additional == ["caprice", "gaffe", "liturgic", "old_woldish", "sylvan"]


def test_dolmenwood_offers_ten_rules_and_pins_the_rest(dw):
    assert offered_fields(dw) == {"encumbrance", "reroll_1s_2s_hp_l1", "skill_expertise",
                                  "buy_equipment",       # DPB p19: buying is optional
                                  "deaths_door", "subduing",  # DPB p168
                                  "two_weapon_fighting",
                                  "training",            # DPB p25
                                  "disallowed_gear",     # DPB p119
                                  "simple_spell_books"}  # DPB p78
    rs = dw.game.pinned_rules
    assert rs["ac_system"] == "ascending" and rs["age_lifespan"] is True
    assert rs["quick_equipment"] is True and rs["variable_weapon_damage"] is True
    assert rs["no_alignment_languages"] is True and rs["combat_talents"] is False


def test_dolmenwood_standard_preset_tracks_weight(dw):
    from aose.engine.presets import builtin_presets
    assert dw.game.first_preset == "dw_standard"
    (preset,) = builtin_presets(dw)
    assert (preset.id, preset.name) == ("dw_standard", "Dolmenwood (standard)")
    assert preset.ruleset.encumbrance == "detailed"     # DPB p148, Decision D1
    assert not preset.ruleset.skill_expertise and not preset.ruleset.reroll_1s_2s_hp_l1
    assert not preset.ruleset.buy_equipment and preset.ruleset.quick_equipment   # DPB p19
    assert dw.optional_rules.unoffered_values(preset.ruleset) == []


def test_ose_dump_unchanged_by_new_pins():
    ose = GameData.load(game_dir("ose"))
    assert ose.game.pinned_rules == {"skill_expertise": False, "buy_equipment": True,
                                     "disallowed_gear": False, "simple_spell_books": False}
    pinned = apply_pins(RuleSet(), ose)
    assert "skill_expertise" not in pinned.model_dump()
    assert "disallowed_gear" not in pinned.model_dump()
    assert "simple_spell_books" not in pinned.model_dump()
    assert pinned.model_dump() == RuleSet().model_dump()
    assert full_dump(pinned)["skill_expertise"] is False


def test_hosted_compose_gives_each_game_its_own_site():
    """The hosted site serves OSE and Dolmenwood on hosts of their own: every
    host in AOSE_SITES parses, names an offered game, and has a Caddy block
    (the deploy's smoke check fetches each one)."""
    from aose.web.sites import host_for_game, parse_sites, public_sites

    compose = yaml.safe_load((PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    env = compose["services"]["app"]["environment"]
    offered = env["AOSE_GAMES"].split(",")
    assert offered[0] == "ose"
    sites = parse_sites(env["AOSE_SITES"], Games.load(DATA_ROOT))
    assert set(sites.values()) == set(offered) == {"ose", "dolmenwood"}
    public = public_sites(env["AOSE_SITES"])
    assert public == {"builder.dungeoncrawl.quest"}           # the safe view for all
    assert host_for_game(sites, "ose", public) == "ose.dungeoncrawl.quest"
    assert host_for_game(sites, "dolmenwood") == "dolmenwood.dungeoncrawl.quest"
    caddy = (PROJECT_ROOT / "deploy" / "caddy-site.example").read_text(encoding="utf-8")
    assert all(host in caddy for host in sites)


def _dw_json(**ruleset) -> dict:
    thorin = json.loads((EXAMPLES_DIR / "thorin.json").read_text(encoding="utf-8"))
    thorin["ruleset"] = {"game": "dolmenwood", **ruleset}
    return thorin


def test_import_refuses_an_unoffered_rule_value(client):
    body = json.dumps(_dw_json(encumbrance="none")).encode()
    r = client.post("/import", files={"file": ("dw.json", body, "application/json")},
                    follow_redirects=False)
    assert r.status_code == 400
    assert "This character uses rules Dolmenwood doesn't offer: encumbrance=none." in r.text


def _dw_draft(client) -> str:
    r = client.get("/wizard/new?game=dolmenwood", follow_redirects=False)
    assert r.status_code == 303, r.text
    return r.headers["location"].strip("/").split("/")[1]


def test_rules_form_refuses_an_unoffered_value(client):
    draft_id = _dw_draft(client)
    before = load_draft(draft_id, client.drafts)["ruleset"]
    r = client.post(f"/wizard/{draft_id}/rules", data={"encumbrance": "none"},
                    follow_redirects=False)
    assert r.status_code == 400
    assert "encumbrance=none" in r.text
    assert load_draft(draft_id, client.drafts)["ruleset"] == before
    # offered values are taken; slots since Phase 2b (DPB p149)
    for value in ("basic", "slots"):
        r = client.post(f"/wizard/{draft_id}/rules", data={"encumbrance": value},
                        follow_redirects=False)
        assert r.status_code == 303
        assert load_draft(draft_id, client.drafts)["ruleset"]["encumbrance"] == value


def test_custom_preset_form_refuses_an_unoffered_value(client):
    r = client.post("/settings/presets?game=dolmenwood",
                    data={"name": "No load", "encumbrance": "none"}, follow_redirects=False)
    assert r.status_code == 400 and "encumbrance=none" in r.text


def test_dolmenwood_adjustment(dw):
    # DPB p18: any non-prime lowers 2 for 1, nothing below 9, no prime above 13
    tmp_fighter = GameData.load(game_dir("ose")).classes["fighter"]   # prime STR
    assert "CHA" in adjustable_abilities([tmp_fighter], dw.game.adjustment)["lowerable"]
    scores = {"STR": 12, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 12}
    validate_ability_adjustments(scores, [tmp_fighter], {"STR": 1, "CHA": -2},
                                 dw.game.adjustment)
    with pytest.raises(AdjustmentError, match="13"):
        validate_ability_adjustments({**scores, "STR": 13}, [tmp_fighter],
                                     {"STR": 1, "CHA": -2}, dw.game.adjustment)
