"""Admission checks for campaign character creation and later acquisitions.

The current campaign policy controls new choices. Existing character state is
compared by ownership totals so moving or consuming grandfathered possessions
does not become a new acquisition. Display/casting compatibility rules and the
referee's canonical policy are deliberately separate inputs.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Collection

from aose.engine.items import effective_item
from aose.data.loader import GameData
from aose.engine import bonds, enchant, materials, research, spells
from aose.engine.custom_spells import is_custom, with_custom_spells
from aose.engine.cults import active_cult, cult_available
from aose.engine.features import is_race_as_class
from aose.engine.secondary_skills import selectable_names
from aose.engine.proficiency import (
    MAX_SPECIALISATIONS, allowed_weapon_ids, barred_instance_ids, equipment_profiles,
    specialisation_in_force,
)
from aose.engine.sources import (
    class_available, class_allowed_for_race, class_level_cap, class_open_to_race,
    class_spell_list_enabled, content_available, race_available, rule_allows, source_enabled,
)
from aose.models import CharacterSpec, RuleSet, Weapon
from aose.models.ruleset import fixed_race_method


class CampaignContentError(ValueError):
    """A new choice is unavailable under the referee's campaign policy."""


def _worlds(spec, path=()):
    yield path, spec
    for retainer in spec.retainers:
        yield from _worlds(retainer.spec, (*path, retainer.id))


def _facts(spec):
    facts = {key: Counter() for key in (
        "catalog", "enchantments", "materials", "documents", "document_entries", "classes", "races",
        "known", "choices", "proficiencies", "skills", "slots", "equipped", "specialists",
        "custom_approved", "research", "params", "bonds",
    )}
    if spec is None:
        return facts
    for path, world in _worlds(spec):
        facts["races"][path, world.race_id] += 1
        # A bonded companion (engine/bonds.py) is no catalog purchase: it is
        # checked against its grant instead (``bonds`` below).
        bought = [a for a in world.animals if a.bond is None]
        for animal in world.animals:
            if animal.bond is not None:
                facts["bonds"][path, animal.instance_id, animal.model_dump_json(
                    include={"catalog_id", "bond", "stats", "owner_hp"})] += 1
        for collection in (world.items, world.containers, world.magic_items, bought, world.vehicles):
            for item in collection:
                count = getattr(item, "count", 1)
                facts["catalog"][item.catalog_id] += count
                enchantment_id = getattr(item, "enchantment_id", None)
                if enchantment_id:
                    facts["enchantments"][item.catalog_id, enchantment_id] += count
                material_id = getattr(item, "material_id", None)
                if material_id:
                    facts["materials"][item.catalog_id, material_id] += count
                if getattr(item, "equip", None):
                    facts["equipped"][path, item.instance_id, item.catalog_id, enchantment_id, item.equip] += 1
        for animal in world.animals:
            if animal.armor_id:
                facts["catalog"][animal.armor_id] += 1
        for vehicle in world.vehicles:
            for weapon_id in vehicle.weapons:
                facts["catalog"][weapon_id] += 1
        for source in world.spell_sources:
            facts["documents"][source.kind, source.caster_type] += 1
            if source.catalog_id:  # a premade grimoire is gated like its catalog entry
                facts["catalog"][source.catalog_id] += 1
            for entry in source.entries:
                facts["document_entries"][source.kind, source.caster_type, entry.spell_id] += 1
        for entry in world.classes:
            facts["classes"][path, entry.class_id] += 1
            for spell_id in entry.spellbook:
                facts["known"][path, entry.class_id, spell_id] += 1
            for slot in entry.slots:
                if slot.spell_id:
                    facts["slots"][path, entry.class_id, slot.level, slot.spell_id] += 1
        for group_id, chosen in world.feature_choices.items():
            for option_id in chosen:
                facts["choices"][path, group_id, option_id] += 1
        # An option's text param, per pick ("{id}#{n}" from the second of a
        # repeatable option): its value case-folded, as the route compares it.
        for key, value in world.choice_params.items():
            facts["params"][path, key, value.casefold()] += 1
        for kind, values in (("trained", world.weapon_proficiencies), ("specialised", world.weapon_specialisations)):
            for weapon_id in values:
                facts["proficiencies"][path, kind, weapon_id] += 1
        for skill in world.secondary_skills:
            facts["skills"][path, skill] += 1
        for hired in world.specialists:
            facts["specialists"][hired.specialist_id] += hired.count
        # A player's own spell as a referee approved it: any new or changed
        # approval in an owner's save is a forgery (only the referee's
        # campaign operation writes one).
        for cs in world.custom_spells:
            if cs.status == "approved" and cs.approved_by:
                facts["custom_approved"][path, cs.model_dump_json()] += 1
        # A research project's fixed terms (weeks, gold and failure roll).
        for project in world.research:
            facts["research"][path, project.id, project.kind, project.class_id,
                              tuple(project.spell_ids), project.weeks, project.gp,
                              project.die, project.fail_at_or_below] += 1
    return facts


