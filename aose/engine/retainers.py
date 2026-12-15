"""Retainer generation, loyalty, hiring rules, XP, and PC<->retainer transfer.

A retainer is an embedded CharacterSpec, so this module orchestrates existing
engine helpers (quick_equipment, leveling, ability_mods, equip) rather than
re-implementing them. Cycle-free: models/loader + those engine modules.
"""
from __future__ import annotations

import random
import uuid
from typing import Optional

from aose.data.loader import GameData
from aose.engine import ability_mods, leveling, quick_equipment, skills
from aose.engine import spells as spell_engine
from aose.engine.ability_mods import apply_racial_modifiers
from aose.engine.dice import roll, roll_hp, unrecorded
from aose.engine.feature_choices import ChoiceError, effective_pick, roll_choice, taken_options
from aose.engine.features import iter_reached, kindred_bar, race_level
from aose.engine.grant_rolls import granted_picks, roll_grant
from aose.engine.grant_rolls import pending as pending_grant_rolls
from aose.engine.high_level import level_row
from aose.engine.level_choices import choice_owners
from aose.engine.monster_stats import monster_hit_dice
from aose.engine.retainer_pay import default_terms, offer_of, offer_terms
from aose.engine.spell_sources import roll_starting_book, starting_book_source
from aose.engine.storage import landing_location_for
from aose.engine.sources import (
    class_allowed_for_race, class_available, class_level_cap, class_spell_list_enabled,
    content_available, race_available, race_for_class, separate_race)
from aose.models import (Ability, CharacterSpec, ClassEntry, Employment, MonsterEntry, Race,
                         Retainer, RuleSet, SpellSource)


def _features_with(spec: CharacterSpec, data: GameData, key: str):
    """Yield mechanical dicts carrying ``key`` from what applies to the hiring
    PC (:func:`~aose.engine.features.iter_reached`): class features reached at
    the class's level, chosen options, and race features unless race-as-class,
    each only while its ``requires_rule`` is in play. Read-only scan."""
    for f, _level, _src in iter_reached(spec, data):
        if f.mechanical and key in f.mechanical:
            yield f.mechanical[key]


_ABILITIES = ["STR", "INT", "WIS", "DEX", "CON", "CHA"]


def _retainer_rules(hiring_spec: CharacterSpec, data: GameData | None = None,
                    npc: CharacterSpec | None = None) -> RuleSet:
    """A retainer plays by its employer's rules, except that it never trains
    to level up (the Training rule is for player characters only). A hired
    ``npc`` wearing gear its own rules' Using disallowed weapons and armour
    let it put on keeps that rule while the employer's lack it, as a campaign
    character does when the referee turns it off (Phase 4b review I2)."""
    rules = hiring_spec.ruleset.model_copy(deep=True, update={"training": False})
    if npc is not None and data is not None:
        from aose.engine.proficiency import keeps_disallowed_gear
        if keeps_disallowed_gear(npc, npc.ruleset, rules, data):
            rules.disallowed_gear = True
    return rules


def roll_starting_spells(entry: ClassEntry, data: GameData, ruleset: RuleSet,
                         int_score: int, rng: random.Random,
                         known: list[str] | tuple[str, ...] = ()) -> ClassEntry:
    """A generated caster's known spells, drawn at random — the retainer's
    stand-in for the wizard's spell step (same candidates: the class's enabled
    lists, accessible levels, the Read Magic Cantrip swap).

    arcane: enough spells to fill each level's slots (the standard book), topped
    up to the INT beginning count under the advanced rule, plus the beginning
    cantrips under the Cantrips rule. mental: the powers known at the level.
    divine (whole list known) and non-casters are returned unchanged.

    ``known``: spells the book already holds (a premade starting book): they
    lead the book, count against each level's slots and are not drawn again."""
    cls = data.classes[entry.class_id]
    ctype = spell_engine.caster_type_of(cls, data)
    if ctype not in ("arcane", "mental"):
        return entry
    enabled = {lid for lid in cls.spell_lists if lid in data.spell_lists
               and class_spell_list_enabled(data.spell_lists[lid], ruleset)}
    pool = [s for s in spell_engine.learnable_spells(entry, cls, data, ruleset)
            if set(s.spell_lists) & enabled and s.id not in known]
    held = [data.spells[sid] for sid in known if sid in data.spells]

    def pick(cands, n):
        n = max(0, n)
        return [s.id for s in rng.sample(cands, min(n, len(cands)))] if n else []

    if ctype == "mental":
        book = pick(pool, spell_engine.powers_known_cap(entry, cls))
    else:
        book = list(known)
        slots = spell_engine.memorizable_slots(entry, cls, data, ruleset)
        for level in sorted(lv for lv in slots if lv > 0):
            have = sum(1 for s in held if s.level == level)
            book += pick([s for s in pool if s.level == level], slots[level] - have)
        if ruleset.advanced_spell_books:
            short = spell_engine.beginning_spell_count(entry, cls, int_score, ruleset) - len(book)
            if short > 0:
                book += pick([s for s in pool if s.level > 0 and s.id not in book], short)
        book += pick([s for s in pool if s.level == 0],
                     spell_engine.beginning_cantrip_count(entry, cls, data, ruleset)
                     - sum(1 for s in held if s.level == 0))
    return entry.model_copy(update={"spellbook": book})


