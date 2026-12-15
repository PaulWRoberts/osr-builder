"""A player's own spells (phase 3r, PB p134 "Creating New Spells", DPB p78).

A player writes a spell for one of their research classes; it lives on the
character (``CharacterSpec.custom_spells``), never in the game pack. For that
character only, ``with_custom_spells`` overlays each one on ``data.spells`` as
an ordinary ``Spell`` on no spell list, so the existing spell engine can know,
memorise and cast it once research (Task 4) adds it to a spell book.

Outside a campaign the player's word is enough: a spell is ``approved`` at
once. In a campaign it is ``proposed`` until the referee approves (setting its
level and failure chance) or declines it. A spell can be edited or deleted only
while it isn't learned and no unfinished research project names it.

Player text is never HTML: ``as_spell`` passes the description through
``markdown_inert`` so the sheet's Markdown renderer shows it as text.
"""
from __future__ import annotations

import dataclasses
import html
import re
import uuid

from pydantic import ValidationError

from aose.data.loader import GameData
from aose.engine import spells as spell_engine
from aose.models import CharacterSpec, CharClass, Spell
from aose.models.omit import full_dump
from aose.models.research import CUSTOM_SPELL_PREFIX, CustomSpell


class CustomSpellError(ValueError):
    """A refused write, edit, delete or ruling (routes map it to HTTP 400)."""


# ── Safe text ─────────────────────────────────────────────────────────────

_MD_PUNCT = re.compile(r"([\\`*_{}\[\]()#+\-.!|~:>=])")
_MD_UNESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|~:>=])")


def markdown_inert(text: str) -> str:
    """Player text that md() shows as text: HTML-escaped (``<``, ``>``, ``&``;
    quotes need no escaping in HTML text, and an entity such as ``&#x27;``
    would have its ``#`` backslash-escaped into visible junk), then every
    Markdown metacharacter backslash-escaped (no links, images, headings or
    markup survive)."""
    return _MD_PUNCT.sub(lambda m: "\\" + m.group(1), html.escape(text, quote=False))


def inert_to_text(text: str) -> str:
    """The plain text ``markdown_inert`` encoded, for a surface that shows
    descriptions as text rather than Markdown (the Jinja campaign sheet, which
    escapes it again). Game-data text holds no backslash escapes or entities,
    so it comes back unchanged."""
    return html.unescape(_MD_UNESCAPE.sub(r"\1", text))


# ── Queries ───────────────────────────────────────────────────────────────

def is_custom(spell_id: str) -> bool:
    return spell_id.startswith(CUSTOM_SPELL_PREFIX)


def max_level(cls: CharClass) -> int:
    """The highest spell level in the class's progression (0: none)."""
    levels = [lvl for row in cls.progression.values() if row.spell_slots
              for lvl, n in row.spell_slots.items() if n > 0]
    return max(levels, default=0)


def as_spell(cs: CustomSpell, data: GameData) -> Spell:
    core = data.game.core_source
    return Spell(
        id=cs.id, name=cs.name, level=cs.level, spell_lists=[],
        source=core, core_source=core,
        range=cs.range, duration=cs.duration,
        description=markdown_inert(cs.description),
        reversible=cs.reversible, reverse_name=cs.reverse_name or None,
    )


def with_custom_spells(data: GameData, spec: CharacterSpec) -> GameData:
    """``data`` with ``spec``'s own spells overlaid on ``data.spells`` (the
    same object when it has none). Idempotent: an overlay replaces itself."""
    if not spec.custom_spells:
        return data
    overlay = {cs.id: as_spell(cs, data) for cs in spec.custom_spells}
    return dataclasses.replace(data, spells={**data.spells, **overlay})


def find(spec: CharacterSpec, custom_id: str) -> CustomSpell:
    for cs in spec.custom_spells:
        if cs.id == custom_id:
            return cs
    raise CustomSpellError("No such spell")


def learned(spec: CharacterSpec, cs: CustomSpell) -> bool:
    """True while the spell is in any class's spell book or any slot."""
    return any(cs.id in e.spellbook or any(s.spell_id == cs.id for s in e.slots)
               for e in spec.classes)


def written(spec: CharacterSpec, cs: CustomSpell) -> bool:
    """True while any spell book or scroll the character holds has the spell
    written in it (A74: a researched spell goes into a book; forgetting it
    leaves the book as it is)."""
    return any(e.spell_id == cs.id for s in spec.spell_sources for e in s.entries)


