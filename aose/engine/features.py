"""Feature-granted modifiers — resolves class/race feature grants into the same
``Modifier`` objects magic items emit.

Cycle-free: imports only models, the data loader, ``magic`` (for
``active_modifiers`` + ``effective_abilities``), ``sources`` and
``proficiency``'s ``KindredBar`` (whose module imports this one only lazily).  The derivation modules
(``armor_class``, ``saves``, ``attacks``) import ``all_modifiers`` *from here*;
this module never imports them.
"""
from __future__ import annotations

from aose.data.loader import GameData
from aose.models import Ability, CharacterSpec, ClassFeature, Modifier
from aose.engine.magic import active_modifiers, effective_abilities
from aose.engine.proficiency import NO_BAR, KindredBar
from aose.engine.sources import rule_applies, rule_in_play


def _band_lookup(table: dict[int, int], key: int) -> int:
    """Value for the greatest table key ≤ ``key``; 0 below the lowest band."""
    candidates = [k for k in table if k <= key]
    return table[max(candidates)] if candidates else 0


def character_level(spec: CharacterSpec) -> int | None:
    """The character's Level for its race (kindred) features: the highest
    class level. None with no classes (a draft before the class step) or for a
    monster."""
    if spec.monster is not None or not spec.classes:
        return None
    return max(entry.level for entry in spec.classes)


def race_level(spec: CharacterSpec) -> int:
    """The level a race feature resolves at: ``character_level`` or 1."""
    return character_level(spec) or 1


def race_feature_reached(feat, spec: CharacterSpec) -> bool:
    """A race feature or option applies from its ``gained_at_level`` (1 when
    it has none: every OSE race feature), at the character's Level."""
    return getattr(feat, "gained_at_level", 1) <= race_level(spec)


def resolve_value(g, *, level: int | None, eff: dict) -> int:
    """Concrete value for a ``GrantedModifier`` given the granting class's
    ``level`` (the character's Level on a race feature; None on a monster's
    ability) and effective ability scores ``eff``."""
    if g.scale is None:
        return g.value
    by = g.scale.by
    if by == "level":
        if level is None:
            raise ValueError("level scaling needs a level (a monster's ability has none)")
        return _band_lookup(g.scale.table, level)
    if by.startswith("ability:"):
        ability = Ability(by.split(":", 1)[1])
        return _band_lookup(g.scale.table, eff[ability])
    raise ValueError(f"Unknown scale.by {by!r}")


def is_race_as_class(spec: CharacterSpec, data: GameData) -> bool:
    """True when the character's single class is race-locked to their race —
    i.e. a "race-as-class" entry (Dwarf-as-class, Gargantua, …).

    The linked ``Race`` and the race-locked ``CharClass`` share only a name:
    they are distinct stat blocks. A race-as-class character is defined wholly
    by its class, so the race's *features* and *feature-grants* must NOT apply
    (the class carries its own). Multi-class characters never qualify.
    """
    if len(spec.classes) != 1:
        return False
    cls = data.classes.get(spec.classes[0].class_id)
    return cls is not None and cls.race_locked == spec.race_id


def feature_applies(feat, spec: CharacterSpec) -> bool:
    """A feature (or chosen option) whose ``mechanical.requires_rule`` names a
    ``RuleSet`` flag applies only while that rule is in play for the character
    (:func:`~aose.engine.sources.rule_applies`: e.g. human racial abilities need
    the rule *and* a race-and-class character). A class feature whose
    ``excluded_when_rule`` is in play is hidden. Anything else always applies."""
    rule = (getattr(feat, "mechanical", None) or {}).get("requires_rule")
    if rule is not None and not rule_applies(spec, rule):
        return False
    if isinstance(feat, ClassFeature) and feat.excluded_when_rule:
        return not rule_applies(spec, feat.excluded_when_rule)
    return True


