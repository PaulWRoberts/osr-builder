"""Magical research (phase 3r): researching a spell, and rewriting a lost
spell book (OSE PB p133-134, DPB p78).

A project (``ResearchProject`` on ``CharacterSpec.research``) is paid a week
at a time: each week's gold comes from the stash, then the coins on the
character's person. Its weeks, gold and failure roll are fixed when it starts,
from the game's ``research`` profile (or, for a player's own spell, the
referee's failure chance). On the final week, before any coin moves, the
result is checked again (the spell can still join the class's known spells; a
rewrite still has its blank book, spells and language); then the failure die
is rolled, if any. A failed project keeps the gold it took.

Where the game caps its spell books (A74, DPB p78), a researched spell is also
written into a to-hand book with room, or into an on-person blank book that
becomes a new one, chosen on the final-week payment. Rewriting a lost book
has no failure roll unless the game's ``rewrite.fails`` says so (A73).

One project at a time. Every function overlays the character's own spells
(``with_custom_spells``) itself.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from aose.data.loader import GameData
from aose.engine import shop, storage
from aose.engine import spell_sources as ss
from aose.engine import spells as spell_engine
from aose.engine.custom_spells import (
    CustomSpellError, find as find_custom, is_custom, research_ready, with_custom_spells,
)
from aose.engine.dice import labelled, roll
from aose.models import CharacterSpec, CharClass, ClassEntry, ResearchProject, Spell


class ResearchError(ValueError):
    """A refused start, payment, abandon or dismiss (routes map it to HTTP 400)."""


@dataclass
class PayResult:
    paid_gp: int
    finished: bool
    succeeded: bool | None


# ── Queries ──────────────────────────────────────────────────────────────

def grant_reached(entry: ClassEntry, cls: CharClass) -> bool:
    """Whether the class researches spells at the entry's level."""
    return cls.research is not None and entry.level >= cls.research.from_level


def active(spec: CharacterSpec) -> ResearchProject | None:
    """The unfinished project, if any (there is at most one)."""
    return next((p for p in spec.research if p.outcome == ""), None)


def cost(levels: list[int], weeks_per_level: int, gp_per_level: int) -> tuple[int, int]:
    """(weeks, gp) for spells of ``levels``: per level, summed."""
    total = sum(levels)
    return total * weeks_per_level, total * gp_per_level


def week_gp(gp: int, weeks: int, n: int) -> int:
    """The gold due in week ``n`` (1-based) of ``weeks``: the weeks sum to ``gp``."""
    return gp * n // weeks - gp * (n - 1) // weeks


def _class(spec: CharacterSpec, data: GameData, class_id: str) -> tuple[int, ClassEntry, CharClass]:
    for i, e in enumerate(spec.classes):
        if e.class_id == class_id:
            cls = data.classes.get(class_id)
            if cls is None:
                raise ResearchError(f"Unknown class {class_id!r}")
            return i, e, cls
    raise ResearchError(f"The character has no class {class_id!r}")


def _check_grant(entry: ClassEntry, cls: CharClass) -> None:
    if cls.research is None:
        raise ResearchError(f"A {cls.name} doesn't research spells")
    if not grant_reached(entry, cls):
        raise ResearchError(
            f"A {cls.name} researches spells from level {cls.research.from_level}")


def spell_options(spec: CharacterSpec, data: GameData, class_id: str) -> list[Spell]:
    """The listed spells (level 1 or more) the class could research now."""
    data = with_custom_spells(data, spec)
    _i, entry, cls = _class(spec, data, class_id)
    if not grant_reached(entry, cls):
        return []
    try:
        if spell_engine.caster_type_of(cls, data) not in ("arcane", "divine"):
            return []
    except spell_engine.SpellError:
        return []
    lists = set(cls.spell_lists)
    return sorted(
        (s for s in data.spells.values()
         if s.level >= 1 and lists & set(s.spell_lists)
         and spell_engine.add_refusal(entry, cls, data, spec.ruleset, s.id) is None),
        key=lambda s: (s.level, s.name))


def _failure_for(spell_id: str, spec: CharacterSpec, data: GameData) -> tuple[int, int]:
    roll_rules = data.game.research.failure
    fail = roll_rules.fail_at_or_below
    if is_custom(spell_id):
        cs = find_custom(spec, spell_id)
        if cs.fail_at_or_below is not None:
            fail = cs.fail_at_or_below
    return roll_rules.die, fail


def expected_terms(project: ResearchProject, spec: CharacterSpec,
                   data: GameData) -> tuple[int, int, int | None, int | None]:
    """The (weeks, gp, die, fail_at_or_below) the rules give ``project``:
    what ``start_spell`` / ``start_rewrite`` would set. Raises ``ResearchError``
    when a spell it names is unknown."""
    data = with_custom_spells(data, spec)
    try:
        levels = [data.spells[s].level for s in project.spell_ids]
    except KeyError as e:
        raise ResearchError(f"Unknown spell {e.args[0]!r}")
    rules = data.game.research
    if project.kind == "spell":
        weeks, gp = cost(levels, rules.weeks_per_level, rules.gp_per_level)
        try:
            die, fail = _failure_for(project.spell_ids[0], spec, data)
        except CustomSpellError as e:
            raise ResearchError(str(e))
        return weeks, gp, die, fail
    rw = rules.rewrite
    weeks, gp = cost(levels, rw.weeks_per_level, rw.gp_per_level)
    if rw.fails:
        return weeks, gp, rules.failure.die, rules.failure.fail_at_or_below
    return weeks, gp, None, None


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


