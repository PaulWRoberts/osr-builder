"""Option tiers (a chosen option's later powers, each from its own Level) and
level-up picks for a kindred's level-banded group. Proved on the fixture pack's
``fx_moss`` (``fx_craft`` drawing ``fx_crafts``; ``fx_marks``, pick_by_level)
with ``fx_charmer``."""
import shutil
from dataclasses import replace

import pytest
import yaml

from aose.data.loader import GameData
from aose.engine.features import feature_modifiers, iter_reached
from aose.engine.innate import innate_abilities
from aose.engine.level_choices import talent_capacities
from aose.models import CharacterSpec, ClassEntry, OptionTier, RuleSet
from aose.paths import game_dir
from aose.sheet.view import build_sheet
from tests.twin import FIXTURE_PACK, TWIN_ID

ABILITIES = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 13}


@pytest.fixture(scope="module")
def fx():
    return GameData.load(FIXTURE_PACK)


@pytest.fixture(scope="module")
def ose():
    return GameData.load(game_dir("ose"))


@pytest.fixture
def tmp_fixture_pack(tmp_path):
    pack = tmp_path / "pack"
    shutil.copytree(FIXTURE_PACK, pack)
    return pack


def moss_charmer(fx, level, *, craft="fx_weaving", marks=("fx_mark_dew",)):
    return CharacterSpec(
        name="Moss", race_id="fx_moss", alignment="neutral", abilities=ABILITIES,
        ruleset=RuleSet(game=TWIN_ID, **fx.game.pinned_rules),
        classes=[ClassEntry(class_id="fx_charmer", level=level, hp_rolls=[3] * level)],
        feature_choices={"fx_craft": [craft], "fx_marks": list(marks), "fx_charms": ["fx_glow"]},
    )


def _names(spec, data):
    return [f.name for f, _l, _s in iter_reached(spec, data)]


def test_tiers_arrive_at_their_level(fx):
    names = lambda lvl: set(_names(moss_charmer(fx, lvl), fx))
    assert "Weave a Thread" in names(1) and "Weave a Rope" not in names(2)
    assert "Weave a Rope" in names(3)
    order = _names(moss_charmer(fx, 3), fx)
    i = order.index("Weaving")
    assert order[i + 1:i + 3] == ["Weave a Thread", "Weave a Rope"]   # right after the option
    rope = next((lvl, src) for f, lvl, src in iter_reached(moss_charmer(fx, 3), fx)
                if f.id == "fx_weaving_rope")
    assert rope == (3, "Fixture Moss")


def test_an_option_without_the_tiers_brings_none(fx):
    assert not {"Weave a Thread", "Weave a Rope"} & set(_names(moss_charmer(fx, 3, craft="fx_baking"), fx))


def test_a_tier_with_daily_uses_is_innate(fx):
    ids = lambda lvl: {a.id: a.max_uses for a in innate_abilities(moss_charmer(fx, lvl), fx)}
    assert "fx_weaving_rope" not in ids(2)
    assert ids(3)["fx_weaving_rope"] == 1


def test_a_reached_tier_reads_as_a_feature(fx):
    """Every collector reads mechanical/granted_modifiers directly: no AttributeError."""
    spec = moss_charmer(fx, 3)
    feature_modifiers(spec, data=fx)
    build_sheet(spec, fx)


def test_a_tiers_modifiers_apply(fx):
    tier = OptionTier(id="fx_t", name="Tier", gained_at_level=2,
                      granted_modifiers=[{"target": "ac", "op": "add", "value": 1}])
    table = fx.choice_tables["fx_crafts"]
    moss = fx.races["fx_moss"]
    craft = moss.feature_choices[0]
    weaving = craft.options[0].model_copy(update={"tiers": [tier]})
    group = craft.model_copy(update={"options": [weaving, *craft.options[1:]]})
    data = replace(fx, races={**fx.races, "fx_moss": moss.model_copy(
        update={"feature_choices": [group, *moss.feature_choices[1:]]})})
    assert table.options[0].tiers[0].id == "fx_weaving_thread"     # the pack is untouched
    srcs = lambda lvl: [m.source for m in feature_modifiers(moss_charmer(data, lvl), data)]
    assert "Tier" not in srcs(1) and "Tier" in srcs(2)