def starting_spells(entry: ClassEntry, data: GameData, ruleset: RuleSet, int_score: int,
                    rng: random.Random) -> tuple[ClassEntry, SpellSource | None]:
    """A generated caster's spell book and the book it carries, if any. An
    arcane class with premade starting books rolls one (DPB p72): its spells
    lead the book and it lands as a carried spell source; Ranks the book
    doesn't fill are drawn by :func:`roll_starting_spells` (Call 8). Any
    other class: :func:`roll_starting_spells` alone, and no source."""
    cls = data.classes[entry.class_id]
    books = cls.starting_spell_books
    if books is None or spell_engine.caster_type_of(cls, data) != "arcane":
        return roll_starting_spells(entry, data, ruleset, int_score, rng), None
    index = roll_starting_book(cls, rng)
    source = starting_book_source(cls, index, data)
    entry = roll_starting_spells(entry, data, ruleset, int_score, rng,
                                 known=list(books.books[index].spell_ids))
    return entry, source


def _land_book(spec: CharacterSpec, source: SpellSource | None, data: GameData) -> None:
    """Add a starting book to ``spec``, stowed as newly acquired gear lands."""
    if source is not None:
        source.location = landing_location_for(spec, "spell_sources", source, data)
        spec.spell_sources.append(source)


def _rollable_room(spec: CharacterSpec, data: GameData):
    """(group, room) for each of the character's choice groups with a roll
    table, kindred groups first (the wizard's order, so a class table avoids
    the kindred's pick): the picks its Level allows plus those its grant rolls
    gave, less those already made. A group whose rule is off has no room."""
    owners = choice_owners(spec, data)
    levels = {e.class_id: e.level for e in spec.classes}
    for owner in sorted(owners, key=lambda o: not isinstance(o, Race)):
        level = race_level(spec) if isinstance(owner, Race) else levels.get(owner.id, 1)
        for g in owner.feature_choices:
            if g.roll_dice is None:
                continue
            if g.requires_rule and not getattr(spec.ruleset, g.requires_rule, False):
                continue
            room = (effective_pick(g, level) + granted_picks(spec, data, g.id)
                    - len(spec.feature_choices.get(g.id, [])))
            if room > 0:
                yield g, room, owners


def roll_npc_choices(spec: CharacterSpec, data: GameData, rng: random.Random) -> None:
    """Make an NPC's rolls, as the referee does for a hireling (D-4a-1): every
    pending grant roll, lowest Level first, at a modifier of 0; then every
    choice group with a roll table filled to its room, drawn without repeats
    across groups sharing a table (a repeatable option, a rune, may come up
    again: it doubles, A82). Repeats until nothing is left, since a grant roll
    may open a pick. Groups without a table (combat talents) are left to the
    employer. Unrecorded, like the rest of a hire."""
    with unrecorded():
        while True:
            due = pending_grant_rolls(spec, data)
            if due:
                roll_grant(spec, data, due[0][1].id, rng, 0)
                continue
            rolled = False
            for g, room, owners in _rollable_room(spec, data):
                taken = taken_options(g, owners, spec.feature_choices)
                pool = [o for o in g.options if o.id not in taken]
                if not any(o.repeatable for o in pool):
                    room = min(room, len(pool))
                if room <= 0:
                    continue
                try:
                    picks = roll_choice(g, rng, pick=room, taken=taken)
                except ChoiceError:
                    continue
                if picks:
                    spec.feature_choices[g.id] = [*spec.feature_choices.get(g.id, []), *picks]
                    rolled = True
            if not rolled:
                return


