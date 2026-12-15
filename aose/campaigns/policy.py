"""Apply campaign rules without invalidating an existing character's choices.

Exceptions belong to the server-managed campaign assignment. This module only
derives the effective RuleSet: it never edits a character, rerolls creation
values, or relaxes acquisition gates because an item is already owned.
"""
from __future__ import annotations

from collections import Counter

from aose.engine.items import catalog_item
from aose.data.loader import GameData
from aose.engine import spells
from aose.engine.equip import slot_item
from aose.engine.features import is_race_as_class, iter_reached
from aose.engine.proficiency import (allowed_weapon_ids, barred_instance_ids,
                                     equipment_profiles, keeps_disallowed_gear)
from aose.engine.sources import (
    class_allowed_for_race, class_level_cap, separate_race, source_enabled,
)
from aose.models import CharacterSpec, RuleSet, Weapon
from aose.models.ruleset import fixed_race_method

# Non-boolean rules an existing character can hold onto. Every other retained
# rule is a boolean flag kept at its previous value.
RETAINABLE_CHOICES = {"demihumans", "core_content"}


def _derive(spec: CharacterSpec, old_rules: RuleSet, new_rules: RuleSet, data: GameData):
    effective = new_rules.model_copy(deep=True)
    explanations: dict[str, list[str]] = {}

    def retain(field, reason, value=None):
        """Keep ``field`` for this character: its previous value, or ``value``."""
        if field not in RuleSet.model_fields:
            return
        previous = getattr(old_rules, field) if value is None else value
        if type(previous) is not bool and field not in RETAINABLE_CHOICES:
            return
        setattr(effective, field, previous)
        explanations.setdefault(field, []).append(reason)

    classes = [data.classes[e.class_id] for e in spec.classes if e.class_id in data.classes]
    race = data.races.get(spec.race_id)
    race_as_class = is_race_as_class(spec, data)
    # Lifted restrictions and human racial abilities only ever applied to a
    # character who chose race and class separately.
    separate = separate_race(spec)

    # The character's recorded method is its identity. A policy that fixes the
    # other method keeps "both" for it, which admits either kind.
    fixed = fixed_race_method(new_rules)
    if fixed is not None and fixed != spec.race_method:
        retain("demihumans", "The existing character was made with the other demihuman method.", value="both")

    if len(spec.classes) > 1 and old_rules.multiclassing and not new_rules.multiclassing:
        retain("multiclassing", "The character already has multiple classes.")
    if (separate and race is not None and old_rules.lift_demihuman_restrictions
            and not effective.lift_demihuman_restrictions):
        for entry in spec.classes:
            cap = class_level_cap(race, entry.class_id, effective)
            if not class_allowed_for_race(entry.class_id, race, effective) or (cap is not None and entry.level > cap):
                retain("lift_demihuman_restrictions", "An existing race/class choice or attained level exceeds the new racial restrictions.")
                break

    # The character's own class and race stay in play: their book stays on,
    # and a non-B/X core class or race keeps all core content.
    identity = [*classes, *([race] if race is not None else [])]
    missing = sorted({obj.source for obj in identity
                      if not source_enabled(obj, effective)})
    if missing:
        effective.content_sources = [*effective.content_sources, *missing]
        explanations["content_sources"] = ["Existing class and race sources remain available for their established abilities and progression."]
    if effective.core_content == "bx" and any(
            obj.is_core and not obj.bx for obj in identity):
        retain("core_content", "The existing character's class or race is not B/X content.", value="all")

    # A faith already taken stays in force: its book's cult rule
    # (CC4 p10, CC6 p10, DG p15), which brings the cults with it.
    from aose.engine.cults import active_cult
    from aose.models.cult import CULT_RULE_BY_SOURCE
    cult = active_cult(spec.model_copy(update={"ruleset": old_rules}), data)
    if cult is not None:
        field = CULT_RULE_BY_SOURCE[cult.source]
        reason = f"The character already worships {cult.name}."
        if not getattr(effective, field):
            retain(field, reason)

    if spec.secondary_skills and old_rules.secondary_skills and not effective.secondary_skills:
        retain("secondary_skills", "The character already has a selected secondary skill.")
    if (spec.weapon_proficiencies or spec.weapon_specialisations) and old_rules.weapon_proficiency and not effective.weapon_proficiency:
        retain("weapon_proficiency", "The character already has trained or specialised weapons.")
    if (spec.weapon_specialisations and old_rules.weapon_proficiency and old_rules.weapon_specialisation
            and not effective.weapon_specialisation):
        retain("weapon_specialisation", "The character already has a specialised weapon.")

    owners = [*classes, *([race] if race is not None and not race_as_class else [])]
    for owner in owners:
        for group in owner.feature_choices:
            chosen = {option.id: option for option in group.options if option.id in spec.feature_choices.get(group.id, [])}
            if not chosen:
                continue
            if group.requires_rule and getattr(old_rules, group.requires_rule, False) and not getattr(effective, group.requires_rule, False):
                retain(group.requires_rule, f"Already selected {group.name} choices require this rule.")
            for option in chosen.values():
                field = option.excluded_when_rule
                if field and not getattr(old_rules, field, False) and getattr(effective, field, False):
                    retain(field, f"The already selected {option.name} option conflicts with enabling this rule.")

    reached = [feature for feature, _, _ in iter_reached(spec, data)]
    for feature in reached:
        field = (feature.mechanical or {}).get("requires_rule")
        if field and getattr(old_rules, field, False) and not getattr(effective, field, False):
            retain(field, f"The already earned {feature.name} ability requires this rule.")
    if (separate and race is not None and not race_as_class and old_rules.human_racial_abilities
        and not effective.human_racial_abilities
        and (race.optional_ability_modifiers or any((f.mechanical or {}).get("optional_rule") for f in race.features))):
        retain("human_racial_abilities", "The character already received the race's optional abilities and creation benefits.")

    spell_ids = {sid for entry in spec.classes for sid in entry.spellbook}
    spell_ids.update(slot.spell_id for entry in spec.classes for slot in entry.slots if slot.spell_id)
    spell_ids.update(feature.spell_id for feature in reached if feature.spell_id)
    has_level_zero = (any(slot.level == 0 for entry in spec.classes for slot in entry.slots)
                      or any(sid in data.spells and data.spells[sid].level == 0 for sid in spell_ids))
    if old_rules.cantrips and not effective.cantrips and has_level_zero:
        retain("cantrips", "An existing known spell, prepared slot, or earned ability is a cantrip.")

    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is None or spells.caster_type_of(cls, data) != "arcane":
            continue
        known_before = {spell.id for spell in spells.known_spells(entry, cls, data, old_rules)}
        if (old_rules.read_magic_cantrip and spells.READ_MAGIC_CANTRIP_ID in known_before
            and (not effective.read_magic_cantrip or not effective.cantrips)):
            retain("read_magic_cantrip", "The character already knows the granted Read Magic cantrip.")
            retain("cantrips", "The character's granted Read Magic cantrip requires cantrips.")
        elif (not old_rules.read_magic_cantrip and effective.read_magic_cantrip and effective.cantrips
              and spells.DEMOTED_READ_MAGIC_IDS & (known_before | spell_ids)):
            retain("read_magic_cantrip", "The existing first-level Read Magic choice must remain known and prepared at its original level.")
        if (old_rules.advanced_spell_books and not effective.advanced_spell_books
                and data.game.spell_books.known_capped):
            cap = spells.memorizable_slots(entry, cls, data, effective)
            counts = Counter(data.spells[sid].level for sid in entry.spellbook if sid in data.spells
                             and not (effective.read_magic_cantrip and sid == spells.READ_MAGIC_CANTRIP_ID))
            if any(count > cap.get(level, 0) for level, count in counts.items()):
                retain("advanced_spell_books", "The existing spell book contains more known spells than the standard per-level limit.")

    if old_rules.two_weapon_fighting and not effective.two_weapon_fighting and isinstance(slot_item(spec, "off_hand", data), Weapon):
        retain("two_weapon_fighting", "The character already has a weapon equipped in the off hand.")
    if keeps_disallowed_gear(spec, old_rules, effective, data):
        retain("disallowed_gear", "The character is using gear its class or kindred can't "
               f"({data.game.disallowed_gear.page}).")
    used_weapons = [data.items[w] for w in
                    {*spec.weapon_proficiencies, *spec.weapon_specialisations}
                    if isinstance(data.items.get(w), Weapon)]
    for slot in ("main_hand", "off_hand"):
        item = slot_item(spec, slot, data)
        if isinstance(item, Weapon):
            used_weapons.append(item)
    for field, reason in _WEAPON_PERMISSIONS.items():
        if getattr(old_rules, field) and not getattr(effective, field):
            # This permission alone: with several turned off at once, a weapon
            # only another one allowed must not keep this one.
            previously_allowed = _allowance(
                spec, effective.model_copy(update={field: True}), data)
            newly_allowed = _allowance(spec, effective, data)
            if any(previously_allowed.allows(weapon) and not newly_allowed.allows(weapon)
                   for weapon in used_weapons):
                retain(field, reason)

    reasons = {field: " ".join(dict.fromkeys(explanations[field]))
               for field in RuleSet.model_fields if getattr(effective, field) != getattr(new_rules, field)
               and field in explanations}
    return effective, reasons


