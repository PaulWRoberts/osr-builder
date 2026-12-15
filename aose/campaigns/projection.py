"""Explicit game-state allowlist for every campaign sheet renderer.

Do not derive this from model fields: newly introduced owner data must receive
a privacy decision before it can appear on a campaign page.
"""
from copy import deepcopy

from aose.models import CharacterSpec


CHARACTER_FIELDS = (
    'name', 'abilities', 'race_id', 'alignment', 'carrying_treasure',
    'damage_taken', 'pending_level_up', 'pending_level_up_dice', 'pending_rest_heal',
    'temp_ability_modifiers', 'secondary_skills', 'other_possessions',
    'languages', 'weapon_proficiencies', 'weapon_specialisations',
    'feature_choices', 'choice_params', 'expertise_points', 'innate_uses', 'grant_rolls', 'race_method',
    'death_state', 'damage_before_death', 'weakened', 'revive_turns', 'resurrections',
    'ability_losses', 'turning',
    'subdual_taken', 'age', 'lifespan', 'cult', 'active_states', 'state_hp', 'active_effects',
    # A monster retainer's stat block, rolled HP and XP (a townsfolk or a
    # normal human): game state, and without it the spec doesn't validate.
    'monster',
)
RULE_FIELDS = (
    'game', 'ac_system', 'secondary_skills', 'weapon_proficiency', 'non_proficient_attacks',
    'weapon_specialisation', 'multiclassing', 'advanced_hit_dice', 'no_alignment_languages',
    'reroll_1s_2s_hp_l1', 'deaths_door', 'resurrection_limits', 'subduing', 'increasing_backstab_damage', 'fighter_combat_dominance', 'limits_on_turning_undead', 'age_lifespan', 'training', 'demihumans', 'lift_demihuman_restrictions', 'high_level_play',
    'variable_weapon_damage', 'advanced_spell_books', 'human_racial_abilities',
    'optional_staves', 'two_weapon_fighting', 'disallowed_gear',
    'simple_spell_books',
    'individual_initiative', 'combat_talents', 'd6_thief_skills', 'skill_expertise', 'cantrips', 'read_magic_cantrip',
    'cults_carcass_crawler_4', 'cults_carcass_crawler_6', 'cults_demonic_grimoire',
    'weaker_materials', 'dominant_material', 'enhanced_materials',
    'energy_weapons', 'energy_weapon_availability', 'energy_guns_for_clerics', 'set_to_stun',
    'quick_equipment', 'buy_equipment',
    'black_powder_firearms', 'firearms_for_clerics', 'firearm_armour_penetration',
    'encumbrance', 'slot_str_modifier', 'bx_rules_only', 'core_content', 'content_sources',
)
LIST_FIELDS = {
    'classes': ('class_id', 'level', 'xp', 'hp_rolls', 'spellbook', 'powers_used', 'training',
                'study_failed'),
    'coins': ('denom', 'count'),
    'items': ('instance_id', 'catalog_id', 'enchantment_id', 'count', 'equip',
              'tailored', 'loaded_ammo_id', 'charges_max', 'charges_remaining',
              'identified', 'appearance', 'material_id', 'condition'),
    'magic_items': ('instance_id', 'catalog_id', 'equipped', 'charges_max', 'charges_remaining',
                    'identified', 'appearance'),
    'containers': ('instance_id', 'catalog_id'),
    # A bonded companion's grant, own stat block and owner hit points (bonds.py).
    'animals': ('instance_id', 'catalog_id', 'name', 'hp_damage', 'armor_id', 'hitched_to',
                'bond', 'stats', 'owner_hp'),
    'vehicles': ('instance_id', 'catalog_id', 'name', 'hull_max', 'hull_damage',
                 'weapons', 'sections'),
    'spell_sources': ('instance_id', 'kind', 'caster_type', 'name', 'author', 'catalog_id',
                      'language', 'unlocked'),
    'gems': ('instance_id', 'value', 'count', 'label'),
    # Strongholds: never the owner's notes or site note (private, like
    # character notes); lines are copied whole below.
    'strongholds': ('instance_id', 'name', 'site', 'status', 'interior', 'in_favour',
                    'engineers_waived', 'approval', 'construction'),
    'jewellery': ('instance_id', 'value', 'damaged', 'label'),
    # Hired specialists: never the owner's notes.
    'specialists': ('instance_id', 'specialist_id', 'count', 'name', 'wage_gp', 'speciality',
                    'works_under', 'project', 'months_paid', 'paid_gp'),
    # A player's own spells (3r): never the referee's note, which is for the
    # owner's sheet.
    'custom_spells': ('id', 'class_id', 'name', 'level', 'range', 'duration', 'description',
                      'reversible', 'reverse_name', 'fail_at_or_below', 'status',
                      'approved_by'),
    'research': ('id', 'kind', 'class_id', 'spell_ids', 'weeks', 'weeks_done', 'gp',
                 'gp_paid', 'die', 'fail_at_or_below', 'book_name', 'language', 'outcome',
                 'roll'),
}


def _select(value, fields):
    return {key: deepcopy(value[key]) for key in fields if key in value}


def _character(value):
    result = _select(value, CHARACTER_FIELDS)
    result['ruleset'] = _select(value.get('ruleset', {}), RULE_FIELDS)
    for key, fields in LIST_FIELDS.items():
        result[key] = []
        for entry in value.get(key, []):
            row = _select(entry, fields)
            if 'location' in entry:
                row['location'] = _select(entry['location'], ('kind', 'id'))
            if key in ('items', 'magic_items'):
                row['extra_modifiers'] = [
                    _select(modifier, ('target', 'op', 'value', 'condition', 'source'))
                    for modifier in entry.get('extra_modifiers', [])
                ]
            if key == 'classes':
                row['slots'] = [_select(slot, ('level', 'spell_id', 'reversed', 'spent'))
                                for slot in entry.get('slots', [])]
            if key == 'strongholds':
                row['lines'] = [deepcopy(line) for line in entry.get('lines', [])]
            if key == 'spell_sources':
                row['entries'] = [_select(spell, ('spell_id', 'reversed', 'copy_failed'))
                                  for spell in entry.get('entries', [])]
            result[key].append(row)
    result['retainers'] = [
        {**_select(retainer, ('id', 'loyalty', 'wage_gp', 'wage_cp', 'share', 'days_paid',
                              'wages_paid_gp', 'wages_paid_cp', 'shares_paid_cp')),
         'spec': _character(retainer['spec'])}
        for retainer in value.get('retainers', [])
    ]
    return result


def campaign_spec(spec: CharacterSpec) -> CharacterSpec:
    """Return an independent, validated game-only character, including NPCs."""
    return CharacterSpec.model_validate(_character(spec.model_dump(mode='json')))


project_character = campaign_spec
