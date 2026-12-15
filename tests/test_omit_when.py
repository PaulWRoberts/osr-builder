"""``OmitWhen`` leaves chosen keys out of every ordinary dump, so stored and
golden shapes stay as they were (rollback-safe), and keeps every key under
``full_dump`` (or ``context=FULL_DUMP`` on Pydantic 2.7+), for merges and diffs where a missing key would read as
"no change" (review M1)."""
import json

from aose.models import CharacterSpec, ClassEntry, RuleSet
import pydantic
import pytest

from aose.models.omit import FULL_DUMP, OmitWhen, full_dump

# RuleSet's fields on main (``git show main:aose/models/ruleset.py``), before
# games and slot encumbrance. A new RuleSet field must be omitted from
# ordinary dumps at its default, or an older build can't read the ruleset.
MAIN_RULESET_KEYS = {
    'ac_system', 'secondary_skills', 'weapon_proficiency', 'non_proficient_attacks',
    'weapon_specialisation', 'multiclassing', 'reroll_1s_2s_hp_l1', 'advanced_hit_dice',
    'no_alignment_languages', 'deaths_door', 'resurrection_limits', 'subduing',
    'increasing_backstab_damage', 'fighter_combat_dominance', 'age_lifespan', 'training',
    'demihumans', 'lift_demihuman_restrictions', 'high_level_play', 'variable_weapon_damage',
    'advanced_spell_books', 'human_racial_abilities', 'optional_staves', 'two_weapon_fighting',
    'individual_initiative', 'combat_talents', 'cantrips', 'read_magic_cantrip',
    'cults_carcass_crawler_4', 'cults_carcass_crawler_6', 'cults_demonic_grimoire',
    'weaker_materials', 'dominant_material', 'enhanced_materials', 'energy_weapons',
    'energy_weapon_availability', 'energy_guns_for_clerics', 'set_to_stun',
    'black_powder_firearms', 'firearms_for_clerics', 'firearm_armour_penetration',
    'encumbrance', 'core_content', 'content_sources',
}


def _dumps(model, **kwargs):
    return (model.model_dump(**kwargs), model.model_dump(mode="json", **kwargs),
            json.loads(model.model_dump_json(**kwargs)))


def test_ordinary_ruleset_dumps_keep_mains_key_set():
    for rules in (RuleSet(), RuleSet(encumbrance="detailed")):
        for dumped in _dumps(rules):
            assert set(dumped) == MAIN_RULESET_KEYS


def test_a_full_dump_keeps_every_ruleset_field():
    for rules in (RuleSet(), RuleSet(encumbrance="slots")):
        for dumped in (full_dump(rules), full_dump(rules, mode="json")):
            assert set(dumped) == set(RuleSet.model_fields)
            assert set(RuleSet.omit_when) <= set(dumped)
        assert RuleSet.model_validate(full_dump(rules)) == rules
        assert set(rules.model_dump()) == MAIN_RULESET_KEYS      # the switch resets after


def test_the_full_flag_reaches_nested_models():
    spec = CharacterSpec(name="Ada", race_id="human", alignment="neutral",
                         abilities={a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
                         classes=[ClassEntry(class_id="fighter", hp_rolls=[8])])
    assert "game" not in spec.model_dump()["ruleset"]
    assert full_dump(spec)["ruleset"]["game"] == "ose"
    assert full_dump(spec, mode="json")["ruleset"]["slot_str_modifier"] is False


class _Probe(OmitWhen):
    omit_when = {"a": None, "b": False}
    a: int | None = None
    b: bool = False
    c: int = 0


def test_omit_when_drops_only_its_keys_at_their_values():
    assert _Probe().model_dump() == {"c": 0}
    assert _Probe(a=1, b=True).model_dump() == {"a": 1, "b": True, "c": 0}
    assert full_dump(_Probe()) == {"a": None, "b": False, "c": 0}


_PYDANTIC = tuple(int(x) for x in pydantic.VERSION.split(".")[:2])


@pytest.mark.skipif(_PYDANTIC < (2, 7), reason="model_dump(context=...) needs Pydantic 2.7")
def test_the_context_alias_matches_full_dump():
    assert _Probe().model_dump(context=FULL_DUMP) == full_dump(_Probe())
    assert _Probe().model_dump(context={"other": 1}) == {"c": 0}
    assert RuleSet().model_dump(mode="json", context=FULL_DUMP) == full_dump(RuleSet(), mode="json")