def campaign_acquisitions_changed(before: CharacterSpec, after: CharacterSpec) -> bool:
    """Whether catalog data is required to authorize this mutation.

    Location, note, charge, HP and removal-only changes are deliberately absent.
    Equipment changes count because optional wielding permissions may differ
    from the compatibility settings retained on an existing character.
    """
    previous, current = _facts(before), _facts(after)
    return any(current[key] - previous[key] for key in current)


def _catalog(catalog_id, rules, data):
    item = data.items.get(catalog_id)
    if item is None:
        raise CampaignContentError(f"Unknown item {catalog_id!r}.")
    if not content_available(item, rules):
        raise CampaignContentError(f"{item.name} is unavailable under campaign content rules.")
    return item


def _enchantment(base_id, enchantment_id, rules, data):
    base, entry = data.items.get(base_id), data.enchantments.get(enchantment_id)
    if base is None or entry is None or not enchant.is_compatible(base, entry):
        raise CampaignContentError("Choose a valid base item and compatible enchantment.")
    if not content_available(entry, rules):
        raise CampaignContentError("This enchantment is unavailable under campaign content rules.")


def _specialist(specialist_id, rules, data):
    from aose.engine.specialists import in_play
    kind = data.specialists.get(specialist_id)
    if kind is None:
        raise CampaignContentError(f"Unknown specialist {specialist_id!r}.")
    if not in_play(kind, rules):
        raise CampaignContentError(f"{kind.name}s are unavailable under campaign content rules.")


def _material(catalog_id, material_id, rules, data):
    base, material = data.items.get(catalog_id), data.materials.get(material_id)
    if base is None or material is None:
        raise CampaignContentError("Choose a valid base item and material.")
    if not (materials.enabled(material, rules) and materials.fits(base, material, rules)):
        raise CampaignContentError(f"{material.name} {base.name} is unavailable under campaign content rules.")


def _spell(spell_id, rules, data, *, caster_type=None, class_lists=None, choices=None):
    spell = data.spells.get(spell_id)
    if spell is None:
        raise CampaignContentError(f"Unknown spell {spell_id!r}.")
    # A spell bundled with an optional rule (the CC5 cantrips, a cult's spells)
    # comes with that rule, never with its book's content switch.
    if spell.cult is not None:
        from aose.engine.cults import cult_available
        in_play = spell.cult in data.cults and cult_available(data.cults[spell.cult], choices or rules)
    elif spell.rule is not None:
        in_play = getattr(choices or rules, spell.rule, False)
    else:
        in_play = source_enabled(spell, rules)
    if not in_play:
        raise CampaignContentError(f"{spell.name} is unavailable under campaign content rules.")
    enabled = [data.spell_lists[lid] for lid in spell.spell_lists if lid in data.spell_lists
               and (class_lists is None or lid in class_lists)
               and (caster_type is None or data.spell_lists[lid].caster_type == caster_type)
               and (class_spell_list_enabled(data.spell_lists[lid], rules) if class_lists is not None
                    else content_available(data.spell_lists[lid], rules))]
    if not enabled:
        raise CampaignContentError(f"{spell.name} has no available campaign spell list.")
    if spell.level == 0 and not (choices or rules).cantrips:
        raise CampaignContentError("The campaign does not allow acquiring new cantrips.")
    return spell