# A hireling's ability scores are 3d6 in order; an array that misses the
# race's or the class's minimums is thrown away and rolled again. Every class
# minimum is reachable, so this is a safety net, never a practical limit.
MAX_ARRAYS = 100_000

# The "Random" pick in a hire form (class, race, alignment or race method).
RANDOM = "random"


def _meets(reqs, abilities: dict[str, int]) -> bool:
    return all(abilities.get(getattr(ab, "value", ab), 0) >= score for ab, score in reqs.items())


def roll_abilities(rng: random.Random) -> dict[str, int]:
    """Six scores, 3d6 down the line (STR → CHA)."""
    return {a: roll("3d6", rng) for a in _ABILITIES}


def qualifying_abilities(class_ids: list[str], race_id: str, *, ruleset: RuleSet,
                         race_method: str | None, data: GameData,
                         rng: random.Random) -> dict[str, int]:
    """Roll 3d6 in order until the array qualifies, and return its scores
    after racial modifiers — the scores a generated retainer is made with.

    Mirrors the wizard: when race and class are chosen separately the rolled
    array must meet the race's minimums, then (after its modifiers, and the
    optional human ones under that rule) the class's; a demihuman (race-as-
    class) or Basic character checks only the class's, on the rolled scores."""
    classes = [data.classes[cid] for cid in class_ids]
    race = data.races.get(race_id)
    separate = (race_method == "race_and_class" and race is not None
                and all(c.race_locked is None for c in classes))
    for _ in range(MAX_ARRAYS):
        rolled = roll_abilities(rng)
        if separate:
            if not _meets(race.ability_requirements, rolled):
                continue
            rolled = apply_racial_modifiers(
                rolled, race, include_optional=ruleset.human_racial_abilities)
        if all(_meets(c.ability_requirements, rolled) for c in classes):
            return rolled
    raise ValueError("No roll of the dice met this class's ability minimums.")


def build_retainer_spec(*, name: str, class_id: str, level: int, race_id: str,
                        alignment: str, ruleset: RuleSet, race_method: str | None,
                        data: GameData, rng: Optional[random.Random] = None,
                        abilities: dict[str, int] | None = None) -> CharacterSpec:
    """A classed NPC, made the way the referee rolls one up (unrecorded):
    3d6-in-order abilities rerolled until they meet its minimums (unless
    ``abilities`` are given), ``level`` hit dice (to name level) — the sheet
    adds the CON modifier to each — XP at the level's threshold, a spell
    book for a caster (:func:`starting_spells`: a premade book, carried, where
    the class has them), skill points spread, a quick-equipment kit
    within any kindred bar, and its tables and grant rolls rolled
    (:func:`roll_npc_choices`). A race-locked
    (demihuman) class is its own race. ``ruleset`` is the NPC's own copy."""
    rng = rng or random.Random()
    cls = data.classes[class_id]
    if cls.race_locked is not None:
        race_id = cls.race_locked
    with unrecorded():
        if abilities is None:
            abilities = qualifying_abilities([class_id], race_id, ruleset=ruleset,
                                             race_method=race_method, data=data, rng=rng)
        n_rolls = min(level, cls.name_level)
        hit_die = cls.rolled_hit_die(ruleset)
        rolls = [roll_hp(hit_die, rng) for _ in range(max(1, n_rolls))]
        row = level_row(cls, level)
        xp = row.xp_required if row is not None else 0
        entry, book = starting_spells(
            ClassEntry(class_id=class_id, level=level, hp_rolls=rolls, xp=xp),
            data, ruleset, abilities["INT"], rng)
        spec = CharacterSpec(
            name=name, abilities=dict(abilities), race_id=race_id, classes=[entry],
            alignment=alignment, ruleset=ruleset, race_method=race_method)
        # the NPC has no player to choose, so its skill points spread (no rng)
        skills.spread_unspent(spec, data)
        kit = quick_equipment.roll_kit(class_id, data, rng=rng, ruleset=ruleset,
                                       bar=kindred_bar(spec, data), race=data.races.get(race_id))
        quick_equipment.apply_kit(spec, kit, data)
        _land_book(spec, book, data)
        # the referee rolls the NPC's tables and grant rolls (after the kit,
        # so the kit's dice are unchanged)
        roll_npc_choices(spec, data, rng)
    return spec