def test_reached_tiers_show_on_the_sheet(fx):
    rows = lambda lvl: [f.name for f in build_sheet(moss_charmer(fx, lvl), fx).race_features]
    assert rows(1)[rows(1).index("Weaving") + 1] == "Weave a Thread"
    assert "Weave a Rope" not in rows(2) and "Weave a Rope" in rows(3)


def test_kindred_groups_earn_picks_by_level(fx):
    caps = {c.group_id: c for c in talent_capacities(moss_charmer(fx, 3), fx)}
    assert (caps["fx_marks"].earned, caps["fx_marks"].remaining) == (3, 2)
    assert "fx_craft" not in caps                                   # a flat pick earns nothing later
    caps = {c.group_id: c for c in talent_capacities(moss_charmer(fx, 3, marks=()), fx)}
    assert (caps["fx_marks"].earned, caps["fx_marks"].remaining) == (3, 3)


def test_race_as_class_has_no_kindred_capacities(fx):
    locked = fx.classes["fx_charmer"].model_copy(update={"race_locked": "fx_moss"})
    data = replace(fx, classes={**fx.classes, "fx_charmer": locked})
    caps = [c.group_id for c in talent_capacities(moss_charmer(data, 3), data)]
    assert caps == ["fx_charms", "fx_greater"]     # the class's own groups only (fx_greater: its grant roll)


def test_ose_capacities_are_unchanged(ose):
    spec = CharacterSpec(
        name="T", abilities={"STR": 12, "INT": 9, "WIS": 9, "DEX": 12, "CON": 12, "CHA": 9},
        race_id="human", classes=[ClassEntry(class_id="fighter", level=5)],
        alignment="neutral", ruleset=RuleSet(combat_talents=True),
        feature_choices={"combat_talents": ["cleave"]},
    )
    caps = talent_capacities(spec, ose)
    assert [(c.group_id, c.earned, c.spent) for c in caps] == [("combat_talents", 2, 1)]
    tiefling = spec.model_copy(update={"race_id": "tiefling"})
    assert [c.group_id for c in talent_capacities(tiefling, ose)] == ["combat_talents"]


# --- loader ------------------------------------------------------------------

def _edit(path, fn):
    obj = yaml.safe_load(path.read_text(encoding="utf-8"))
    fn(obj)
    path.write_text(yaml.safe_dump(obj, sort_keys=False), encoding="utf-8")


def test_loader_rejects_clashing_group_ids(tmp_fixture_pack):
    moss = tmp_fixture_pack / "races" / "fx_moss.yaml"
    _edit(moss, lambda o: o["feature_choices"][1].update(id="fx_charms"))
    with pytest.raises(ValueError, match="fx_moss.*fx_charmer.*fx_charms"):
        GameData.load(tmp_fixture_pack)
    # ... unless the class is the kindred's race-as-class.
    _edit(tmp_fixture_pack / "classes" / "fx_charmer.yaml", lambda o: o.update(race_locked="fx_moss"))
    GameData.load(tmp_fixture_pack)


def test_loader_rejects_a_repeated_tier_id(tmp_fixture_pack):
    def dup(o):
        o["options"][1]["tiers"] = [{"id": "fx_weaving_rope", "name": "Again"}]
    _edit(tmp_fixture_pack / "choice_tables" / "fx_crafts.yaml", dup)
    with pytest.raises(ValueError, match="fx_weaving_rope.*more than once"):
        GameData.load(tmp_fixture_pack)


def test_loader_rejects_a_tier_id_equal_to_a_feature_id(tmp_fixture_pack):
    data = GameData.load(tmp_fixture_pack)
    feature_id = next(f.id for owner in (*data.races.values(), *data.classes.values())
                      for f in owner.features)
    def clash(o):
        o["options"][0]["tiers"][0]["id"] = feature_id
    _edit(tmp_fixture_pack / "choice_tables" / "fx_crafts.yaml", clash)
    with pytest.raises(ValueError, match="equal a race or class feature id"):
        GameData.load(tmp_fixture_pack)


def test_a_tier_refuses_unknown_keys():
    with pytest.raises(ValueError):
        OptionTier(id="t", name="T", roll_weight=2)
    assert "tiers" not in OptionTier(id="t", name="T").model_dump(exclude_defaults=True)