def hp_best_of(race, ruleset, race_method: str | None, *,
               race_as_class: bool) -> tuple[int, str | None]:
    """``(sets, feature_name)`` for rolling hit points: how many sets of hit
    dice to roll, keeping the best, and the race feature granting it (Human's
    Blessed). Read from a race feature's ``mechanical.hit_point_rolls`` while
    its ``requires_rule`` is in play; ``(1, None)`` when none applies. A
    race-as-class character never has its race's features."""
    best = (1, None)
    if race is None or race_as_class:
        return best
    for feat in race.features:
        mech = feat.mechanical or {}
        rolls = mech.get("hit_point_rolls", 1)
        rule = mech.get("requires_rule")
        if rolls > best[0] and (rule is None or rule_in_play(ruleset, race_method, rule)):
            best = (rolls, feat.name)
    return best


def character_hp_best_of(spec: CharacterSpec, data: GameData) -> tuple[int, str | None]:
    """:func:`hp_best_of` for a saved character (level-up HP rolls)."""
    return hp_best_of(data.races.get(spec.race_id), spec.ruleset, spec.race_method,
                      race_as_class=is_race_as_class(spec, data))


def feature_text(feat, spec: CharacterSpec) -> str:
    """A feature's text as this character reads it: a class feature's
    ``rule_text`` copy is added for each rule in play (:func:`rule_applies`)."""
    text_under = getattr(feat, "text_under", None)
    return text_under(lambda rule: rule_applies(spec, rule)) if text_under else feat.text


def selected_options(owner, selections: dict[str, list[str]]):
    """Yield the chosen ``ChoiceOption``s for a race/class given the character's
    selection map (group id -> chosen option ids). Unknown ids are skipped."""
    for group in getattr(owner, "feature_choices", []):
        chosen = selections.get(group.id, [])
        by_id = {o.id: o for o in group.options}
        for oid in chosen:
            if oid in by_id:
                yield by_id[oid]


def reached_tiers(option, level: int, spec: CharacterSpec):
    """A chosen option's tiers reached at ``level`` (``gained_at_level <=
    level``), each only while its ``requires_rule`` is in play."""
    for tier in getattr(option, "tiers", ()):
        if tier.gained_at_level <= level and feature_applies(tier, spec):
            yield tier


def iter_reached(spec: CharacterSpec, data: GameData):
    """Yield ``(feature_or_option, level_or_None, source_label)`` for everything
    that applies: reached class features + chosen class options (with the class's
    level), and — unless race-as-class — race features + chosen race options
    reached at the character's Level (``race_level``: the highest class level,
    1 before any class) and yielded with it (Call 11: breggle horns scale with
    Level, DW p33), each only while its ``requires_rule`` is in play
    (:func:`feature_applies`). The single source of truth for "what applies";
    every feature-derived collector iterates this so they all agree. A chosen
    option's reached tiers (:func:`reached_tiers`) follow it, at its level and
    source.

    A monster (a normal-human retainer) has only its stat block's abilities:
    like a race-as-class character, it takes no race features."""
    if spec.monster is not None:
        monster = data.monsters.get(spec.monster.monster_id)
        for ability in (monster.abilities if monster else []):
            yield ability, None, monster.name
        return
    sel = spec.feature_choices
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is None:
            continue
        for feat in cls.features:
            if feat.gained_at_level <= entry.level and feature_applies(feat, spec):
                yield feat, entry.level, cls.name
        for opt in selected_options(cls, sel):
            if feature_applies(opt, spec):
                yield opt, entry.level, cls.name
                for tier in reached_tiers(opt, entry.level, spec):
                    yield tier, entry.level, cls.name
    yield from _iter_race_reached(spec, data)


def _iter_race_reached(spec: CharacterSpec, data: GameData):
    """The race half of :func:`iter_reached`: nothing for a monster or a
    race-as-class character, else the race's reached features and options."""
    if spec.monster is not None or is_race_as_class(spec, data):
        return
    race = data.races.get(spec.race_id)
    if race is None:
        return
    sel = spec.feature_choices
    level = race_level(spec)
    for feat in race.features:
        if race_feature_reached(feat, spec) and feature_applies(feat, spec):
            yield feat, level, race.name
    for opt in selected_options(race, sel):
        if race_feature_reached(opt, spec) and feature_applies(opt, spec):
            yield opt, level, race.name
            for tier in reached_tiers(opt, level, spec):
                yield tier, level, race.name