# ── Starting ─────────────────────────────────────────────────────────────

def _spell_refusal(spec: CharacterSpec, data: GameData, entry: ClassEntry, cls: CharClass,
                   spell_id: str, *, in_campaign: bool) -> str | None:
    """Why ``spell_id`` can't be researched (or learned on the final week)."""
    custom = is_custom(spell_id)
    if custom:
        try:
            cs = find_custom(spec, spell_id)
        except CustomSpellError as e:
            return str(e)
        if cs.class_id != cls.id:
            return f"{cs.name} is a spell for another class"
        if cs.status == "declined" or not research_ready(cs, in_campaign=in_campaign):
            return f"{cs.name} needs the referee's approval before it is researched"
    else:
        spell = data.spells.get(spell_id)
        if spell is None:
            return f"Unknown spell {spell_id!r}"
        if spell.level < 1:
            return f"{spell.name} isn't researched (level {spell.level})"
    return spell_engine.add_refusal(entry, cls, data, spec.ruleset, spell_id, custom=custom)


def start_spell(spec: CharacterSpec, data: GameData, class_id: str, spell_id: str, *,
                in_campaign: bool) -> ResearchProject:
    """Begin researching ``spell_id`` for ``class_id`` (mutates ``spec``)."""
    data = with_custom_spells(data, spec)
    if active(spec) is not None:
        raise ResearchError("A research project is already under way")
    _i, entry, cls = _class(spec, data, class_id)
    _check_grant(entry, cls)
    refusal = _spell_refusal(spec, data, entry, cls, spell_id, in_campaign=in_campaign)
    if refusal is not None:
        raise ResearchError(refusal)
    rules = data.game.research
    weeks, gp = cost([data.spells[spell_id].level], rules.weeks_per_level, rules.gp_per_level)
    die, fail = _failure_for(spell_id, spec, data)
    project = ResearchProject(id=_new_id(), kind="spell", class_id=class_id,
                              spell_ids=[spell_id], weeks=weeks, gp=gp,
                              die=die, fail_at_or_below=fail)
    spec.research.append(project)
    return project


def _rewrite_refusal(spec: CharacterSpec, data: GameData, entry: ClassEntry, cls: CharClass,
                     spell_ids: list[str], language: str) -> str | None:
    if spell_engine.caster_type_of(cls, data) != "arcane":
        return f"A {cls.name} keeps no spell book to rewrite"
    if not spell_ids:
        return "Choose the spells to rewrite"
    if len(set(spell_ids)) != len(spell_ids):
        return "A spell book cannot list the same spell twice"
    for sid in spell_ids:
        spell = data.spells.get(sid)
        # A80: a caster rewrites every spell they learned, their own included
        if spell is None or not (is_custom(sid) or spell.spell_lists):
            return f"{sid!r} isn't a listed spell"
        if sid not in entry.spellbook:
            return f"{spell.name} isn't a spell the {cls.name} knows"
        if spell.level < 1:
            return f"{spell.name} isn't rewritten (level {spell.level})"
    try:
        ss.check_book_room(0, len(spell_ids), data, spec.ruleset)
    except ss.SpellSourceError as e:
        return str(e)
    if not language or language.casefold() not in ss.character_languages(spec, data):
        return "Write the book in a language the character knows"
    if data.game.research.rewrite.blank_book_item is not None and ss.blank_book(spec, data) is None:
        return "no blank spell book on your person"
    return None


def start_rewrite(spec: CharacterSpec, data: GameData, class_id: str, spell_ids: list[str], *,
                  book_name: str, language: str) -> ResearchProject:
    """Begin rewriting a lost book holding ``spell_ids`` (mutates ``spec``)."""
    data = with_custom_spells(data, spec)
    if active(spec) is not None:
        raise ResearchError("A research project is already under way")
    _i, entry, cls = _class(spec, data, class_id)
    refusal = _rewrite_refusal(spec, data, entry, cls, list(spell_ids), language)
    if refusal is not None:
        raise ResearchError(refusal)
    rw = data.game.research.rewrite
    weeks, gp = cost([data.spells[s].level for s in spell_ids], rw.weeks_per_level,
                     rw.gp_per_level)
    failure = data.game.research.failure
    project = ResearchProject(
        id=_new_id(), kind="rewrite", class_id=class_id, spell_ids=list(spell_ids),
        weeks=weeks, gp=gp,
        die=failure.die if rw.fails else None,
        fail_at_or_below=failure.fail_at_or_below if rw.fails else None,
        book_name=book_name.strip(), language=language.strip())
    spec.research.append(project)
    return project


# ── Paying ───────────────────────────────────────────────────────────────