def build_monster_spec(*, name: str, monster_id: str, alignment: str,
                       ruleset: RuleSet, race_method: str | None, data: GameData,
                       rng: Optional[random.Random] = None) -> CharacterSpec:
    """A monster NPC (a 0-level normal human, RB p97): 3d6-in-order abilities
    (a monster has no minimums), its hit dice rolled once (½ HD = 1d4) — the
    sheet adds the CON modifier when the stat block says so — the stat
    block's race with no racial modifiers, and a kit by its ``*_allowed``
    unless it starts with no equipment (DPB p134's townsfolk)."""
    rng = rng or random.Random()
    monster = data.monsters[monster_id]
    if not monster.retainer:
        raise ValueError(f"A {monster.name} cannot be hired")
    race_id = monster.race_id or data.default_race_id
    with unrecorded():
        abilities = roll_abilities(rng)
        hp_roll = max(1, roll(monster_hit_dice(monster.hd), rng))
        spec = CharacterSpec(
            name=name, abilities=abilities, race_id=race_id,
            monster=MonsterEntry(monster_id=monster_id, hp_roll=hp_roll),
            alignment=alignment, ruleset=ruleset, race_method=race_method)
        if monster.starting_equipment:
            kit = quick_equipment.roll_kit(monster_id, data, rng=rng, ruleset=spec.ruleset)
            quick_equipment.apply_kit(spec, kit, data)
    return spec


def hire(spec: CharacterSpec, hiring_spec: CharacterSpec, data: GameData) -> Retainer:
    """Take a ready-made NPC into ``hiring_spec``'s service: it plays by its
    employer's rules (without Training) from now on, with loyalty from the
    employer's CHA. The spec is copied, never shared. A retainer keeps no
    retainers, strongholds or hired specialists of its own (those are a player
    character's), whatever its sheet held while it was on offer."""
    npc = spec.model_copy(deep=True, update={
        "ruleset": _retainer_rules(hiring_spec, data, spec), "retainers": [],
        "strongholds": [], "specialists": []})
    if npc.race_method is None:
        npc.race_method = hiring_spec.race_method
    loyalty = initial_loyalty(hiring_spec, npc.race_id, data)
    wage_cp, share = default_terms(npc, data)
    return Retainer(id=uuid.uuid4().hex, spec=npc, loyalty=loyalty, role="",
                    wage_cp=wage_cp, share=share)


def generate_retainer(*, name: str, class_ids: list[str], level: int,
                      race_id: str, alignment: str,
                      hiring_spec: CharacterSpec, data: GameData,
                      rng: Optional[random.Random] = None) -> Retainer:
    """Hire a newly rolled classed retainer (always single-class: only the
    first of ``class_ids`` is used, whatever the multiclassing rule). Nothing
    lands in the dice tray: the hire shows no readout of its rolls."""
    spec = build_retainer_spec(
        name=name, class_id=class_ids[0], level=level, race_id=race_id,
        alignment=alignment, ruleset=_retainer_rules(hiring_spec),
        race_method=hiring_spec.race_method, data=data, rng=rng)
    return hire(spec, hiring_spec, data)


def generate_monster_retainer(*, name: str, monster_id: str, alignment: str,
                              hiring_spec: CharacterSpec, data: GameData,
                              rng: Optional[random.Random] = None) -> Retainer:
    """Hire a monster as a retainer (a 0-level normal human, RB p97)."""
    spec = build_monster_spec(
        name=name, monster_id=monster_id, alignment=alignment,
        ruleset=_retainer_rules(hiring_spec), race_method=hiring_spec.race_method,
        data=data, rng=rng)
    return hire(spec, hiring_spec, data)