def kindred_bar(spec: CharacterSpec, data: GameData) -> KindredBar:
    """The weapons the character's kindred can't use, from its reached race
    features: ``mechanical.prohibited_weapon_sizes`` (a Small kindred's
    ``[large]``, DW p41, p49, p53) and ``mechanical.prohibited_weapons``
    (OSE's "cannot use longbows or two-handed swords", PB p32-39). Only race
    features count: a race-as-class character's class is self-contained, and
    a class's own limits live in its weapon list."""
    return _bar_of((feat for feat, _level, _src in _iter_race_reached(spec, data)),
                   data.races.get(spec.race_id))


def kindred_bar_before_class(race, ruleset, race_method: str | None) -> KindredBar:
    """:func:`kindred_bar` for a draft with a race and no class yet: the
    race's Level 1 features whose ``requires_rule`` is in play."""
    def applies(feat) -> bool:
        rule = (feat.mechanical or {}).get("requires_rule")
        return feat.gained_at_level <= 1 and (
            rule is None or rule_in_play(ruleset, race_method, rule))
    return _bar_of((f for f in race.features if applies(f)), race)


def _bar_of(features, race) -> KindredBar:
    sizes: set[str] = set()
    ids: set[str] = set()
    for feat in features:
        mech = feat.mechanical or {}
        sizes |= set(mech.get("prohibited_weapon_sizes") or ())
        ids |= set(mech.get("prohibited_weapons") or ())
    if not (sizes or ids):
        return NO_BAR
    return KindredBar(kindred=race.name if race else "", sizes=frozenset(sizes),
                      weapon_ids=frozenset(ids))


def kindred_barred_sizes(spec: CharacterSpec, data: GameData) -> frozenset[str]:
    """The weapon sizes the character's kindred can't use (:func:`kindred_bar`)."""
    return kindred_bar(spec, data).sizes


def _reached_features(spec: CharacterSpec, data: GameData):
    """Back-compat ``(feature, source_label)`` view over ``iter_reached`` for
    collectors that don't need the level (open-doors, 1h-2h)."""
    for feat, _level, src in iter_reached(spec, data):
        yield feat, src


def on_person(spec: CharacterSpec):
    """The item instances the character has on its person: carried loose, or
    in a container it carries."""
    carried = {c.instance_id for c in spec.containers if c.location.kind == "carried"}
    return [i for i in spec.items
            if i.location.kind == "carried"
            or (i.location.kind == "container" and i.location.id in carried)]


def _carries_any(spec: CharacterSpec, catalog_ids: set[str]) -> bool:
    """Whether the character has one of ``catalog_ids`` on its person."""
    return any(i.catalog_id in catalog_ids for i in on_person(spec))


def initiative_notes(spec: CharacterSpec, data: GameData) -> list[str]:
    """Notes for the initiative line from reached features' flags: a
    feature with ``mechanical.wins_tied_initiative`` (the Dolmenwood human's
    Decisiveness, DPB p45) reads "Decisiveness: wins tied initiative"."""
    return [f"{feat.name}: wins tied initiative"
            for feat, _src in _reached_features(spec, data)
            if (getattr(feat, "mechanical", None) or {}).get("wins_tied_initiative")]


def feature_weapons(spec: CharacterSpec, data: GameData) -> list[tuple[str, dict]]:
    """Synthetic always-available weapons declared by reached features/options via
    ``mechanical['weapon']`` (gargantua rock, mutoid claws, mycelian fist).
    A descriptor with ``damage_per_level_die`` (mycelian fist) resolves to
    ``"{level}{die}"`` against the granting class's level; one with
    ``damage_by_level`` (a banded ``{level: dice}`` table, breggle horns DW p33)
    takes the band for the granting level (the character's Level on a race
    feature). One with ``requires_items`` (catalogue ids; a woodgrue's
    musical instrument, DW p53) shows only while the character carries one."""
    out: list[tuple[str, dict]] = []
    for feat, level, _src in iter_reached(spec, data):
        if not feat.mechanical:
            continue
        descriptor = feat.mechanical.get("weapon")
        if not descriptor:
            continue
        descriptor = dict(descriptor)
        needs = descriptor.pop("requires_items", None)
        if needs and not _carries_any(spec, set(needs)):
            continue
        die = descriptor.pop("damage_per_level_die", None)
        if die is not None and level is not None:
            descriptor["damage"] = f"{level}{die}"
        by_level = descriptor.pop("damage_by_level", None)
        if by_level:            # bands start at 1 (the loader checks)
            descriptor["damage"] = by_level[max(k for k in by_level if k <= (level or 1))]
        out.append((feat.id, descriptor))
    return out


