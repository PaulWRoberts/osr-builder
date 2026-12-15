"""The engine, the sheet and the adjust step read GameData.game, not constants."""
import dataclasses

import pytest

from aose.data.loader import GameData
from aose.engine.ability_mods import (
    AdjustmentError, _CHA_RETAINERS_LOYALTY, _CHA_RETAINERS_MAX, _DEX_INIT_VALUES,
    _fmt_init, ability_table_row, adjustable_abilities, validate_ability_adjustments,
)
from aose.engine.saves import wisdom_save_modifiers
from aose.models import Ability
from aose.models.game import AbilityColumn, Adjustment, GameProfile
from aose.sheet.view import build_sheet
from tests.golden_specs import DATA_DIR, golden_specs


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def _with_game(data, **update):
    return dataclasses.replace(data, game=data.game.model_copy(update=update))


def _spec(data):
    specs = golden_specs(data)
    spec = specs[sorted(specs)[0]]
    return spec


def test_save_labels_come_from_profile(data):
    saves = [s.model_copy(update={"label": "Doom"}) if s.key == "death" else s
             for s in data.game.saves]
    custom = _with_game(data, saves=saves)
    sheet = build_sheet(_spec(custom), custom)
    labels = {s.name: s.label for s in sheet.saves}
    assert labels["death"] == "Doom"
    assert labels["wands"] == "Magic Wands"


def test_magic_resistance_categories_come_from_profile(data):
    spec = _spec(data).model_copy(deep=True)
    spec.abilities[Ability.WIS] = 18
    res = data.game.magic_resistance.model_copy(
        update={"unconditional": ["spells"], "conditional": []})
    custom = _with_game(data, magic_resistance=res)
    mods = wisdom_save_modifiers(spec, custom)
    assert [m.target for m in mods] == ["save:spells"]
    assert len(wisdom_save_modifiers(spec, data)) == 4


def test_ability_row_uses_profile_columns():
    cols = [AbilityColumn(id="reactions", label="Reactions", bands={3: "−3", 18: "+3"})]
    assert ability_table_row(cols, 18) == [("Reactions", "+3")]


def test_adjust_raise_cap_from_profile(data):
    post = {"STR": 13, "INT": 13, "WIS": 13, "DEX": 12, "CON": 12, "CHA": 10}
    fighter = [data.classes["fighter"]]
    adj = {"STR": 1, "INT": -2}
    validate_ability_adjustments(post, fighter, adj, Adjustment())
    with pytest.raises(AdjustmentError):
        validate_ability_adjustments(post, fighter, adj, Adjustment(raise_cap=13))


def test_adjust_lowerable_from_profile(data):
    post = {"STR": 13, "INT": 13, "WIS": 13, "DEX": 12, "CON": 12, "CHA": 13}
    fighter = [data.classes["fighter"]]
    adj = {"STR": 1, "CHA": -2}
    with pytest.raises(AdjustmentError):
        validate_ability_adjustments(post, fighter, adj, Adjustment())
    rules = Adjustment(lowerable=[Ability.STR, Ability.INT, Ability.WIS, Ability.CHA])
    assert "CHA" in adjustable_abilities(fighter, rules)["lowerable"]
    validate_ability_adjustments(post, fighter, adj, rules)


def test_ose_profile_columns_match_numeric_tables():
    cols = {c.id: c.bands for col in GameProfile().ability_columns.values() for c in col}
    assert cols["initiative"] == {k: _fmt_init(v) for k, v in _DEX_INIT_VALUES.items()}
    assert cols["retainers_max"] == _CHA_RETAINERS_MAX
    assert cols["retainers_loyalty"] == _CHA_RETAINERS_LOYALTY


def test_adjust_context_follows_profile(data):
    from aose.web.wizard import _adjust_context
    draft = {"abilities": {"STR": 9, "INT": 9, "WIS": 9, "DEX": 9, "CON": 9, "CHA": 9},
             "class_id": "fighter", "ruleset": {}}
    custom = _with_game(data, adjustment=Adjustment(raise_cap=13, lowerable=[Ability.INT]))
    ctx = _adjust_context(draft, custom)
    assert ctx["raise_cap"] == 13
    assert ctx["lowerable"] == ["INT"]
    rows = {r["name"]: r for r in ctx["adjust_rows"]}
    assert max(o["final"] for o in rows["STR"]["raise_options"]) == 13
    assert all(r["lowerable"] == (name == "INT") for name, r in rows.items())
    assert _adjust_context(draft, data)["raise_cap"] == 18


def test_relabelled_open_doors_column_still_bumps(data):
    specs = golden_specs(data)
    key = next(k for k in sorted(specs) if k.startswith("gargantua-L5"))

    def str_cells(game_data):
        sheet = build_sheet(specs[key], game_data)
        return {c.label: c for c in next(a for a in sheet.abilities if a.ability == "STR").table}

    base = str_cells(data)["Open Doors"]
    assert base.note
    columns = {ab: [c.model_copy(update={"label": "Force Doors"}) if c.id == "open_doors" else c
                    for c in cols]
               for ab, cols in data.game.ability_columns.items()}
    cells = str_cells(_with_game(data, ability_columns=columns))
    assert "Open Doors" not in cells
    assert cells["Force Doors"].value == base.value
    assert cells["Force Doors"].note == base.note


def test_save_rows_follow_profile_order(data):
    reordered = list(reversed(data.game.saves))
    custom = _with_game(data, saves=reordered)
    sheet = build_sheet(_spec(custom), custom)
    assert [s.name for s in sheet.saves] == [s.key for s in reordered]
    assert [s.name for s in sheet.saves] != [s.key for s in data.game.saves]