def _identity(world, path, rules, data, new_classes, new_race, creation, pc_method):
    # A new race or class choice is admitted only under the character's own
    # method. The PC's must be one the canonical policy allows ("both" or the
    # same fixed method). A retainer follows its PC, whose method is canonical
    # or grandfathered, so it must match the PC's.
    method = world.race_method
    fixed = fixed_race_method(rules)
    if path:
        allowed = method == pc_method
    else:
        allowed = fixed is None or fixed == method
    if (new_classes or new_race) and not allowed:
        raise CampaignContentError("The campaign does not allow this way of playing demihumans.")
    separate = method == "race_and_class"
    for entry in world.classes:
        if entry.class_id not in new_classes:
            continue
        cls = data.classes.get(entry.class_id)
        if cls is None or not class_available(cls, rules, method):
            raise CampaignContentError("This class is unavailable under campaign content rules.")
        race = data.races.get(world.race_id)
        if separate and race is not None:
            if not class_allowed_for_race(cls.id, race, rules):
                raise CampaignContentError("This race and class combination is unavailable under campaign rules.")
            cap = class_level_cap(race, cls.id, rules)
            if cap is not None and entry.level > cap:
                raise CampaignContentError("This class exceeds the campaign's racial level limit.")
        elif race is not None and not class_open_to_race(cls, race, rules, method, data.default_race_id):
            # Race-as-class: the race is the one the class gives (the one gate).
            raise CampaignContentError("This race and class combination is unavailable under campaign rules.")
    if new_classes and len(world.classes) > 1 and not (rules.multiclassing and separate):
        raise CampaignContentError("The campaign does not allow choosing multiple classes.")
    if new_race:
        race = data.races.get(world.race_id)
        if race is None:
            raise CampaignContentError("Choose a valid race.")
        # A demihuman class's racial identity is derived from the class, so its
        # linked Race is not gated as a separate pick.
        if separate and not race_available(race, rules):
            raise CampaignContentError("This race is unavailable under campaign content rules.")


def _choice(world, group_id, option_id, rules, data):
    owners = [data.classes[entry.class_id] for entry in world.classes if entry.class_id in data.classes]
    if not is_race_as_class(world, data) and world.race_id in data.races:
        owners.append(data.races[world.race_id])
    group = next((g for owner in owners for g in owner.feature_choices if g.id == group_id), None)
    option = next((o for o in group.options if o.id == option_id), None) if group else None
    if option is None:
        raise CampaignContentError("Choose a valid class or race feature option.")
    if group.requires_rule and not getattr(rules, group.requires_rule, False):
        raise CampaignContentError(f"The campaign does not allow new {group.name} choices.")
    if option.excluded_when_rule and getattr(rules, option.excluded_when_rule, False):
        raise CampaignContentError(f"{option.name} is unavailable under current campaign rules.")
    required = (option.mechanical or {}).get("requires_rule")
    if required and not getattr(rules, required, False):
        raise CampaignContentError(f"{option.name} requires a rule the campaign has disabled.")
    return option


def _choice_repeat(world, group_id, option_id, data):
    # A non-repeatable option is taken once across the groups sharing its
    # table (a kindred glamour and a class glamour, DPB p63) and within its
    # group; a repeatable one (a rune, p92) may come again.
    from aose.engine.feature_choices import taken_options
    from aose.engine.level_choices import choice_owners
    owners = choice_owners(world, data)
    group = next((g for owner in owners for g in owner.feature_choices if g.id == group_id), None)
    option = next((o for o in group.options if o.id == option_id), None) if group else None
    if option is None or option.repeatable:
        return
    others = {k: v for k, v in world.feature_choices.items() if k != group_id}
    if (option_id in taken_options(group, owners, others)
            or world.feature_choices.get(group_id, []).count(option_id) > 1):
        raise CampaignContentError(f"{option.name} is already taken.")


def _choice_param(world, key, data):
    # A pick's text param (a Slayer's foe, DPB p64) needs its pick: the option
    # (the key before "#") held at least n times in one group. It isn't blank
    # and no other pick of the option holds the same text, case ignored.
    from aose.engine.features import option_param, param_key
    from aose.engine.level_choices import choice_owners
    option_id, _, occurrence = key.partition("#")
    n = int(occurrence) if occurrence.isdigit() else 1
    held = [(o, world.feature_choices.get(g.id, []).count(option_id))
            for owner in choice_owners(world, data) for g in owner.feature_choices
            for o in g.options if o.id == option_id]
    option, count = max(held, key=lambda h: h[1], default=(None, 0))
    if option is not None and option.param is not None and option.param.kind != "text":
        return  # a weapon is kept in weapon_specialisations, checked there
    value = world.choice_params[key].strip().casefold()
    if (option is None or option.param is None or key != param_key(option_id, n)
            or not 1 <= n <= count or not value):
        raise CampaignContentError("Choose a valid class or race feature option.")
    for k in range(1, count + 1):
        if k != n and (option_param(world, option_id, k) or "").strip().casefold() == value:
            raise CampaignContentError(f"{option.name}: already taken for {world.choice_params[key]}.")