def random_class_and_race(*, class_id: str, race_id: str | None, candidates: set[str],
                          ruleset: RuleSet, race_method: str | None, data: GameData,
                          rng: random.Random) -> tuple[str, str]:
    """Settle a hire form's "Random" class and/or race (``RANDOM``).

    ``candidates`` are the class ids that may be hired (already filtered by
    content and the race method). Race and class: a random race (among those
    open to at least one candidate) and then a random class it may take; a
    demihuman-class character's race is its class's (human for the rest).

    With the pack's hiring tables (``data.hiring``, DPB p134) and race and
    class chosen separately, a random race is the dominant kindred (the
    default race) on ``dominant_chance``-in-``dominant_die``, else a roll on
    the kindred table; a random class is a roll on that kindred's row. A
    result the candidates or the kindred bar is re-rolled, up to
    ``_TABLE_TRIES`` times, then the uniform pick decides. Without tables
    (OSE) the picks are uniform. Raises ``ValueError`` when nothing fits."""
    pool = sorted(c for c in candidates if c in data.classes)
    race_term = data.game.terms.race.lower()
    if race_method != "race_and_class":
        if class_id == RANDOM:
            if not pool:
                raise ValueError("No class is available to hire.")
            class_id = rng.choice(pool)
        return class_id, race_for_class(data.classes[class_id], data.default_race_id)

    def allowed(race):
        return [c for c in pool if data.classes[c].race_locked is None
                and class_allowed_for_race(c, race, ruleset)]

    tables = data.hiring
    if race_id == RANDOM:
        races = [r for r in sorted(data.races.values(), key=lambda r: r.id)
                 if content_available(r, ruleset)
                 and (allowed(r) if class_id == RANDOM else class_id in allowed(r))]
        if not races:
            raise ValueError(f"No {race_term} may take that class.")
        open_ids = {r.id for r in races}
        race_id = None
        if tables is not None:
            for _ in range(_TABLE_TRIES):
                if rng.randint(1, tables.dominant_die) <= tables.dominant_chance:
                    pick = data.default_race_id
                else:
                    pick = _weighted_pick(tables.kindred, "race", tables.kindred_die, rng)
                if pick in open_ids:
                    race_id = pick
                    break
        if race_id is None:
            race_id = rng.choice(races).id
    race = data.races.get(race_id or data.default_race_id)
    if race is None:
        raise ValueError(f"Unknown {race_term} {race_id!r}")
    if class_id == RANDOM:
        options = allowed(race)
        if not options:
            raise ValueError(f"No class is available to a {race.name.lower()}.")
        class_id = None
        row = tables.classes_by_kindred.get(race.id) if tables is not None else None
        if row:
            for _ in range(_TABLE_TRIES):
                pick = _weighted_pick(row, "class_id", tables.class_die, rng)
                if pick in options:
                    class_id = pick
                    break
        if class_id is None:
            class_id = rng.choice(options)
    return class_id, race.id


# A barred table result is re-rolled this many times before the uniform pick.
_TABLE_TRIES = 20


def _weighted_pick(rows, key: str, die: int, rng: random.Random) -> str:
    """Roll ``die`` and read the row whose span holds the result (weights are
    the faces each row spans; the loader checks they sum to the die)."""
    n = rng.randint(1, die)
    for row in rows:
        n -= row.weight
        if n <= 0:
            return getattr(row, key)
    return getattr(rows[-1], key)


def default_name(class_id: str, race_id: str, data: GameData, separate: bool) -> str:
    """A name for an unnamed hire: its class ("Elf", "Fighter"), with the race
    first when race and class are chosen separately ("Dwarf Fighter")."""
    cls = data.classes[class_id]
    race = data.races.get(race_id)
    if separate and race is not None and cls.race_locked is None:
        return f"{race.name} {cls.name}"
    return cls.name


def random_alignment(class_id: str, data: GameData, rng: random.Random) -> str:
    """A random alignment the class allows."""
    from aose.engine.alignment import allowed_alignments
    return rng.choice(sorted(allowed_alignments([data.classes[class_id]])))


