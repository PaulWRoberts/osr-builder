"""Dolmenwood's enchanter (two games, Phase 3b Task 9): DPB pp62-63, with
Learning Runes on p92. Glamours and runes are roll-or-pick choice groups
(A67); the Rune Granted roll is a grant roll made at each Level gained."""
import pytest
from fastapi.testclient import TestClient

from aose.characters.drafts import load_draft, save_draft
from aose.data.games import Games, pinned_spec
from aose.engine.feature_choices import effective_pick
from aose.engine.grant_rolls import level_bonus, result_for
from aose.engine.level_choices import talent_capacities
from aose.engine.proficiency import allowed_weapon_ids
from aose.models import CharacterSpec, ClassEntry, RuleSet
from aose.paths import DATA_ROOT
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR

SPA = {"X-AOSE-SPA": "1"}
ABILITIES = {"STR": 10, "INT": 13, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 13}


@pytest.fixture(scope="module")
def games():
    return Games.load(DATA_ROOT)


@pytest.fixture(scope="module")
def dw(games):
    return games.get("dolmenwood")


def group(cls, group_id):
    return next(g for g in cls.feature_choices if g.id == group_id)


def enchanter(dw, level, **kw):
    spec = CharacterSpec(
        name="Wren", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
        classes=[ClassEntry(class_id="enchanter", level=level, hp_rolls=[4] * level)],
        ruleset=RuleSet(game="dolmenwood"), **kw)
    return pinned_spec(spec, dw)


# ── The data (DPB p62-63, p92) ─────────────────────────────────────────────

def test_enchanter_glamours_by_level(dw):
    g = group(dw.classes["enchanter"], "glamours")
    assert (g.roll_dice, g.options_from) == ("d20", "glamours")
    assert [effective_pick(g, lv) for lv in range(1, 16)] == [1, 2, 3, 3, 4, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10]


def test_rune_groups(dw):
    cls = dw.classes["enchanter"]
    lesser = group(cls, "lesser_runes")
    assert (lesser.pick_by_level, lesser.roll_dice, lesser.options_from) == ({1: 1}, "d6", "lesser_runes")
    for gid in ("greater_runes", "mighty_runes"):
        g = group(cls, gid)
        assert (g.pick, g.pick_by_level, g.roll_dice, g.options_from) == (0, None, "d6", gid)


def test_rune_granted_table(dw):
    (r,) = dw.classes["enchanter"].grant_rolls
    assert (r.id, r.dice, r.from_level) == ("rune_granted", "2d6", 2)
    assert [result_for(r, t).group for t in (2, 3, 7, 8, 11, 12, 15)] == [
        None, "lesser_runes", "lesser_runes", "greater_runes", "greater_runes", "mighty_runes", "mighty_runes"]
    assert [level_bonus(r, lv) for lv in (2, 3, 5, 6, 9, 10, 15)] == [0, 1, 1, 2, 2, 3, 3]


def test_enchanter_core_stats(dw):
    """d6, +1 HP after Level 10, 15 Levels; Light and Medium armour, no
    shields; Small and Medium weapons (p62-63)."""
    c = dw.classes["enchanter"]
    assert (c.prime_requisites, c.hit_die, c.name_level, c.hp_after_name_level, c.max_level) == (
        ["CHA", "INT"], "1d6", 10, 1, 15)
    assert (c.armor_allowed, c.shields_allowed) == (["Light armour", "Medium armour"], False)
    assert c.progression[2].xp_required == 1750 and c.progression[15].xp_required == 940000
    assert c.progression[1].saves["breath"] == 16 and c.progression[15].saves["death"] == 4
    allow = allowed_weapon_ids([c], dw, RuleSet(game="dolmenwood"))
    assert allow.allows(dw.items["longsword"]) and allow.allows(dw.items["dagger"])
    assert not any(allow.allows(i) for i in dw.items.values() if getattr(i, "size", None) == "large")


def test_detect_magic_targets(dw):
    t = dw.classes["enchanter"].skills.targets
    assert [t[min(lv, 10)]["detect_magic"] for lv in range(1, 12)] == [5, 5, 5, 5, 4, 4, 3, 3, 2, 2, 2]


def test_level_2_enchanter_owes_a_rune_roll_and_a_glamour(dw):
    spec = enchanter(dw, 2, feature_choices={"glamours": ["awe"], "lesser_runes": ["fog_cloud"]})
    caps = {c.group_id: c.remaining for c in talent_capacities(spec, dw) if c.remaining}
    assert caps == {"glamours": 1}
    sheet = build_sheet(spec, dw)
    assert any(c.kind == "grant_roll" for c in sheet.level_choices)


# ── Through the wizard ─────────────────────────────────────────────────────