def _choice_text(world, group_id, option, added):
    # A newly taken pick whose option asks for text (a Slayer's foe) comes
    # with it, so a lost foe can't slip in silently. Only the new picks (the
    # last ``added`` occurrences) are checked: one already held without its
    # text is kept.
    from aose.engine.features import option_param
    if option.param is None or option.param.kind != "text":
        return
    count = world.feature_choices.get(group_id, []).count(option.id)
    for n in range(max(1, count - added + 1), count + 1):
        if not (option_param(world, option.id, n) or "").strip():
            raise CampaignContentError(f"{option.name}: choose {option.param.label}.")


def _grant_rolls(world, previous, data, modifier=None):
    # A new or changed grant-roll total must be one the dice, the Level bonus
    # and the referee's modifier can make, at a Level the class has reached.
    # ``modifier`` set (Strict Mode): exactly that modifier, not -2 to +2.
    from aose.engine.grant_rolls import total_range
    before = previous.grant_rolls if previous is not None else {}
    rolls = {gr.id: (gr, entry.level) for entry in world.classes
             if (cls := data.classes.get(entry.class_id)) for gr in cls.grant_rolls}
    for roll_id, totals in world.grant_rolls.items():
        for level, total in totals.items():
            if before.get(roll_id, {}).get(level) == total:
                continue
            gr, class_level = rolls.get(roll_id, (None, 0))
            if gr is None or not gr.from_level <= level <= class_level:
                raise CampaignContentError("This grant roll is for a Level the class hasn't reached.")
            lo, hi = total_range(gr, level, modifier)
            if not lo <= total <= hi:
                raise CampaignContentError(f"A {gr.name} total of {total} is not a grant roll the dice can make.")


def _talent_specialisation(world, rules, data):
    for group_id, selected in world.feature_choices.items():
        for option_id in selected:
            try:
                option = _choice(world, group_id, option_id, rules, data)
            except CampaignContentError:
                continue
            if option.param is not None and option.param.kind == "weapon":
                return True
    return False




def _kindred_background(world, skill, data) -> bool:
    """Whether ``skill`` is on the character's kindred background table (DPB
    p19), which needs no Secondary Skills rule."""
    race = data.races.get(world.race_id)
    table = race.backgrounds if race is not None else None
    return table is not None and skill in selectable_names(table.entries)


def _approved_own_spell(world, spell_id) -> bool:
    cs = next((c for c in world.custom_spells if c.id == spell_id), None)
    return cs is not None and cs.status == "approved" and bool(cs.approved_by)


