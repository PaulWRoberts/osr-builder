import json

import pytest
from pydantic import ValidationError

from aose.campaigns.projection import CHARACTER_FIELDS
from aose.models import CharacterSpec, ClassEntry, Retainer, RuleSet
from tests.twin import EXAMPLES_DIR

ABILS = {"STR": 10, "INT": 10, "WIS": 10, "DEX": 14, "CON": 10, "CHA": 10}


def _thief(**kw):
    return CharacterSpec(name="Nim", abilities=ABILS, race_id="human",
                         classes=[ClassEntry(class_id="thief", level=1)], alignment="neutral",
                         ruleset=RuleSet(d6_thief_skills=True), **kw)


def test_points_left_out_while_empty():
    assert "expertise_points" not in _thief().model_dump()
    assert "expertise_points" not in json.loads(_thief().model_dump_json())
    pc = _thief(retainers=[Retainer(id="r1", spec=_thief(), loyalty=7)])
    assert "expertise_points" not in json.loads(pc.model_dump_json())["retainers"][0]["spec"]


def test_points_round_trip():
    spec = _thief(expertise_points={"thief": {"open_locks": 2}})
    back = CharacterSpec.model_validate_json(spec.model_dump_json())
    assert back.expertise_points == {"thief": {"open_locks": 2}}


def test_zero_points_are_refused():
    with pytest.raises(ValidationError):
        _thief(expertise_points={"thief": {"open_locks": 0}})


def test_examples_load_and_dump_without_the_key():
    paths = sorted(EXAMPLES_DIR.glob("*.json"))
    assert paths
    for path in paths:
        spec = CharacterSpec.model_validate_json(path.read_text(encoding="utf-8"))
        assert "expertise_points" not in spec.model_dump(), path.name


def test_projection_carries_points():
    assert "expertise_points" in CHARACTER_FIELDS


def test_campaign_projection_keeps_points():
    from aose.campaigns.projection import campaign_spec
    spec = _thief(expertise_points={"thief": {"open_locks": 2}},
                  retainers=[Retainer(id="r1", spec=_thief(expertise_points={"thief": {"climb_sheer_surfaces": 1}}), loyalty=7)])
    projected = campaign_spec(spec)
    assert projected.expertise_points == {"thief": {"open_locks": 2}}
    assert projected.retainers[0].spec.expertise_points == {"thief": {"climb_sheer_surfaces": 1}}