@pytest.fixture
def dw_client(tmp_path, games):
    app = create_app(games=games, characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    client = TestClient(app, follow_redirects=False)
    client.tmp = tmp_path
    return client


def draft_at_class(client, race_id: str) -> str:
    r = client.get("/wizard/new?game=dolmenwood")
    assert r.status_code == 303, r.text
    draft_id = r.headers["location"].strip("/").split("/")[1]
    drafts = client.tmp / "drafts"
    draft = load_draft(draft_id, drafts)
    draft["abilities"] = dict(ABILITIES)
    save_draft(draft_id, draft, drafts)
    for step, form in (("abilities", {}), ("method", {"race_method": "race_and_class"}),
                       ("race", {"race_id": race_id})):
        assert client.post(f"/wizard/{draft_id}/{step}", data=form).status_code == 303, step
    return draft_id


def test_fairy_kindreds_may_be_enchanters(dw_client):
    for race in ("elf", "grimalkin", "woodgrue", "human"):
        d = draft_at_class(dw_client, race)
        classes = dw_client.get(f"/wizard/{d}/class", headers=SPA).json()["data"]["classes"]
        assert {c["id"]: c["allowed_by_race"] for c in classes}["enchanter"] is True, race
        assert dw_client.post(f"/wizard/{d}/class", data={"class_id": "enchanter"}).status_code == 303, race


def test_level_1_enchanter_rolls_a_glamour_and_a_lesser_rune(dw_client, dw, monkeypatch):
    """An elf enchanter rolls a kindred glamour, a class glamour and a lesser
    rune at Class Setup; the two glamours differ (p63: one from each). The
    class glamour is re-rolled over 20 seeds with the kindred's pick set, so a
    roll that ignored it would show (3b fix wave M5)."""
    import random

    from aose.engine import feature_choices as fc
    client = dw_client
    d = draft_at_class(client, "elf")
    for step, form in (("class", {"class_id": "enchanter"}), ("adjust", {}), ("hp/roll", None),
                       ("hp", None), ("identity/age-roll", None)):
        assert client.post(f"/wizard/{d}/{step}", data=form).status_code == 303, step
    draft = load_draft(d, client.tmp / "drafts")
    groups = draft.get("_feature_choice_group_ids", [])
    assert {"kindred_glamour", "glamours", "lesser_runes"} <= set(groups)
    assert not {"greater_runes", "mighty_runes"} & set(groups)
    for gid in groups:
        r = client.post(f"/wizard/{d}/feature-choices/roll", data={"group_id": gid})
        assert r.status_code == 303, (gid, r.text)
    chosen = load_draft(d, client.tmp / "drafts")["feature_choices"]
    glamour_ids = {o.id for o in dw.choice_tables["glamours"].options}
    (kindred,), (klass,), (rune,) = chosen["kindred_glamour"], chosen["glamours"], chosen["lesser_runes"]
    assert kindred != klass
    assert {kindred, klass} <= glamour_ids
    real = fc.roll_choice
    for seed in range(20):
        draft = load_draft(d, client.tmp / "drafts")
        draft["feature_choices"] = {**draft["feature_choices"], "kindred_glamour": [kindred]}
        draft["feature_choices"].pop("glamours", None)
        save_draft(d, draft, client.tmp / "drafts")
        monkeypatch.setattr("aose.web.wizard.roll_choice",
                            lambda group, rng=None, _s=seed, **kw: real(group, random.Random(_s), **kw))
        assert client.post(f"/wizard/{d}/feature-choices/roll", data={"group_id": "glamours"}).status_code == 303
        assert load_draft(d, client.tmp / "drafts")["feature_choices"]["glamours"] != [kindred], seed
    monkeypatch.undo()
    assert rune in {o.id for o in dw.choice_tables["lesser_runes"].options}
    r = client.post(f"/wizard/{d}/identity", data={"name": "Wren", "alignment": "neutral"})
    assert r.status_code == 303 and r.headers["location"].endswith("/equipment"), r.text


def test_rune_granted_rolls_open_rune_picks(dw):
    """A Level 6 enchanter's past rolls: Level 2 rolled 2 (no rune), Level 3
    rolled 7+1 (greater), Level 6 rolled 12+2 (mighty), Levels 4-5 rolled
    lesser. Each opens one pick in its group beside the Level 1 lesser rune."""
    spec = enchanter(dw, 6)
    spec.grant_rolls = {"rune_granted": {2: 2, 3: 8, 4: 5, 5: 6, 6: 14}}
    caps = {c.group_id: c.earned for c in talent_capacities(spec, dw)}
    assert (caps["lesser_runes"], caps["greater_runes"], caps["mighty_runes"]) == (3, 1, 1)
    assert caps["glamours"] == 5