def in_research(spec: CharacterSpec, custom_id: str) -> bool:
    """True while an unfinished research project names the spell."""
    return any(p.outcome == "" and custom_id in p.spell_ids for p in spec.research)


def research_ready(cs: CustomSpell, *, in_campaign: bool) -> bool:
    """Whether research may start: outside a campaign always; in one only once
    a referee has approved the spell."""
    return not in_campaign or (cs.status == "approved" and cs.approved_by != "")


# ── Checks shared by write and edit ───────────────────────────────────────

def _entry(spec: CharacterSpec, class_id: str):
    for e in spec.classes:
        if e.class_id == class_id:
            return e
    raise CustomSpellError(f"The character has no class {class_id!r}")


def _check_class(spec: CharacterSpec, data: GameData, class_id: str):
    entry = _entry(spec, class_id)
    cls = data.classes.get(class_id)
    if cls is None:
        raise CustomSpellError(f"Unknown class {class_id!r}")
    if cls.research is None:
        raise CustomSpellError(f"A {cls.name} can't research new spells")
    if entry.level < cls.research.from_level:
        raise CustomSpellError(
            f"A {cls.name} researches new spells from level {cls.research.from_level}")
    try:
        ctype = spell_engine.caster_type_of(cls, data)
    except spell_engine.SpellError as e:
        raise CustomSpellError(str(e))
    if ctype not in ("arcane", "divine"):
        raise CustomSpellError(f"A {cls.name} doesn't cast arcane or divine spells")
    return entry, cls


def _check_level(cls: CharClass, level: int, data: GameData) -> None:
    top = max_level(cls)
    if not 1 <= level <= top:
        raise CustomSpellError(
            f"A {cls.name}'s spells are {data.game.terms.spell_level} 1 to {top}")


def _spell_names(spec: CharacterSpec, data: GameData, *, exclude: str = "") -> set[str]:
    """Names (case-folded) of the character's own spells and the spells its
    classes know."""
    names = {cs.name.casefold() for cs in spec.custom_spells if cs.id != exclude}
    shown = with_custom_spells(data, spec)
    for entry in spec.classes:
        cls = shown.classes.get(entry.class_id)
        if cls is None:
            continue
        try:
            known = spell_engine.known_spells(entry, cls, shown, spec.ruleset)
        except spell_engine.SpellError:
            continue
        names |= {s.name.casefold() for s in known if s.id != exclude}
    return names


def _check_fields(spec, data, cls, *, name, level, reversible, reverse_name,
                  exclude: str = "") -> None:
    _check_level(cls, level, data)
    if not name.strip():
        raise CustomSpellError("A spell needs a name")
    if name.strip().casefold() in _spell_names(spec, data, exclude=exclude):
        raise CustomSpellError(f"The character already has a spell named {name.strip()!r}")
    if reverse_name and not reversible:
        raise CustomSpellError("Only a reversible spell has a reverse name")


_LABELS = {"name": "Name", "range": "Range", "duration": "Duration",
           "description": "Description", "reverse_name": "Reversed name", "level": "Level"}


def _build(**fields) -> CustomSpell:
    try:
        return CustomSpell(**fields)
    except ValidationError as e:   # lengths and bounds: name the field and its limit
        error = e.errors()[0]
        field = str(error["loc"][0]) if error.get("loc") else ""
        label = _LABELS.get(field, field.replace("_", " ").capitalize() or "Spell")
        limit = (error.get("ctx") or {}).get("max_length")
        if error["type"] == "string_too_long" and limit is not None:
            raise CustomSpellError(f"{label} is at most {limit} characters") from None
        raise CustomSpellError(f"{label}: {error['msg']}") from None


def _refuse_if_locked(spec: CharacterSpec, cs: CustomSpell, what: str) -> None:
    if learned(spec, cs):
        raise CustomSpellError(f"{cs.name} is learned: it can't be {what}")
    if written(spec, cs):
        raise CustomSpellError(f"{cs.name} is written in a spell book: it can't be {what}")
    if in_research(spec, cs.id):
        raise CustomSpellError(f"{cs.name} is being researched: it can't be {what}")


# ── Mutators (on ``spec`` in place) ───────────────────────────────────────

