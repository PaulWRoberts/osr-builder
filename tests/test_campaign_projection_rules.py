"""Every ruleset setting reaches campaign sheets.

The campaign projection copies only allow-listed fields, and a ruleset field
left off ``RULE_FIELDS`` silently reverts to its default on the GM's and shared
views. Rule settings hold nothing private, so they must all be listed."""
from aose.campaigns.projection import RULE_FIELDS, campaign_spec
from aose.models import CharacterSpec, ClassEntry, RuleSet


def test_rule_fields_cover_every_ruleset_field():
    assert set(RULE_FIELDS) == set(RuleSet.model_fields)


def test_projection_keeps_a_non_default_value_for_every_rule():
    on = {name: True for name, field in RuleSet.model_fields.items() if field.annotation is bool}
    rules = RuleSet(**on, ac_system="ascending", demihumans="both", encumbrance="none",
                    core_content="bx", content_sources=["carcass_crawler_1"])
    spec = CharacterSpec(name="Ada", race_id="human", alignment="neutral", race_method="race_and_class",
                         abilities={s: 12 for s in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                         classes=[ClassEntry(class_id="fighter", hp_rolls=[6])], ruleset=rules)
    assert campaign_spec(spec).ruleset == rules


def test_rule_fields_include_game():
    assert "game" in RULE_FIELDS


def test_projection_keeps_a_monster_retainers_stat_block():
    """A normal-human retainer is a monster, not a class: its ``monster`` block
    (stat block id, rolled HP, XP; nothing private) must survive, or the
    projected spec has neither classes nor a monster and fails to validate."""
    from aose.models import Retainer
    from aose.models.character import MonsterEntry
    abilities = {s: 10 for s in ("STR", "INT", "WIS", "DEX", "CON", "CHA")}
    boy = CharacterSpec(name="Boy", race_id="human", alignment="neutral", abilities=abilities,
                        monster=MonsterEntry(monster_id="normal_human", hp_roll=3, xp=7))
    spec = CharacterSpec(name="Ada", race_id="human", alignment="neutral", abilities=abilities,
                         classes=[ClassEntry(class_id="fighter", hp_rolls=[6])],
                         retainers=[Retainer(id="r1", spec=boy, loyalty=7)])
    assert set(MonsterEntry.model_fields) == {"monster_id", "hp_roll", "xp"}
    [retainer] = campaign_spec(spec).retainers
    assert retainer.spec.monster == boy.monster and retainer.spec.classes == []
