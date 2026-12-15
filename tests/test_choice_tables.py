"""Shared choice tables (``data/<game>/choice_tables/``): option tables several
kindreds and classes draw from without repeats (Dolmenwood's glamours, runes
and knacks). Exercised on the fixture pack's ``fx_charms``."""
import random
import shutil

import pytest
import yaml

from aose.data.loader import GameData
from aose.engine.feature_choices import ChoiceError, roll_choice, taken_options, validate_choice
from aose.models import ChoiceTable, FeatureChoice
from tests.twin import FIXTURE_PACK


@pytest.fixture(scope="module")
def fx():
    return GameData.load(FIXTURE_PACK)


@pytest.fixture
def tmp_fixture_pack(tmp_path):
    pack = tmp_path / "pack"
    shutil.copytree(FIXTURE_PACK, pack)
    return pack


def test_options_from_fills_both_groups(fx):
    table = [o.id for o in fx.choice_tables["fx_charms"].options]
    assert table == ["fx_glow", "fx_wisp", "fx_ember", "fx_chime", "fx_hum"]
    assert [o.id for o in fx.races["fx_fey"].feature_choices[0].options] == table
    assert [o.id for o in fx.classes["fx_charmer"].feature_choices[0].options] == table


def test_option_uses_default(fx):
    """An option without daily_uses takes the table's option_uses; fx_wisp keeps its own."""
    uses = {o.id: o.daily_uses.per_day for o in fx.classes["fx_charmer"].feature_choices[0].options}
    assert uses == {"fx_glow": 2, "fx_wisp": 1, "fx_ember": 2, "fx_chime": 2, "fx_hum": 2}
    assert fx.choice_tables["fx_charms"].options[0].daily_uses is None   # the table itself is untouched


def test_a_filled_group_round_trips(fx):
    g = fx.races["fx_fey"].feature_choices[0]
    assert FeatureChoice.model_validate(g.model_dump()) == g


def test_a_group_needs_options_or_a_table():
    with pytest.raises(ValueError, match="options or options_from"):
        FeatureChoice(id="g", name="G")


def test_the_default_game_data_has_no_tables():
    assert GameData().choice_tables == {}


def test_rolls_skip_options_taken_from_the_same_table(fx):
    fey, charmer = fx.races["fx_fey"], fx.classes["fx_charmer"]
    sel = {"fx_fey_charm": ["fx_glow"]}
    g = charmer.feature_choices[0]
    taken = taken_options(g, [fey, charmer], sel)
    assert taken == {"fx_glow"}
    assert all("fx_glow" not in roll_choice(g, random.Random(s), pick=1, taken=taken) for s in range(50))
    # distinct, except fx_ember, which is repeatable (two picks, two uses)
    for seed in range(20):
        got = roll_choice(g, random.Random(seed), pick=3, taken=taken)
        rest = [o for o in got if o != "fx_ember"]
        assert len(got) == 3 and len(set(rest)) == len(rest) and "fx_glow" not in got


def test_a_group_without_a_table_only_counts_itself(fx):
    g = FeatureChoice(id="solo", name="Solo", options=[{"id": "fx_glow", "name": "Glow"},
                                                        {"id": "x", "name": "X"}])
    assert taken_options(g, [fx.races["fx_fey"]], {"fx_fey_charm": ["fx_glow"], "solo": ["x"]}) == {"x"}


def test_an_exhausted_table_refuses_to_roll(fx):
    g = fx.classes["fx_charmer"].feature_choices[0]
    with pytest.raises(ChoiceError, match="No Charms left to roll"):
        roll_choice(g, pick=1, taken={o.id for o in g.options})
    with pytest.raises(ChoiceError, match="left to roll"):
        roll_choice(g, pick=3, taken={"fx_glow", "fx_wisp", "fx_ember"})


def test_validate_choice_rejects_a_taken_option(fx):
    g = fx.classes["fx_charmer"].feature_choices[0]
    with pytest.raises(ChoiceError, match="taken"):
        validate_choice(g, ["fx_glow"], pick=1, taken={"fx_glow"})
    validate_choice(g, ["fx_wisp"], pick=1, taken={"fx_glow"})


def _edit(path, change):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


@pytest.mark.parametrize("bad, message", [
    ("unknown table", "unknown choice table 'fx_nope'"),
    ("options and options_from", "group 'fx_fey_charm': options and options_from"),
    ("duplicate option id", "duplicate option id"),
    ("option id clashes with a feature id", "equal a race or class feature id"),
])
def test_loader_rejects_bad_tables(tmp_fixture_pack, bad, message):
    fey = tmp_fixture_pack / "races" / "fx_fey.yaml"
    table = tmp_fixture_pack / "choice_tables" / "fx_charms.yaml"
    if bad == "unknown table":
        _edit(fey, lambda d: d["feature_choices"][0].update(options_from="fx_nope"))
    elif bad == "options and options_from":
        _edit(fey, lambda d: d["feature_choices"][0].update(options=[{"id": "fx_x", "name": "X"}]))
    elif bad == "duplicate option id":
        _edit(table, lambda d: d["options"].append({"id": "fx_glow", "name": "Glow again"}))
    else:
        _edit(table, lambda d: d["options"].append({"id": "fx_keen_ears", "name": "Clash"}))
    with pytest.raises(ValueError, match=message):
        GameData.load(tmp_fixture_pack)


def test_validate_import_knows_choice_tables(tmp_path):
    import tools.validate_import as vi
    assert vi._MODEL["choice-table"] is ChoiceTable
    assert vi.validate_file(FIXTURE_PACK / "choice_tables" / "fx_charms.yaml", "choice-table") == []
    bad = tmp_path / "bad.yaml"
    bad.write_text("id: t\nname: T\noptions: []\n", encoding="utf-8")
    assert vi.validate_file(bad, "choice-table")


def test_validate_import_finds_duplicate_table_ids(tmp_path):
    import tools.validate_import as vi
    (tmp_path / "choice_tables").mkdir()
    for name in ("a.yaml", "b.yaml"):
        (tmp_path / "choice_tables" / name).write_text(
            "id: t\nname: T\noptions: [{id: o, name: O}]\n", encoding="utf-8")
    assert any("duplicate id 't' in choice_tables/" in e for e in vi.all_duplicate_ids(tmp_path))