def derive_effective_rules(spec: CharacterSpec, old_rules: RuleSet, new_rules: RuleSet,
                           data: GameData) -> RuleSet:
    """Return referee rules plus the exceptions required by existing choices.

    ``old_rules`` is the character's previous effective rules, including earlier
    server-managed exceptions. Recomputing from the current character removes
    exceptions when their last affected choice has been removed.
    """
    return _derive(spec, old_rules, new_rules, data)[0]


def grandfather_reasons(spec: CharacterSpec, old_rules: RuleSet, new_rules: RuleSet,
                        data: GameData) -> dict[str, str]:
    """Human-readable explanations keyed by each effective RuleSet override."""
    return _derive(spec, old_rules, new_rules, data)[1]


def _allowance(spec: CharacterSpec, rules: RuleSet, data: GameData):
    """What ``spec`` may wield under ``rules``, judged as equipping judges it
    (``equipment_profiles``): its classes as its cult reshapes them, or a
    normal human's stat block. Never the bare classes."""
    under = spec.model_copy(update={"ruleset": rules})
    return allowed_weapon_ids(equipment_profiles(under, data), data, rules)


# Rules that widen what a class may wield; turning one off grandfathers the
# weapons already equipped or trained under it.
_WEAPON_PERMISSIONS = {
    "optional_staves": "An equipped or already trained weapon requires the optional class weapon permission.",
    "energy_guns_for_clerics": "An equipped or already trained energy gun relies on the clerics' energy gun permission.",
    "firearms_for_clerics": "An equipped or already trained firearm relies on the clerics' firearm permission.",
}


