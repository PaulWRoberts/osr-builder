"""Unspent-capacity model: how many selections a character has *earned* by their
current level vs. *spent*. Subsystem-agnostic — each provider (weapon
proficiencies, combat talents, d6 skill expertise) reports its own capacity,
and any with ``remaining > 0`` contributes a picker to the level-up/sheet UI.

Cycle-free: imports models, the loader, proficiency, skills and grant_rolls
(features lazily, for race-as-class).
"""
from __future__ import annotations

from pydantic import BaseModel, computed_field

from aose.data.loader import GameData
from aose.engine.grant_rolls import granted_picks
from aose.engine.grant_rolls import pending as pending_grant_rolls
from aose.engine.proficiency import slots_spent, total_proficiency_slots
from aose.engine.skills import (blocks_in_force, expertise_earned, expertise_in_force,
                                points_spent)
from aose.models import CharacterSpec, CharClass, FeatureChoice, Race


def choice_owners(spec: CharacterSpec, data: GameData) -> list[CharClass | Race]:
    """Whose choice groups the character holds: its classes, then its kindred
    unless it is race-as-class (or a monster, which takes no race features)."""
    from aose.engine.features import is_race_as_class
    owners: list[CharClass | Race] = [cls for e in spec.classes
                                      if (cls := data.classes.get(e.class_id)) is not None]
    if spec.monster is None and not is_race_as_class(spec, data):
        race = data.races.get(spec.race_id)
        if race is not None:
            owners.append(race)
    return owners


def choice_group(spec: CharacterSpec, data: GameData, group_id: str) -> FeatureChoice | None:
    """The character's choice group ``group_id`` (classes first, then the
    kindred: :func:`choice_owners`), or None."""
    return next((g for owner in choice_owners(spec, data)
                 for g in owner.feature_choices if g.id == group_id), None)


class Capacity(BaseModel):
    kind: str                 # "proficiency" | "talent" | "skills" | "grant_roll"
    # FeatureChoice id for talents; class id for skills; GrantRoll id for grant
    # rolls; None for proficiencies
    group_id: str | None
    label: str
    earned: int
    spent: int

    @computed_field  # serialised for the Svelte sheet's level-up pickers
    @property
    def remaining(self) -> int:
        return max(0, self.earned - self.spent)


def proficiency_capacity(spec: CharacterSpec, data: GameData) -> Capacity | None:
    """Weapon-proficiency slots earned vs spent. ``None`` when the rule is off."""
    if not spec.ruleset.weapon_proficiency:
        return None
    pairs = [(data.classes[e.class_id], e.level) for e in spec.classes
             if e.class_id in data.classes]
    return Capacity(
        kind="proficiency", group_id=None, label="Weapon Proficiency",
        earned=total_proficiency_slots(pairs), spent=slots_spent(spec),
    )


def talent_capacities(spec: CharacterSpec, data: GameData) -> list[Capacity]:
    """One Capacity per applicable level-banded choice group whose ``requires_rule``
    is satisfied (combat talents, glamours), or class group named by one of the
    class's grant rolls (runes). ``earned`` bands by the granting class's level,
    or the character's Level (``race_level``) for a kindred's group (none for
    race-as-class or a monster: :func:`choice_owners`), plus the picks the
    stored grant rolls give (:func:`granted_picks`); ``spent`` is how many
    options are already chosen."""
    from aose.engine.feature_choices import effective_pick
    from aose.engine.features import race_level
    levels = [(cls, entry.level) for entry in spec.classes
              if (cls := data.classes.get(entry.class_id)) is not None]
    kindred = [o for o in choice_owners(spec, data) if isinstance(o, Race)]
    levels += [(race, race_level(spec)) for race in kindred]
    out: list[Capacity] = []
    for owner, level in levels:
        rolled = {r.group for gr in getattr(owner, "grant_rolls", []) for r in gr.results if r.group}
        for g in owner.feature_choices:
            if g.pick_by_level is None and g.id not in rolled:
                continue
            if g.requires_rule and not getattr(spec.ruleset, g.requires_rule, False):
                continue
            earned = effective_pick(g, level) if g.pick_by_level is not None else 0
            if g.id in rolled:
                earned += granted_picks(spec, data, g.id)
            out.append(Capacity(
                kind="talent", group_id=g.id, label=g.name, earned=earned,
                spent=len(spec.feature_choices.get(g.id, [])),
            ))
    return out


def grant_roll_capacities(spec: CharacterSpec, data: GameData) -> list[Capacity]:
    """One Capacity per grant roll of the character's classes: ``earned`` the
    Levels from its ``from_level`` to the class's Level, ``spent`` those rolled."""
    out: list[Capacity] = []
    due: dict[str, int] = {}
    for _class_id, gr, _lvl in pending_grant_rolls(spec, data):
        due[gr.id] = due.get(gr.id, 0) + 1
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is None:
            continue
        for gr in cls.grant_rolls:
            earned = max(0, entry.level - gr.from_level + 1)
            out.append(Capacity(kind="grant_roll", group_id=gr.id, label=gr.name,
                                earned=earned, spent=earned - due.get(gr.id, 0)))
    return out


def talent_specialisation_in_force(spec: CharacterSpec, data: GameData) -> bool:
    """True when one of the character's classes has a level-banded choice group
    in force (no ``requires_rule``, or its rule on) offering a weapon-param
    option (Weapon specialist), so a weapon it names gets +1/+1. Data only:
    OSE's group requires ``combat_talents``, which already gates it, while a
    pack whose talents are core class content (DW p64) needs no rule."""
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is None:
            continue
        for g in cls.feature_choices:
            if g.pick_by_level is None:
                continue
            if g.requires_rule and not getattr(spec.ruleset, g.requires_rule, False):
                continue
            if any(o.param is not None and o.param.kind == "weapon" for o in g.options):
                return True
    return False


def skill_capacities(spec: CharacterSpec, data: GameData) -> list[Capacity]:
    """One Capacity per class whose skills block and expertise are in force:
    the points its level has earned against the points spent in it. Energy
    drain leaves the spent points, so remaining is simply 0 while earned is
    below spent."""
    base_target = data.game.skills.base_target
    return [
        Capacity(kind="skills", group_id=cls.id, label=f"{cls.name} skill expertise",
                 earned=expertise_earned(cls.skills, entry.level, base_target),
                 spent=points_spent(spec, cls.id))
        for entry, cls in blocks_in_force(spec, data)
        if expertise_in_force(cls.skills, spec)
    ]


def all_capacities(spec: CharacterSpec, data: GameData) -> list[Capacity]:
    """Every provider's capacity with ``remaining > 0``."""
    out: list[Capacity] = []
    prof = proficiency_capacity(spec, data)
    if prof is not None and prof.remaining > 0:
        out.append(prof)
    out += [c for c in grant_roll_capacities(spec, data) if c.remaining > 0]
    out += [c for c in talent_capacities(spec, data) if c.remaining > 0]
    out += [c for c in skill_capacities(spec, data) if c.remaining > 0]
    return out