def allowed_retainer_classes(hiring_spec: CharacterSpec, data: GameData):
    """Effective hiring allowance across the PC's classes (most permissive wins):
    returns "any", or a set of class ids (empty set == may not hire). A class
    with no retainer_hiring rules is unrestricted ("any")."""
    per_class = []
    for entry in hiring_spec.classes:
        cls = data.classes.get(entry.class_id)
        if not cls or not cls.retainer_hiring:
            return "any"                      # an unrestricted class permits all
        tier = None
        for rule in sorted(cls.retainer_hiring, key=lambda r: r.min_level):
            if entry.level >= rule.min_level:
                tier = rule
        if tier is None or tier.allows == "any":
            return "any"
        per_class.append(set() if tier.allows == "none" else set(tier.allows))
    union: set = set()
    for s in per_class:
        union |= s
    return union


def retainer_class_ids(hiring_spec: CharacterSpec, data: GameData) -> set[str]:
    """The class ids a retainer may be hired as: every class that is
    content/edition-available to the player AND permitted by the AOSE per-class
    hiring tier (``allowed_retainer_classes``). Hireable monsters (the normal
    human) are :func:`retainer_monster_ids`."""
    allowed = allowed_retainer_classes(hiring_spec, data)
    rs = hiring_spec.ruleset
    ids: set[str] = set()
    for c in data.classes.values():
        if not class_available(c, rs, hiring_spec.race_method):
            continue
        if allowed == "any" or (isinstance(allowed, set) and c.id in allowed):
            ids.add(c.id)
    return ids


def initial_loyalty(hiring_spec: CharacterSpec, retainer_race_id: str,
                    data: GameData) -> int:
    """Base loyalty from the hiring PC's CHA, adjusted by class/race
    retainer_loyalty_modifier features (human +1; half-orc -1 except for
    half-orc retainers)."""
    cha = hiring_spec.abilities.get(Ability.CHA, 9)
    total = ability_mods.base_loyalty(int(cha))
    for mod in _features_with(hiring_spec, data, "retainer_loyalty_modifier"):
        if mod.get("except_same_race") and retainer_race_id == hiring_spec.race_id:
            continue
        total += int(mod.get("value", 0))
    return total


def grant_retainer_xp(retainer: Retainer, data: GameData, amount: int) -> None:
    """Award XP to a retainer with the AOSE -50% penalty on positive awards
    (retainers follow orders rather than solve problems). Clawbacks pass through.
    A monster that earns no XP (townsfolk, DPB p135) refuses any award."""
    entry = retainer.spec.monster
    monster = data.monsters.get(entry.monster_id) if entry else None
    if monster is not None and not monster.earns_xp:
        raise ValueError(f"{monster.name} retainers gain no XP.")
    adjusted = amount // 2 if amount > 0 else amount
    leveling.grant_xp(retainer.spec, data, adjusted)



def retainer_monster_ids(data: GameData) -> set[str]:
    """Monsters that may be hired as retainers (``retainer: true``): always
    available, whatever the PC's class and level."""
    return {m.id for m in data.monsters.values() if m.retainer}


def class_open_to(spec: CharacterSpec, class_id: str, data: GameData) -> bool:
    """Whether a monster NPC that gains a class on XP may take ``class_id``:
    the class must be open to its race — by the race's class list when race
    and class are chosen separately, else any class not locked to another
    race (a normal human cannot become a dwarf)."""
    cls = data.classes.get(class_id)
    race = data.races.get(spec.race_id)
    if cls is None or race is None:
        return False
    if separate_race(spec):
        return class_allowed_for_race(class_id, race, spec.ruleset)
    return cls.race_locked in (None, race.id)


def promotion_class_ids(retainer: Retainer, hiring_spec: CharacterSpec,
                        data: GameData) -> set[str]:
    """Classes a monster retainer may take on gaining XP: hireable by the PC,
    open to the retainer's race, and whose ability minimums its scores already
    meet (they are never raised). Empty unless its stat block says it gains a
    class on XP (the normal human's Gaining XP) or may be promoted (DPB p135)."""
    entry = retainer.spec.monster
    monster = data.monsters.get(entry.monster_id) if entry else None
    if monster is None or not monster.promotable:
        return set()
    return {cid for cid in retainer_class_ids(hiring_spec, data)
            if class_open_to(retainer.spec, cid, data)
            and _meets(data.classes[cid].ability_requirements, retainer.spec.abilities)}