def write(spec: CharacterSpec, data: GameData, class_id: str, *, name: str, level: int,
          description: str, range: str = "", duration: str = "",
          reversible: bool = False, reverse_name: str = "",
          in_campaign: bool) -> CustomSpell:
    """A new spell for ``class_id``: approved outside a campaign, proposed in one."""
    _entry_, cls = _check_class(spec, data, class_id)
    _check_fields(spec, data, cls, name=name, level=level,
                  reversible=reversible, reverse_name=reverse_name)
    cs = _build(id=CUSTOM_SPELL_PREFIX + uuid.uuid4().hex[:12], class_id=class_id,
                name=name.strip(), level=level, range=range.strip(),
                duration=duration.strip(), description=description.strip(),
                reversible=reversible, reverse_name=reverse_name.strip(),
                status="proposed" if in_campaign else "approved")
    spec.custom_spells.append(cs)
    return cs


_EDITABLE = {"name", "level", "description", "range", "duration", "reversible", "reverse_name"}


def edit(spec: CharacterSpec, data: GameData, custom_id: str, *, in_campaign: bool,
         **fields) -> CustomSpell:
    """Change a spell's text or level, with ``write``'s checks. The referee's
    ruling is cleared: in a campaign the spell is proposed again."""
    unknown = set(fields) - _EDITABLE
    if unknown:
        raise CustomSpellError(f"Can't edit {', '.join(sorted(unknown))}")
    cs = find(spec, custom_id)
    _refuse_if_locked(spec, cs, "edited")
    _entry_, cls = _check_class(spec, data, cs.class_id)
    merged = {**full_dump(cs), **fields}
    for key in ("name", "description", "range", "duration", "reverse_name"):
        merged[key] = str(merged[key]).strip()
    _check_fields(spec, data, cls, name=merged["name"], level=merged["level"],
                  reversible=merged["reversible"], reverse_name=merged["reverse_name"],
                  exclude=cs.id)
    merged.update(status="proposed" if in_campaign else "approved",
                  approved_by="", referee_note="", fail_at_or_below=None)
    new = _build(**merged)
    spec.custom_spells = [new if c.id == cs.id else c for c in spec.custom_spells]
    return new


def delete(spec: CharacterSpec, custom_id: str) -> None:
    cs = find(spec, custom_id)
    _refuse_if_locked(spec, cs, "deleted")
    spec.custom_spells = [c for c in spec.custom_spells if c.id != custom_id]


def approve(spec: CharacterSpec, data: GameData, custom_id: str, *, by: str,
            level: int | None = None, fail_at_or_below: int | None = None,
            note: str = "") -> CustomSpell:
    """The referee's approval: the spell's level and, optionally, a failure
    chance at least the game's minimum."""
    if not by:
        raise CustomSpellError("An approval names the referee")
    cs = find(spec, custom_id)
    _refuse_if_locked(spec, cs, "approved")
    cls = data.classes.get(cs.class_id)
    if cls is None:
        raise CustomSpellError(f"Unknown class {cs.class_id!r}")
    new_level = cs.level if level is None else level
    _check_level(cls, new_level, data)
    if fail_at_or_below is not None:
        roll = data.game.research.failure
        if not roll.fail_at_or_below <= fail_at_or_below <= roll.die - 1:
            raise CustomSpellError(
                f"The failure chance is {roll.fail_at_or_below} to {roll.die - 1} on d{roll.die}")
    new = _build(**{**full_dump(cs), "level": new_level,
                    "fail_at_or_below": fail_at_or_below, "status": "approved",
                    "approved_by": by, "referee_note": note.strip()})
    spec.custom_spells = [new if c.id == cs.id else c for c in spec.custom_spells]
    return new


def decline(spec: CharacterSpec, custom_id: str, *, by: str, note: str = "") -> CustomSpell:
    """The referee's refusal, with a note for the player."""
    if not by:
        raise CustomSpellError("A ruling names the referee")
    cs = find(spec, custom_id)
    _refuse_if_locked(spec, cs, "declined")
    new = _build(**{**full_dump(cs), "status": "declined", "approved_by": "",
                    "fail_at_or_below": None, "referee_note": note.strip()})
    spec.custom_spells = [new if c.id == cs.id else c for c in spec.custom_spells]
    return new