def open_doors_category_bonus(spec: CharacterSpec, data: GameData) -> tuple[int, str]:
    """Total STR-category bump for Open Doors from reached features'
    ``mechanical['str_category_bonus']``, paired with the granting race/class
    name for display. Returns ``(0, "")`` when no feature grants one."""
    total = 0
    source = ""
    for feat, src in _reached_features(spec, data):
        if feat.mechanical:
            bonus = feat.mechanical.get("str_category_bonus")
            if bonus:
                total += bonus
                if not source:
                    source = src
    return total, source


def one_handed_two_handed_weapons(spec: CharacterSpec, data: GameData) -> bool:
    """True when a reached feature grants wielding two-handed *melee* weapons in
    one hand (gargantua). Reads ``mechanical['one_handed_two_handed_melee']``."""
    for feat, _src in _reached_features(spec, data):
        if feat.mechanical and feat.mechanical.get("one_handed_two_handed_melee"):
            return True
    return False


def param_key(option_id: str, occurrence: int) -> str:
    """The ``choice_params`` key of an option's ``occurrence``-th pick: the
    plain id for the first (as OSE stores it), ``"{id}#{n}"`` from the second
    (a repeatable option, DW p64)."""
    return option_id if occurrence <= 1 else f"{option_id}#{occurrence}"


def option_param(spec: CharacterSpec, option_id: str, occurrence: int = 1) -> str | None:
    """The text param a character gave the ``occurrence``-th pick of an option."""
    return spec.choice_params.get(param_key(option_id, occurrence))


def feature_modifiers(spec: CharacterSpec, data: GameData) -> list[Modifier]:
    """Concrete ``Modifier``s from every reached class/race feature and chosen
    option. Level-scaling resolves against the granting class's level (the
    character's Level on a race feature/option). For a race-as-class character the linked race
    contributes nothing — handled inside ``iter_reached``."""
    eff = effective_abilities(spec, data)
    out: list[Modifier] = []
    seen: dict[str, int] = {}   # a repeatable option's picks, counted in order
    for feat, level, _src in iter_reached(spec, data):
        # A switchable state (aose/engine/states.py) gates the feature: while
        # it is off every grant is carried as situational on the state's id.
        state = getattr(feat, "state", None)
        off = state is not None and state.id not in spec.active_states
        n = 1
        if getattr(feat, "param", None) is not None:
            n = seen[feat.id] = seen.get(feat.id, 0) + 1
        for g in feat.granted_modifiers:
            condition = g.condition
            if condition and "{param}" in condition:
                condition = condition.replace("{param}", option_param(spec, feat.id, n) or "")
            if off:
                condition = state.id
            out.append(Modifier(
                target=g.target, op=g.op,
                value=resolve_value(g, level=level, eff=eff),
                condition=condition, source=feat.name, note=g.note,
            ))
    return out


def companion_modifiers(spec: CharacterSpec, data: GameData) -> list[Modifier]:
    """What serving companions give their owner (``CompanionGrant.
    owner_modifiers``: the familiar's +2 to saves versus magic, DG p143), from
    the pack's companions.yaml grants, each once however many serve."""
    out: list[Modifier] = []
    for key in dict.fromkeys(a.bond for a in spec.animals if a.bond is not None):
        grant = data.companion_grants.get(key)
        if grant is None:
            continue
        for g in grant.owner_modifiers:
            out.append(Modifier(target=g.target, op=g.op, value=g.value,
                                condition=g.condition, source=grant.name, note=g.note))
    return out


def all_modifiers(spec: CharacterSpec, data: GameData) -> list[Modifier]:
    """The single modifier list every derivation consumes: equipped magic items
    plus class/race feature grants and serving companions' gifts."""
    return active_modifiers(spec, data) + feature_modifiers(spec, data) + companion_modifiers(spec, data)
