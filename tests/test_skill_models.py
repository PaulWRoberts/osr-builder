import pytest
from pydantic import ValidationError

from aose.data.loader import GameData, _validate_skills
from aose.models import CharClass, ClassSkills, GameProfile, SkillRules
from aose.paths import game_dir

CLS = {"id": "t", "name": "T", "prime_requisites": ["DEX"], "hit_die": "1d4",
       "weapons_allowed": "all", "armor_allowed": [], "shields_allowed": False}
TWO = [{"id": "climb", "name": "Climb"}, {"id": "listen", "name": "Listen"}]
POINTS = {"start": 4, "per_level": 2, "floor": 2}


def test_ose_profile_spells_out_the_defaults():
    rules = GameData.load(game_dir("ose")).game.skills
    assert (rules.base_target, rules.floor, rules.display) == (6, 2, "chance")
    # PB p228-229: everyone listens and searches at 1-in-6; the rest are granted
    assert [s.id for s in rules.general if not s.granted] == [
        "hear_noise", "find_secret_doors", "find_room_traps"]


def test_payload_carries_the_skill_block():
    assert GameProfile().payload()["skills"] == {"display": "chance", "general": []}
    rules = SkillRules(general=TWO, display="target")
    assert rules.payload() == {"display": "target", "general": TWO}


def test_profile_floor_cannot_pass_the_base():
    with pytest.raises(ValidationError):
        SkillRules(base_target=4, floor=5)


def test_class_block_needs_a_table_or_expertise():
    with pytest.raises(ValidationError, match="targets or expertise"):
        ClassSkills(skills=TWO)


def test_table_rows_name_every_skill_and_start_at_level_1():
    with pytest.raises(ValidationError, match="listen"):
        ClassSkills(skills=TWO, targets={1: {"climb": 5}})
    with pytest.raises(ValidationError, match="level 1"):
        ClassSkills(skills=TWO, targets={2: {"climb": 5, "listen": 5}})
    assert ClassSkills(skills=TWO, expertise=POINTS).targets == {}


def test_block_rules_must_be_rule_flags():
    with pytest.raises(ValidationError, match="no_such_rule"):
        CharClass(**CLS, skills={"requires_rule": "no_such_rule", "skills": TWO, "expertise": POINTS})
    with pytest.raises(ValidationError, match="ac_system"):   # a choose-one field, not a flag
        CharClass(**CLS, skills={"skills": TWO,
                                 "expertise": {**POINTS, "requires_rule": "ac_system"}})
    ok = CharClass(**CLS, skills={"requires_rule": "d6_thief_skills", "skills": TWO, "expertise": POINTS})
    assert ok.skills.expertise.start == 4


def test_loader_checks_targets_against_the_profile():
    low = CharClass(**CLS, skills={"skills": TWO, "targets": {1: {"climb": 1, "listen": 6}}})
    with pytest.raises(ValueError, match="'t'"):
        _validate_skills({"t": low}, SkillRules())
    renamed = CharClass(**CLS, skills={"skills": [{"id": "listen", "name": "Hear"}],
                                       "targets": {1: {"listen": 5}}})
    with pytest.raises(ValueError, match="listen"):
        _validate_skills({"t": renamed}, SkillRules(general=[{"id": "listen", "name": "Listen"}]))
    _validate_skills({"t": renamed}, SkillRules())        # no clash: passes


def test_loader_refuses_one_skill_id_with_two_names_across_classes():  # 1c review M8
    a = CharClass(**CLS, skills={"skills": [{"id": "listen", "name": "Listen"}],
                                 "targets": {1: {"listen": 5}}})
    b = CharClass(**{**CLS, "id": "u"}, skills={"skills": [{"id": "listen", "name": "Hear"}],
                                                 "targets": {1: {"listen": 5}}})
    with pytest.raises(ValueError, match="listen"):
        _validate_skills({"t": a, "u": b}, SkillRules())
    _validate_skills({"t": a, "u": a.model_copy(update={"id": "u"})}, SkillRules())


def _granting(target, **extra):
    return {"id": "f", "name": "F", "text": "",
            "granted_modifiers": [{"target": target, "op": "set_max", "value": 5, **extra}]}


def test_loader_refuses_a_grant_to_an_unknown_skill():  # 1c review M8
    from aose.models import Race
    rules = SkillRules(general=[{"id": "listen", "name": "Listen"}])
    kin = lambda target: Race(id="k", name="K", features=[_granting(target)])  # noqa: E731
    with pytest.raises(ValueError, match="lisen"):
        _validate_skills({}, rules, races={"k": kin("skill:lisen")})
    cls = CharClass(**CLS, features=[_granting("skill:nope", condition="foraging")])
    with pytest.raises(ValueError, match="nope"):
        _validate_skills({"t": cls}, rules)
    _validate_skills({"t": CharClass(**CLS, features=[_granting("skill:listen")])}, rules,
                     races={"k": kin("skill:listen")})
    _validate_skills({}, rules, races={"k": kin("save:death")})     # not a skill target: not checked