def _project(spec: CharacterSpec, project_id: str) -> tuple[int, ResearchProject]:
    for i, p in enumerate(spec.research):
        if p.id == project_id:
            return i, p
    raise ResearchError("No such research project")


def pay_weeks(spec: CharacterSpec, data: GameData, project_id: str, weeks: int = 1,
              rng=None, *, in_campaign: bool = False, expected_done: int | None = None,
              book: str = "", book_name: str = "", language: str = "") -> PayResult:
    """Pay ``weeks`` more weeks of a project (mutates ``spec``).

    ``expected_done`` is the weeks the payer saw as done: a repeated payment
    (a double POST) no longer matches and is refused. When the payment would
    finish the project, the result is checked before any coin moves; then the
    failure die (if any) is rolled. ``book`` / ``book_name`` / ``language``
    name the book a researched spell is written into where the game caps its
    books (A74; ``spell_sources.book_target``)."""
    data = with_custom_spells(data, spec)
    idx, p = _project(spec, project_id)
    if p.outcome:
        raise ResearchError("That project is finished")
    if expected_done is not None and expected_done != p.weeks_done:
        raise ResearchError("That week is already paid")
    remaining = p.weeks - p.weeks_done
    if not 1 <= weeks <= remaining:
        raise ResearchError(f"Pay 1 to {remaining} week(s)")
    _ci, entry, cls = _class(spec, data, p.class_id)
    finishing = p.weeks_done + weeks == p.weeks
    target = blank = None
    if finishing:
        if p.kind == "spell":
            spell_id = p.spell_ids[0]
            if is_custom(spell_id):
                try:
                    cs = find_custom(spec, spell_id)
                except CustomSpellError as e:
                    raise ResearchError(str(e))
                # the start's own test (_spell_refusal): outside a campaign
                # the player's word is enough, as for write and edit
                if cs.status == "declined" or not research_ready(cs, in_campaign=in_campaign):
                    raise ResearchError(
                        f"{cs.name} can't be learned: it isn't approved by the referee")
            refusal = spell_engine.add_refusal(entry, cls, data, spec.ruleset, spell_id,
                                               custom=is_custom(spell_id))
            if refusal is not None:
                raise ResearchError(refusal)
            if ss.learning_writes_book(cls, data, spec.ruleset):
                try:
                    target = ss.book_target(spec, data, book, spell_id, language=language)
                except ss.SpellSourceError as e:
                    raise ResearchError(str(e))
        else:
            refusal = _rewrite_refusal(spec, data, entry, cls, p.spell_ids, p.language)
            if refusal is not None:
                raise ResearchError(refusal)
            blank = ss.blank_book(spec, data)
    first = p.weeks_done + 1
    gp = sum(week_gp(p.gp, p.weeks, n) for n in range(first, first + weeks))
    try:
        shop.spend_cp_stash_then_person(spec, gp * 100)
    except shop.InsufficientFunds:
        raise ResearchError(
            f"This costs {gp:,}gp; there isn't enough coin stashed and carried.")
    update: dict = {"weeks_done": p.weeks_done + weeks, "gp_paid": p.gp_paid + gp}
    succeeded = None
    if finishing:
        rolled = None
        if p.die is not None:
            with labelled("Research"):
                rolled = roll(f"1d{p.die}", rng)
        succeeded = rolled is None or rolled > (p.fail_at_or_below or 0)
        update.update(outcome="succeeded" if succeeded else "failed", roll=rolled)
        if succeeded and p.kind == "spell":
            spell_id = p.spell_ids[0]
            spec.classes[_ci] = entry.model_copy(
                update={"spellbook": [*entry.spellbook, spell_id]})
            if target is not None:
                ss.write_into_book(spec, data, spell_id, target, name=book_name,
                                   language=language)
                if book == ss.NEW_BOOK:
                    update.update(book_name=book_name.strip(), language=language.strip())
        elif succeeded:
            new = ss.new_spell_source("spellbook", "arcane", list(p.spell_ids), data,
                                      name=p.book_name, language=p.language,
                                      ruleset=spec.ruleset)
            if blank is not None:
                storage.consume_item(spec, blank.instance_id, data=data)
            new.location = storage.landing_location_for(spec, "spell_sources", new, data)
            spec.spell_sources.append(new)
    spec.research[idx] = p.model_copy(update=update)
    return PayResult(paid_gp=gp, finished=finishing, succeeded=succeeded)


# ── Ending ───────────────────────────────────────────────────────────────

def abandon(spec: CharacterSpec, project_id: str) -> None:
    """Drop an unfinished project; the gold already paid is spent."""
    _i, p = _project(spec, project_id)
    if p.outcome:
        raise ResearchError("That project is finished: dismiss it instead")
    spec.research = [q for q in spec.research if q.id != project_id]


def dismiss(spec: CharacterSpec, project_id: str) -> None:
    """Clear a finished project from the sheet."""
    _i, p = _project(spec, project_id)
    if not p.outcome:
        raise ResearchError("That project is still under way")
    spec.research = [q for q in spec.research if q.id != project_id]