def referee_promotes(retainer: Retainer, data: GameData) -> bool:
    """Whether the retainer takes a class by the referee's call, not on
    gaining XP: a ``promotable`` stat block (DPB p135: "The Referee may
    sometimes 'promote'..."; townsfolk). Under Strict Mode only the referee
    promotes it (ruling A97); a normal human's class on XP stays its owner's."""
    entry = retainer.spec.monster
    monster = data.monsters.get(entry.monster_id) if entry else None
    return monster is not None and monster.promotable and not monster.gains_class_on_xp


def promote_to_class(retainer: Retainer, new_class_id: str, data: GameData,
                     rng: Optional[random.Random] = None) -> None:
    """A normal human 'must select a character class after gaining XP' (RB
    p97): the monster NPC becomes a level-1 character of ``new_class_id``
    (its race unchanged; fresh HD roll), keeping its XP and its abilities —
    only a class whose minimums those abilities meet."""
    rng = rng or random.Random()
    spec = retainer.spec
    entry = spec.monster
    monster = data.monsters.get(entry.monster_id) if entry else None
    if monster is None or not monster.promotable:
        raise ValueError("Only a retainer that may take a class can be promoted")
    if not class_open_to(spec, new_class_id, data):
        raise ValueError(f"A {data.races[spec.race_id].name.lower()} cannot become "
                         f"a {data.classes[new_class_id].name if new_class_id in data.classes else new_class_id!r}")
    cls = data.classes[new_class_id]
    if not _meets(cls.ability_requirements, spec.abilities):
        raise ValueError(f"{spec.name}'s ability scores do not meet a "
                         f"{cls.name.lower()}'s minimums")
    kept_xp = entry.xp
    on_offer = data.game.retainer_terms.offer(offer_of(retainer, data))
    with unrecorded():          # like a hire: no readout of the new hit die or book
        hp_roll = roll_hp(cls.rolled_hit_die(spec.ruleset), rng)
        entry, book = starting_spells(
            ClassEntry(class_id=new_class_id, level=1, hp_rolls=[hp_roll], xp=kept_xp),
            data, spec.ruleset, spec.abilities.get(Ability.INT, 10), rng)
    spec.classes = [entry]
    spec.monster = None
    _land_book(spec, book, data)
    roll_npc_choices(spec, data, rng)
    if on_offer is not None:    # the same offer's adventurer terms: a share, no fee (DPB p135)
        retainer.wage_cp, retainer.share = offer_terms(spec, on_offer)
    skills.spread_unspent(spec, data)


# ── Hireable characters: check out, check in (spec 2026-12-11) ──────────────

_COMPANION_KINDS = (("retainers", "retainers"), ("animals", "animals"),
                    ("vehicles", "vehicles"), ("strongholds", "strongholds"),
                    ("specialists", "hired specialists"))


def companion_kind(spec: CharacterSpec) -> str | None:
    """The first kind of companion or holding ``spec`` has ("animals"), or
    None. A character for hire may have none of them."""
    for field, label in _COMPANION_KINDS:
        if getattr(spec, field):
            return label
    return None


def flag_refusal(spec: CharacterSpec) -> str | None:
    """Why ``spec`` may not be put up for hire, or None (whether it is in a
    campaign is the caller's to check)."""
    kind = companion_kind(spec)
    if kind:
        return f"{spec.name} has {kind}. A retainer for hire can't have any."
    if len(spec.classes) > 1:
        return "A retainer has a single class."
    return None


def _level(spec: CharacterSpec) -> int:
    return max((e.level for e in spec.classes), default=0)


def _a(noun: str) -> str:
    return ("an " if noun[:1] in "aeiou" else "a ") + noun


