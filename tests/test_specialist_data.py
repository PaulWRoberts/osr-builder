"""Specialist types as data: loader checks, the rule and availability gates,
and campaign content admission of new hires."""
import shutil
from pathlib import Path

import pytest
import yaml

from aose.data.loader import GameData
from aose.engine import specialists as sp
from aose.models import CharacterSpec, ClassEntry, RuleSet

from aose.paths import game_dir

DATA_DIR = game_dir("ose")


@pytest.fixture(scope="module")
def data():
    return GameData.load(DATA_DIR)


def offered(data, **rules):
    s = CharacterSpec(name="L", abilities={k: 10 for k in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                      race_id="human", alignment="law", ruleset=RuleSet(**rules),
                      classes=[ClassEntry(class_id="fighter", hp_rolls=[8])])
    return {t.id for t in sp.available(s, data)}


GUNS = {"gunsmith", "assistant_gunsmith"}
TECHS = {"energy_weapon_technician", "energy_weapon_assistant_technician"}


def test_core_types_and_rule_gates(data):
    core = offered(data)
    assert len(core) == 13 and not (core & (GUNS | TECHS))
    # Gunsmiths come with the firearms rule, whatever Issue 1's content switch says.
    assert GUNS <= offered(data, black_powder_firearms=True)
    assert GUNS <= offered(data, black_powder_firearms=True, content_sources=["carcass_crawler_1"])
    assert not GUNS & offered(data, content_sources=["carcass_crawler_1"])
    # Technicians: energy weapons that can be manufactured (CC2 p26).
    assert TECHS <= offered(data, energy_weapons=True)
    assert TECHS <= offered(data, energy_weapons=True, energy_weapon_availability="exceptional")
    assert not TECHS & offered(data, energy_weapons=True, energy_weapon_availability="artefacts")
    assert not TECHS & offered(data, energy_weapon_availability="commonplace")
    # Core types count as B/X content.
    assert len(offered(data, core_content="bx")) == 13


def test_exceptional_availability_keeps_book_wages(data):
    s = CharacterSpec(name="L", abilities={k: 10 for k in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                      race_id="human", alignment="law",
                      ruleset=RuleSet(energy_weapons=True, energy_weapon_availability="exceptional"),
                      classes=[ClassEntry(class_id="fighter", hp_rolls=[8])])
    sp.hire(s, data, "energy_weapon_technician")
    assert sp.monthly_bill(s, data).total_gp == 150


def test_every_repair_by_names_a_specialist(data):
    named = {i.breakage.repair_by for i in data.items.values()
             if getattr(getattr(i, "breakage", None), "repair_by", None)}
    assert named == {"gunsmith"} and named <= set(data.specialists)


def _copy(tmp_path):
    root = tmp_path / "data"
    shutil.copytree(DATA_DIR, root)
    return root


def _rewrite(root, change):
    path = root / "specialists.yaml"
    entries = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(entries)
    path.write_text(yaml.safe_dump(entries), encoding="utf-8")


@pytest.mark.parametrize("change, message", [
    (lambda e: e[2]["output"]["boosts"][0]["needs"].update({"squire": 1}), "unknown specialist 'squire'"),
    (lambda e: e[0].update({"colour": "red"}), "Extra inputs"),
    (lambda e: e[-1].update({"available_when": {"tech_level": ["high"]}}), "not a RuleSet choice"),
    (lambda e: e[-1].update({"available_when": {"energy_weapon_availability": ["everywhere"]}}), "unknown values"),
    (lambda e: e[0].update({"source": "dragon_magazine"}), "unknown source"),
    (lambda e: e[0].update({"rule": "flying_carpets"}), "not a RuleSet flag"),
    (lambda e: e[5].pop("construction"), "no type has a construction block"),
])
def test_loader_refuses_bad_entries(tmp_path, change, message):
    root = _copy(tmp_path)
    _rewrite(root, change)
    with pytest.raises(Exception, match=message):
        GameData.load(root)


def test_a_new_supplement_type_is_data_only(tmp_path):
    root = _copy(tmp_path)
    _rewrite(root, lambda e: e.append({
        "id": "falconer", "name": "Falconer", "source": "carcass_crawler_3",
        "wage": {"gp": 40, "per": "month"}, "summary": "Keeps hawks.",
        "speciality": {"kind": "animal", "prompt": "Which bird?"},
        "capacity": {"label": "birds at a time", "count": 4}}))
    data = GameData.load(root)
    assert "falconer" not in offered(data)
    assert "falconer" in offered(data, content_sources=["carcass_crawler_3"])


def test_campaign_admission_refuses_a_hire_out_of_play(data):
    from aose.campaigns.content import CampaignContentError, _validate
    before = CharacterSpec(name="L", abilities={k: 10 for k in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                           race_id="human", alignment="law", ruleset=RuleSet(black_powder_firearms=True),
                           classes=[ClassEntry(class_id="fighter", hp_rolls=[8])])
    after = before.model_copy(deep=True)
    sp.hire(after, data, "gunsmith")
    campaign = RuleSet()                       # the campaign has no firearms
    with pytest.raises(CampaignContentError, match="Gunsmith"):
        _validate(before, after, campaign, data, campaign, set())
    _validate(before, after, RuleSet(black_powder_firearms=True), data,
              RuleSet(black_powder_firearms=True), set())
