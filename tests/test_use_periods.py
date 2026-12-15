"""Innate uses over periods beyond the day (fairy runes, DPB p92-99): once per
Level, per week, per year and once ever, banded by Level (``period_by_level``).
A rest restores only daily uses; a Level gained restores once-per-Level uses;
week and year uses are restored by hand (A71); once-ever uses never come back.
A duplicate (a repeatable option chosen again) doubles its uses, each time (A82). Proved on the
fixture pack's ``fx_charms`` table drawn by ``fx_charmer``."""
import random

import pytest
from fastapi.testclient import TestClient

from aose.characters.storage import load_character, new_character_id, save_character
from aose.data.loader import GameData
from aose.engine.innate import innate_abilities, reset_innate, spend_innate, use_limit
from aose.engine.leveling import level_up
from aose.models import Ability, CharacterSpec, ClassEntry, DailyUses, RuleSet, UsePeriod
from aose.paths import game_dir
from aose.sheet.view import build_sheet
from aose.web.app import create_app
from tests.twin import EXAMPLES_DIR, FIXTURE_PACK, TWIN_ID, fixture_games

ABILITIES = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 13}


@pytest.fixture(scope="module")
def fx():
    return GameData.load(FIXTURE_PACK)


@pytest.fixture(scope="module")
def ose():
    return GameData.load(game_dir("ose"))


def fey_charmer(fx, level, charms):
    return CharacterSpec(
        name="Wisp", race_id="fx_fey", alignment="neutral", abilities=ABILITIES,
        ruleset=RuleSet(game=TWIN_ID, **fx.game.pinned_rules),
        classes=[ClassEntry(class_id="fx_charmer", level=level, hp_rolls=[3] * level)],
        feature_choices={"fx_charms": list(charms)},
    )


def only(abilities, ability_id):
    return next(a for a in abilities if a.id == ability_id)


def spend_all(spec, fx):
    for ab in innate_abilities(spec, fx):
        for _ in range(ab.remaining):
            spec = spend_innate(spec, ab.id, fx)
    return spec


def confirm_gain(spec, fx):
    entry = spec.classes[0]
    entry.xp = fx.classes["fx_charmer"].progression[entry.level + 1].xp_required
    level_up(spec, fx, "fx_charmer", rng=random.Random(1))


def test_use_limit_bands():
    du = DailyUses(per_day=2, period_by_level={1: UsePeriod(per="level"), 3: UsePeriod(uses=2, per="week")})
    assert [use_limit(du, lvl) for lvl in (1, 2, 3, 9)] == [(1, "level"), (1, "level"), (2, "week"), (2, "week")]
    assert use_limit(DailyUses(per_day=3), 4) == (3, "day")
    assert use_limit(DailyUses(per_day=1, period_by_level={3: UsePeriod(per="year")}), 2) == (1, "day")


def test_a_duplicate_rune_doubles_its_uses(fx):
    ab = only(innate_abilities(fey_charmer(fx, 1, ["fx_ember", "fx_ember"]), fx), "fx_ember")
    assert (ab.max_uses, ab.period) == (2, "level")


def test_each_further_duplicate_doubles_again(fx):
    """A82: the doubling (DPB p92) applies on each duplicate: 3 copies give 4x,
    4 copies 8x, not a sum."""
    for copies, uses in ((3, 4), (4, 8)):
        ab = only(innate_abilities(fey_charmer(fx, 1, ["fx_ember"] * copies), fx), "fx_ember")
        assert ab.max_uses == uses, copies


def test_rest_restores_only_daily_uses(fx):
    s = spend_all(fey_charmer(fx, 3, ["fx_ember", "fx_wisp"]), fx)   # ember: week at L3; wisp: 1/day
    assert s.innate_uses == {"fx_ember": 1, "fx_wisp": 1}
    s = reset_innate(s, fx)
    assert s.innate_uses == {"fx_ember": 1}


def test_reset_clears_counters_no_longer_reached(fx):
    s = fey_charmer(fx, 3, ["fx_ember"]).model_copy(update={"innate_uses": {"fx_gone": 1, "fx_ember": 1}})
    assert reset_innate(s, fx).innate_uses == {"fx_ember": 1}
    assert reset_innate(s, fx, periods=("day", "week")).innate_uses == {}


def test_a_level_gain_restores_once_per_level_uses(fx):
    s = spend_all(fey_charmer(fx, 1, ["fx_ember"]), fx)
    assert s.innate_uses == {"fx_ember": 1}
    confirm_gain(s, fx)                                                # Level 1 -> 2
    assert s.classes[0].level == 2 and "fx_ember" not in s.innate_uses


def test_an_ever_use_stays_spent(fx):
    s = spend_all(fey_charmer(fx, 2, ["fx_chime", "fx_glow"]), fx)
    peal = only(innate_abilities(s, fx), "fx_chime_peal")
    assert (peal.max_uses, peal.period, peal.remaining) == (1, "ever", 0)
    s = reset_innate(s, fx)
    assert s.innate_uses == {"fx_chime": 1, "fx_chime_peal": 1, "fx_glow": 1}
    confirm_gain(s, fx)                                                # Level 2 -> 3
    assert s.innate_uses == {"fx_chime_peal": 1}             # chime and glow were per Level