def hire_refusal(employer: CharacterSpec, npc: CharacterSpec, data: GameData) -> str | None:
    """Why ``employer`` may not take ``npc`` into service now, or None: the one
    check behind the sheet's list, the hire routes and the campaign pool.

    The npc must be for hire and free, of the employer's own game, single-
    class, hold no companions, and be valid under the employer's rules: its class one the employer may hire
    (content and class hiring rules), no higher than the employer's level, the
    same race method, and (race and class) a race in play that may take the
    class at that level. The employer must be under its Charisma limit."""
    from aose.engine.ability_mods import max_retainers
    if npc.employment is not None:
        who = npc.employment.employer_name or "someone else"
        return f"{npc.name} is already serving {who}."
    if not npc.for_hire:
        return f"{npc.name} is not for hire."
    if npc.ruleset.game != employer.ruleset.game:
        # Characters never mix games (A91); ``data`` is the employer's pack.
        return f"{npc.name} is a character of another game; {employer.name} plays {data.game.name}."
    if employer.for_hire:
        return "A retainer for hire can't hire retainers of their own."
    kind = companion_kind(npc)
    if kind:
        return f"{npc.name} has {kind}. A retainer can't have any."
    cha = int(employer.abilities.get(Ability.CHA, 9))
    if len(employer.retainers) >= max_retainers(cha):
        return f"{employer.name} already has as many retainers as their Charisma allows."
    if npc.monster is not None:
        if npc.monster.monster_id not in retainer_monster_ids(data):
            return f"{npc.name} cannot be hired."
        return None
    if len(npc.classes) != 1:
        return "A retainer has a single class."
    entry = npc.classes[0]
    cls = data.classes.get(entry.class_id)
    if cls is None:
        return f"{npc.name}'s class is unknown."
    if npc.race_method and employer.race_method and npc.race_method != employer.race_method:
        how = {"race_and_class": "race and class chosen separately",
               "demihuman_class": "demihuman classes"}
        return (f"{npc.name} was made with {how.get(npc.race_method, npc.race_method)}; "
                f"{employer.name}'s rules use {how.get(employer.race_method, employer.race_method)}.")
    employer_level = max(_level(employer), 1)
    if entry.level > employer_level:
        return f"A level {entry.level} retainer will not serve a lower-level character."
    if entry.class_id not in retainer_class_ids(employer, data):
        return f"{employer.name} may not hire {_a(cls.name.lower())} under their rules."
    if separate_race(employer) and cls.race_locked is None:
        rs = employer.ruleset
        race = data.races.get(npc.race_id)
        if race is None or not race_available(race, rs):
            return f"{npc.name}'s race is not in play under {employer.name}'s rules."
        if not class_allowed_for_race(entry.class_id, race, rs):
            return (f"Under {employer.name}'s rules {_a(race.name.lower())} may not be "
                    f"{_a(cls.name.lower())}.")
        cap = class_level_cap(race, entry.class_id, rs)
        if cap is not None and entry.level > cap:
            return (f"Under {employer.name}'s rules {_a(race.name.lower())} {cls.name.lower()} "
                    f"stops at level {cap}.")
    return None


def check_out(npc: CharacterSpec, employer: CharacterSpec, employer_id: str,
              data: GameData, *, character_id: str, offer_id: str | None = None) -> Retainer:
    """Take the for-hire character ``npc`` (record ``character_id``) into
    ``employer``'s service. Returns the retainer (the working copy, which plays
    by the employer's rules) and marks ``npc`` employed: the caller saves both.
    Call :func:`hire_refusal` first."""
    retainer = hire(npc, employer, data)
    retainer.spec.for_hire = False
    retainer.spec.employment = None
    retainer.spec.hire_campaign_id = None
    retainer.character_id = character_id
    retainer.home_ruleset = npc.ruleset.model_copy(deep=True)
    npc.employment = Employment(employer_id=employer_id, employer_name=employer.name,
                                retainer_id=retainer.id, offer_id=offer_id)
    return retainer


def home_spec(retainer: Retainer, *, hire_campaign_id: str | None = None) -> CharacterSpec:
    """The record a dismissed retainer goes home as: the working copy with its
    own rules back (a legacy retainer keeps the ones it has, with Training as
    the employer had it off), for hire and free."""
    spec = retainer.spec.model_copy(deep=True)
    if retainer.home_ruleset is not None:
        spec.ruleset = retainer.home_ruleset.model_copy(deep=True)
    spec.retainers, spec.strongholds, spec.specialists = [], [], []
    spec.employment = None
    spec.for_hire = True
    if hire_campaign_id is not None:
        spec.hire_campaign_id = hire_campaign_id
    return spec