def _validate(before, after, rules, data, canonical, grandfathered_items, creation=False,
              grant_roll_modifier=None):
    # The character's own spells join the game data for this check, so its
    # learned ones have a level and a name like any other spell.
    data = with_custom_spells(data, after)
    old, new = _facts(before), _facts(after)
    additions = {key: new[key] - old[key] for key in new}
    worlds = dict(_worlds(after))
    previous_worlds = dict(_worlds(before)) if before is not None else {}
    for path, world in worlds.items():
        if path != () and (world.custom_spells or world.research):
            raise CampaignContentError("A retainer doesn't research spells.")
    if additions["custom_approved"]:
        raise CampaignContentError("Only the referee can approve a new spell.")
    for path, project_id, *_terms in additions["research"]:
        project = next(p for p in worlds[path].research if p.id == project_id)
        try:
            expected = research.expected_terms(project, worlds[path], data)
        except (ValueError, KeyError) as e:
            raise CampaignContentError(str(e)) from e
        if expected != (project.weeks, project.gp, project.die, project.fail_at_or_below):
            raise CampaignContentError("A research project's time, cost and failure chance are the rules'.")
    for catalog_id in additions["catalog"]:
        _catalog(catalog_id, canonical, data)
    for path, instance_id, _blob in additions["bonds"]:
        world = worlds[path]
        animal = next(a for a in world.animals if a.instance_id == instance_id)
        if path != ():
            raise CampaignContentError("A retainer keeps no companions of its own.")
        why = bonds.check_bonded(world.model_copy(update={"ruleset": canonical}), data, animal)
        if why:
            raise CampaignContentError(why)
    for base_id, enchantment_id in additions["enchantments"]:
        _enchantment(base_id, enchantment_id, canonical, data)
    for base_id, material_id in additions["materials"]:
        _material(base_id, material_id, canonical, data)
    for _, caster_type, spell_id in additions["document_entries"]:
        if is_custom(spell_id):
            # A researched own spell written into a book (A74): admitted only
            # as the referee approved it on the player character.
            if not _approved_own_spell(worlds[()], spell_id):
                raise CampaignContentError(
                    "A new spell needs the referee's approval before it is learned.")
            continue
        _spell(spell_id, canonical, data, caster_type=caster_type)
    for specialist_id in additions["specialists"]:
        _specialist(specialist_id, canonical, data)
    # A newly taken faith needs its cult rule in the campaign (CC4/CC6/DG);
    # one already held is kept under the grandfathered rules.
    for path, world in worlds.items():
        previous = previous_worlds.get(path)
        if world.cult and (previous is None or previous.cult != world.cult):
            cult = data.cults.get(world.cult)
            if cult is None or not cult_available(cult, canonical, data):
                raise CampaignContentError("The campaign does not allow joining that cult.")
    pc_method = after.race_method
    for path, world in worlds.items():
        new_classes = {class_id for owner, class_id in additions["classes"] if owner == path}
        _identity(world, path, canonical, data, new_classes, (path, world.race_id) in additions["races"],
                  creation, pc_method)
    for path, class_id, spell_id in additions["known"]:
        cls = data.classes.get(class_id)
        if cls is None:
            raise CampaignContentError("Choose a valid casting class.")
        if is_custom(spell_id):
            # A player's own spell is on no list: it is admitted only as the
            # referee approved it, for this class, on the player character.
            cs = next((c for c in worlds[path].custom_spells if c.id == spell_id), None)
            if (path != () or cs is None or cs.class_id != class_id
                    or cs.status != "approved" or not cs.approved_by):
                raise CampaignContentError(
                    "A new spell needs the referee's approval before it is learned.")
            continue
        _spell(spell_id, rules, data, class_lists=set(cls.spell_lists), choices=canonical)
    if (additions["known"] and not canonical.advanced_spell_books
            and data.game.spell_books.known_capped):
        for path, world in worlds.items():
            previous = previous_worlds.get(path)
            for entry in world.classes:
                cls = data.classes.get(entry.class_id)
                if cls is None or spells.caster_type_of(cls, data) != "arcane":
                    continue
                old_entry = next((e for e in previous.classes if e.class_id == entry.class_id), None) if previous else None
                def book_counts(ids):
                    return Counter(data.spells[sid].level for sid in ids if sid in data.spells
                                   and not (canonical.cantrips and canonical.read_magic_cantrip and sid == spells.READ_MAGIC_CANTRIP_ID))
                old_counts = book_counts(old_entry.spellbook if old_entry else [])
                counts = book_counts(entry.spellbook)
                caps = spells.memorizable_slots(entry, cls, data, canonical)
                if any(count > max(old_counts[level], caps.get(level, 0)) for level, count in counts.items()):
                    raise CampaignContentError("New spells exceed the campaign's standard spell-book limit; existing known spells are retained.")
    for path, group_id, option_id in additions["choices"]:
        _choice(worlds[path], group_id, option_id, canonical, data)
        _choice_repeat(worlds[path], group_id, option_id, data)
    for path, key, _value in additions["params"]:
        _choice_param(worlds[path], key, data)
    for (path, group_id, option_id), added in additions["choices"].items():
        _choice_text(worlds[path], group_id, _choice(worlds[path], group_id, option_id, canonical, data), added)
    for path, world in worlds.items():
        # Under Strict Mode the player character rolls at the referee's
        # modifier (A83) and a retainer at 0 (A98).
        modifier = None if grant_roll_modifier is None else (grant_roll_modifier if path == () else 0)
        _grant_rolls(world, previous_worlds.get(path), data, modifier)
    for path, kind, weapon_id in additions["proficiencies"]:
        world = worlds[path]
        classes = equipment_profiles(world, data)
        talent = kind == "specialised" and _talent_specialisation(world, canonical, data)
        if not canonical.weapon_proficiency and not talent:
            raise CampaignContentError("The campaign does not allow choosing new weapon proficiencies.")
        if kind == "specialised" and not talent and not specialisation_in_force(canonical):
            raise CampaignContentError("The campaign does not allow new weapon specialisations.")
        if kind == "specialised" and not talent and len(world.weapon_specialisations) > MAX_SPECIALISATIONS:
            raise CampaignContentError("A character may specialise in only one weapon.")
        weapon = data.items.get(weapon_id)
        if not isinstance(weapon, Weapon) or not allowed_weapon_ids(classes, data, canonical).allows(weapon):
            raise CampaignContentError("This trained weapon is unavailable under current campaign class permissions.")
        if not rule_allows(weapon, canonical):
            raise CampaignContentError(f"{weapon.name} is unavailable under campaign content rules.")
    for path, skill in additions["skills"]:
        if not canonical.secondary_skills and not _kindred_background(worlds[path], skill, data):
            raise CampaignContentError("The campaign does not allow choosing new secondary skills.")
    for path, class_id, level, spell_id in additions["slots"]:
        if level != 0 or canonical.cantrips:
            continue
        previous = previous_worlds.get(path)
        entry = next((e for e in previous.classes if e.class_id == class_id), None) if previous else None
        cls = data.classes.get(class_id)
        known = ({s.id for s in spells.known_spells(entry, cls, data, rules,
                                                    cult=active_cult(previous, data))}
                 if entry and cls else set())
        if spell_id not in known:
            raise CampaignContentError("Only an already known grandfathered cantrip may be prepared.")
    grandfathered = set(grandfathered_items)
    # Using disallowed weapons and armour kept for gear already worn when the
    # referee turned it off (review I2): that gear only, never new barred gear.
    barred = (set(barred_instance_ids(after, data))
              if rules.disallowed_gear and not canonical.disallowed_gear else set())
    for path, instance_id, catalog_id, enchantment_id, slot in additions["equipped"]:
        world = worlds[path]
        item = next(i for i in world.items if i.instance_id == instance_id)
        if path == () and instance_id in barred and instance_id not in grandfathered:
            raise CampaignContentError(
                "The campaign does not use disallowed weapons and armour: only gear "
                "already worn under it may be put back on.")
        weapon = effective_item(item, data)
        if not isinstance(weapon, Weapon):
            continue
        if slot == "off_hand" and not canonical.two_weapon_fighting:
            if not rules.two_weapon_fighting or instance_id not in grandfathered:
                raise CampaignContentError("The campaign does not allow a new off-hand weapon choice.")
        classes = equipment_profiles(world, data)
        if (allowed_weapon_ids(classes, data, rules).allows(weapon)
            and not allowed_weapon_ids(classes, data, canonical).allows(weapon)
            and instance_id not in grandfathered):
            raise CampaignContentError("Only the original grandfathered weapon may use this optional class permission.")


def validate_campaign_creation(spec: CharacterSpec, rules: RuleSet, data: GameData) -> None:
    """Validate all starting choices against the canonical campaign policy."""
    _validate(None, spec, rules, data, rules, (), creation=True)


def validate_campaign_acquisitions(before: CharacterSpec, after: CharacterSpec,
                                   rules: RuleSet, data: GameData, *,
                                   canonical_rules: RuleSet | None = None,
                                   grandfathered_items: Collection[str] = (),
                                   grant_roll_modifier: int | None = None) -> None:
    """Validate only additions, retaining legitimate existing choices and uses.

    ``rules`` is the previous effective ruleset for established character
    progression. ``canonical_rules`` controls new optional choices and sources
    for tangible acquisitions. Stable server-recorded item identities authorize
    re-equipping original compatible gear, without allowing later purchases to
    inherit that exception. ``grant_roll_modifier``, given under Strict Mode,
    is the referee's stored modifier: a new grant-roll total must use exactly
    it (a retainer's, 0).
    """
    _validate(before, after, rules, data, canonical_rules or rules, grandfathered_items,
              grant_roll_modifier=grant_roll_modifier)