def test_reset_without_data_clears_all(fx):
    s = spend_all(fey_charmer(fx, 2, ["fx_chime", "fx_glow"]), fx)
    assert reset_innate(s).innate_uses == {}


def test_sheet_rows_carry_the_period(fx):
    rows = {r.id: r for r in build_sheet(fey_charmer(fx, 3, ["fx_ember", "fx_wisp"]), fx).innate_abilities}
    assert rows["fx_ember"].model_dump()["period"] == "week"
    assert "period" not in rows["fx_wisp"].model_dump()


def test_ose_innate_rows_dump_as_before(ose):
    spec = CharacterSpec(name="Scale", abilities={a: 10 for a in Ability}, race_id="dragonborn",
                         alignment="neutral", classes=[ClassEntry(class_id="fighter", level=2, hp_rolls=[8, 5])])
    rows = build_sheet(spec, ose).model_dump(mode="json")["innate_abilities"]
    assert rows and all("period" not in r for r in rows)
    assert {a.period for a in innate_abilities(spec, ose)} == {"day"}


# --- the rest route ------------------------------------------------------------

@pytest.fixture
def fx_client(tmp_path, tmp_path_factory):
    packs = tmp_path_factory.mktemp("packs")
    app = create_app(games=fixture_games(packs), characters_dir=tmp_path / "characters",
                     drafts_dir=tmp_path / "drafts", settings_path=tmp_path / "settings.json",
                     examples_dir=EXAMPLES_DIR, seed_from_examples=False)
    c = TestClient(app, follow_redirects=False)
    c.characters = tmp_path / "characters"
    return c


def test_a_nights_rest_keeps_week_uses_spent(fx_client, fx):
    spec = spend_all(fey_charmer(fx, 3, ["fx_ember", "fx_wisp"]), fx)
    cid = new_character_id()
    save_character(cid, spec, fx_client.characters)
    assert fx_client.post(f"/character/{cid}/rest/night", data={"mode": "restore"}).status_code == 303
    assert load_character(cid, fx_client.characters).innate_uses == {"fx_ember": 1}
    # the restore control gives a week use back by hand
    assert fx_client.post(f"/character/{cid}/innate/restore", data={"ability_id": "fx_ember"}).status_code == 303
    assert load_character(cid, fx_client.characters).innate_uses == {}


def test_a_spell_routed_innate_row_carries_its_period(monkeypatch):
    """An innate ability cast as a spell (its row in the spell list) names its
    period for the spell modal; a daily one omits it, so OSE sheets keep their
    shape (3b Task 12)."""
    from aose.data.games import Games
    from aose.engine.innate import InnateAbility
    from aose.paths import DATA_ROOT
    from aose.sheet import view

    dw = Games.load(DATA_ROOT).get("dolmenwood")
    spell = dw.spells["fog_cloud"] if "fog_cloud" in dw.spells else next(
        s for s in dw.spells.values() if view.spell_source_engine._spell_caster_type(s, dw) == "arcane")
    rows = []
    for period in ("week", "day"):
        ab = InnateAbility(id=f"rune_{period}", name="Rune", text="", source="Enchanter",
                           spell_id=spell.id, max_uses=1, used=0, remaining=1, period=period)
        monkeypatch.setattr(view, "_routed_innate", lambda spec, data, ab=ab: [(ab, "arcane", spell)])
        spec = CharacterSpec(name="R", abilities=dict(ABILITIES), race_id="human", alignment="neutral",
                             classes=[ClassEntry(class_id="enchanter", level=1, hp_rolls=[4])],
                             ruleset=RuleSet(game="dolmenwood"))
        (row,) = [r for b in view.spell_lists_view(spec, dw) for lv in b.levels for r in lv.rows
                  if r.source_kind == "innate"]
        rows.append(row.model_dump(mode="json"))
    assert rows[0]["period"] == "week"
    assert "period" not in rows[1]


def test_a_feature_names_its_innate_ability_by_id():
    """3b fix wave M3: a feature that is also an innate ability carries the
    innate row's id (the card's period is matched by id, not by name); one
    with no uses carries none, and the key is omitted."""
    from aose.data.games import pinned_spec
    dw = GameData.load(game_dir("dolmenwood"))
    spec = pinned_spec(CharacterSpec(
        name="Wren", race_id="human", race_method="race_and_class", alignment="neutral",
        abilities=ABILITIES, ruleset=RuleSet(game="dolmenwood"),
        classes=[ClassEntry(class_id="enchanter", level=1, hp_rolls=[4])],
        feature_choices={"glamours": ["awe"], "lesser_runes": ["fog_cloud"]}), dw)
    sheet = build_sheet(spec, dw)
    rows = {f.name: f for f in sheet.class_features}
    assert rows["Fog Cloud"].innate_id == "fog_cloud"
    assert "fog_cloud" in {ab.id for ab in sheet.innate_abilities}
    assert rows["Awe"].innate_id is None and "innate_id" not in rows["Awe"].model_dump()