def grandfather_equipment_ids(spec: CharacterSpec, old_campaign_rules: RuleSet,
                              new_campaign_rules: RuleSet, previous_ids, data: GameData) -> list[str]:
    """Remember original instances whose optional wield permission was removed.

    Compare canonical policies, never a character's effective exception. Thus
    later purchases cannot acquire permission merely by surviving until the
    GM's next settings change.
    """
    all_specs = [spec, *(retainer.spec for retainer in spec.retainers)]
    owned = {item.instance_id for owner in all_specs for item in owner.items}
    allowed_ids = set(previous_ids) & owned
    for owner in all_specs:
        old_allowed = _allowance(owner, old_campaign_rules, data)
        new_allowed = _allowance(owner, new_campaign_rules, data)
        if any(getattr(old_campaign_rules, f) and not getattr(new_campaign_rules, f)
               for f in _WEAPON_PERMISSIONS):
            for instance in owner.items:
                weapon = catalog_item(instance, data)
                if not isinstance(weapon, Weapon):
                    continue
                if old_allowed.allows(weapon) and not new_allowed.allows(weapon):
                    allowed_ids.add(instance.instance_id)
        if old_campaign_rules.disallowed_gear and not new_campaign_rules.disallowed_gear:
            # Barred gear worn under the rule stays on (review I2).
            allowed_ids.update(barred_instance_ids(
                owner.model_copy(update={"ruleset": old_campaign_rules}), data))
        if old_campaign_rules.two_weapon_fighting and not new_campaign_rules.two_weapon_fighting:
            if isinstance(slot_item(owner, 'off_hand', data), Weapon):
                allowed_ids.update(item.instance_id for item in owner.items
                                   if item.equip in ('main_hand', 'off_hand'))
    return sorted(allowed_ids)
