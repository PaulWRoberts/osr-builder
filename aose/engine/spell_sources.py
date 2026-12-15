"""Spell books & scrolls — the cycle-free core for owned spell documents.

A ``SpellSource`` is a physical document (spell book or scroll) with custom
contents.  This module validates contents, adds/removes documents, expends a
scroll spell on cast, runs the study (copy-from-source) attempt the game's
``spell_books.study`` describes, and writes a newly learned spell into a book
where the game caps its spell books (A74, DPB p78).

Imports only models + the data loader + the dice/spells/ability/storage engines
(like ``engine/ammo.py``); nothing imports it back.  A failed study is marked on
the source entry (``failure_scope`` "source", OSE) or on the class entry's
``study_failed`` (``failure_scope`` "level", Dolmenwood).
"""
from __future__ import annotations

import random
import uuid
from collections.abc import Collection
from typing import Literal, Optional

from aose.data.loader import GameData
from aose.engine import ability_mods
from aose.engine import languages as lang_engine
from aose.engine import spells as spell_engine
from aose.engine import storage
from aose.engine.spells import DEMOTED_READ_MAGIC_IDS, READ_MAGIC_CANTRIP_ID

READ_MAGIC_IDS = DEMOTED_READ_MAGIC_IDS | {READ_MAGIC_CANTRIP_ID}
from aose.engine.dice import roll
from aose.models.research import CUSTOM_SPELL_PREFIX
from aose.models import (
    CharClass, CharacterSpec, ClassEntry, ItemInstance, RuleSet, Spell, SpellSource,
    SpellSourceEntry,
)

Kind = Literal["spellbook", "scroll"]
CasterType = Literal["arcane", "divine"]

# The AOSE Magic Scrolls table tops out at 7 spells per scroll (spell books hold
# at most the game's ``spell_books.capacity``; OSE's are uncapped).
MAX_SCROLL_SPELLS = 7


class SpellSourceError(ValueError):
    """All spell-document validation / mutation errors (routes map to HTTP 400)."""


def _spell_caster_type(spell: Spell, data: GameData) -> CasterType | None:
    """The caster type a spell belongs to via its lists (arcane/divine).  None
    if it is on no known list."""
    for list_id in spell.spell_lists:
        sl = data.spell_lists.get(list_id)
        if sl is not None:
            return sl.caster_type
    return None


def book_capacity(data: GameData, ruleset: RuleSet | None = None) -> int | None:
    """The most spells one spell book holds in this game for a character
    under ``ruleset``; None: unlimited (OSE, or Simple spell books, DPB p78:
    one book holds every spell learned)."""
    if ruleset is not None and ruleset.simple_spell_books:
        return None
    return data.game.spell_books.capacity


def check_book_room(have: int, adding: int, data: GameData,
                    ruleset: RuleSet | None = None) -> None:
    """Raise ``SpellSourceError`` unless a spell book already holding ``have``
    spells has room for ``adding`` more (the game's ``spell_books.capacity``,
    lifted by Simple spell books). Every path that writes spells into a book
    calls this, with the character's ruleset. A book filled past the
    capacity under the rule stays readable when it is switched off, but takes
    no more."""
    cap = book_capacity(data, ruleset)
    if cap is not None and have + adding > cap:
        raise SpellSourceError(f"a spell book holds at most {cap} spells")


def new_spell_source(kind: Kind, caster_type: CasterType, spell_ids: list[str],
                     data: GameData, name: str = "",
                     list_id: str | None = None,
                     language: str = "Common", author: str = "",
                     reversed: list[bool] | None = None,
                     ruleset: RuleSet | None = None) -> SpellSource:
    """Build a validated SpellSource (a book's size checked under ``ruleset``).

    Spellbooks are coerced to ``arcane``.  Every spell must exist and match
    ``caster_type`` (or, when ``list_id`` is given, be on that exact list).
    Scrolls may list the same spell more than once (each entry is one charge);
    spell books may not.  ``language`` is stored for divine scrolls (default
    Common).  No spell-level filter — a document may hold spells of any level.
    ``reversed`` (parallel to ``spell_ids``) marks entries written in their
    reversed form; only reversible spells may be."""
    if kind == "spellbook":
        caster_type = "arcane"
    if not spell_ids:
        raise SpellSourceError("a spell book / scroll must contain at least one spell")
    if kind == "scroll" and len(spell_ids) > MAX_SCROLL_SPELLS:
        raise SpellSourceError(f"a scroll holds at most {MAX_SCROLL_SPELLS} spells")
    if kind == "spellbook" and len(set(spell_ids)) != len(spell_ids):
        raise SpellSourceError("a spell book cannot list the same spell twice")
    if kind == "spellbook":
        check_book_room(0, len(spell_ids), data, ruleset)
    flags = list(reversed or [])
    if flags and len(flags) != len(spell_ids):
        raise SpellSourceError("reversed flags must match the spells one for one")
    flags = flags or [False] * len(spell_ids)
    for sid, rev in zip(spell_ids, flags):
        spell = data.spells.get(sid)
        if spell is None:
            raise SpellSourceError(f"Unknown spell {sid!r}")
        if list_id is not None:
            if list_id not in spell.spell_lists:
                raise SpellSourceError(f"{sid!r} is not on spell list {list_id!r}")
        elif (_spell_caster_type(spell, data) != caster_type
              and not (kind == "spellbook" and not spell.spell_lists
                       and sid.startswith(CUSTOM_SPELL_PREFIX))):
            # A player's own spell (on no list) may be written into a book by
            # research (A74); every other spell must match by its lists.
            raise SpellSourceError(f"{sid!r} is not a {caster_type} spell")
        if rev and not spell.reversible:
            raise SpellSourceError(f"{spell.name} has no reversed form")
    return SpellSource(
        instance_id=uuid.uuid4().hex,
        kind=kind, caster_type=caster_type, name=name.strip(),
        author=author.strip(),
        language=language.strip() or "Common",
        entries=[SpellSourceEntry(spell_id=sid, reversed=rev)
                 for sid, rev in zip(spell_ids, flags)],
    )


def add_spell_source(sources: list[SpellSource], kind: Kind, caster_type: CasterType,
                     spell_ids: list[str], data: GameData, name: str = "",
                     list_id: str | None = None,
                     language: str = "Common", author: str = "",
                     reversed: list[bool] | None = None) -> list[SpellSource]:
    """Add-only append (GM grant / loot); no gold."""
    return [*sources,
            new_spell_source(kind, caster_type, spell_ids, data, name, list_id,
                             language, author, reversed)]


def new_grimoire_source(catalog_id: str, data: GameData) -> SpellSource:
    """The spell book a premade ``Grimoire`` (data.items) lands as: its name,
    author, language and spells, linked back by ``catalog_id`` for its
    description and magical property."""
    from aose.models import Grimoire
    item = data.items.get(catalog_id)
    if not isinstance(item, Grimoire):
        raise SpellSourceError(f"{catalog_id!r} is not a grimoire")
    rev = set(item.reversed_spell_ids)
    src = new_spell_source("spellbook", "arcane", list(item.spell_ids), data,
                           item.name, language=item.language, author=item.author,
                           reversed=[sid in rev for sid in item.spell_ids])
    return src.model_copy(update={"catalog_id": item.id})


def roll_starting_book(cls: CharClass, rng: random.Random | None = None) -> int:
    """Roll 1d(number of books) for a class's premade starting spell book
    (DPB p72); returns the 0-based index of the book rolled."""
    books = cls.starting_spell_books
    if books is None:
        raise SpellSourceError(f"{cls.id!r} has no starting spell books")
    return roll(f"1d{len(books.books)}", rng) - 1


def starting_book_source(cls: CharClass, index: int, data: GameData) -> SpellSource:
    """The carried spell book a class's premade starting book ``index``
    (0-based) lands as: the book's name and spells, in its language."""
    books = cls.starting_spell_books
    if books is None:
        raise SpellSourceError(f"{cls.id!r} has no starting spell books")
    if not 0 <= index < len(books.books):
        raise SpellSourceError(f"{cls.id!r} has no starting spell book {index + 1}")
    book = books.books[index]
    return new_spell_source("spellbook", "arcane", list(book.spell_ids), data,
                            book.name, language=books.language)


def _index(sources: list[SpellSource], instance_id: str) -> int:
    for i, s in enumerate(sources):
        if s.instance_id == instance_id:
            return i
    raise SpellSourceError(f"No spell document with id {instance_id!r}")


def remove_spell_source(sources: list[SpellSource], instance_id: str) -> list[SpellSource]:
    idx = _index(sources, instance_id)
    return [*sources[:idx], *sources[idx + 1:]]


def cast_from_scroll(sources: list[SpellSource], instance_id: str,
                     spell_id: str, reversed: bool = False) -> list[SpellSource]:
    """Expend one spell from a scroll: remove an entry of that spell written in
    that form (normal or ``reversed``).  If the scroll empties,
    drop the whole document (the parchment is now blank).  Validates document
    integrity only — caller checks caster-type usability via ``can_cast_scroll``."""
    idx = _index(sources, instance_id)
    src = sources[idx]
    if src.kind != "scroll":
        raise SpellSourceError("only scrolls can be cast from")
    pos = next((i for i, e in enumerate(src.entries)
                if e.spell_id == spell_id and e.reversed == reversed), None)
    if pos is None:
        form = " (reversed)" if reversed else ""
        raise SpellSourceError(f"{spell_id!r}{form} is not on this scroll")
    remaining = [e for i, e in enumerate(src.entries) if i != pos]
    if not remaining:
        return [*sources[:idx], *sources[idx + 1:]]
    updated = src.model_copy(update={"entries": remaining})
    return [*sources[:idx], updated, *sources[idx + 1:]]


def character_caster_types(spec: CharacterSpec, data: GameData) -> set[str]:
    """The caster types the character can use (across all class entries)."""
    out: set[str] = set()
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is None or entry.level < cls.magic_item_min_level:
            continue
        ctype = spell_engine.caster_type_of(cls, data)
        if ctype is not None:
            out.add(ctype)
    return out


def character_languages(spec: CharacterSpec, data: GameData) -> set[str]:
    """Case-folded set of the character's known language tokens (language ids;
    OSE's legacy display names such as "Common" fold to the same token)."""
    race = data.races.get(spec.race_id)
    alignment = lang_engine.tongue_alignment(spec.alignment, spec.ruleset)
    if alignment not in data.languages.alignment:      # a game with no alignment tongues
        alignment = None
    if race is None:
        langs = [*([lang_engine.alignment_language(alignment, data.languages)]
                   if alignment is not None else []),
                 *spec.languages]
    else:
        langs = lang_engine.known_languages(
            spec.languages, race, alignment, data.languages,
            granted=lang_engine.granted_languages(spec, data),
        )
    return {l.casefold() for l in langs}


def scroll_cast_block_reason(source: SpellSource, spec: CharacterSpec,
                             data: GameData) -> str | None:
    """None when the scroll spell is castable now; otherwise a short reason.

    Arcane scrolls need a matching caster AND to have been deciphered
    (``unlocked``).  Divine scrolls need a matching caster AND knowledge of the
    scroll's ``language``.  Spell books are never castable."""
    if source.location.kind != "carried":
        return "not on your person"
    if source.kind != "scroll":
        return "not a scroll"
    if source.caster_type not in character_caster_types(spec, data):
        return f"not a {source.caster_type} caster"
    if source.caster_type == "arcane":
        return None if source.unlocked else "needs Read Magic"
    if not reads_language(source.language, character_languages(spec, data), data):
        return f"can't read {source.language}"
    return None


def reads_language(language: str, languages: Collection[str], data: GameData) -> bool:
    """Whether a document in ``language`` (a language id, or OSE's legacy
    display name) is readable by someone knowing ``languages`` (case-folded
    ids, as ``character_languages`` returns): its token, or the display name
    of one of those ids, matches."""
    token = language.casefold()
    if token in languages:
        return True
    return token in {name.casefold() for lid, name in data.languages.names.items()
                     if lid.casefold() in languages}


def to_hand(spec: CharacterSpec, source: SpellSource) -> bool:
    """Whether a document is on the character's person: carried, or in a
    container the character carries (as ``features.on_person`` treats items).
    A book stowed in a carried backpack (slot encumbrance) is to hand."""
    loc = source.location
    if loc.kind == "carried":
        return True
    if loc.kind != "container":
        return False
    return any(c.instance_id == loc.id and c.location.kind == "carried"
               for c in spec.containers)


def can_cast_scroll(source: SpellSource, spec: CharacterSpec, data: GameData) -> bool:
    """True when the scroll spell is castable now (see ``scroll_cast_block_reason``)."""
    return scroll_cast_block_reason(source, spec, data) is None


def ready_read_magic_slot(spec: CharacterSpec, data: GameData) -> tuple[int, int] | None:
    """(class index, slot index) of a memorized, not-yet-spent Read Magic slot in
    any arcane class, or None. Used to decipher an arcane scroll."""
    for ci, entry in enumerate(spec.classes):
        cls = data.classes.get(entry.class_id)
        if cls is None or spell_engine.caster_type_of(cls, data) != "arcane":
            continue
        for si, slot in enumerate(entry.slots):
            if not slot.spent and slot.spell_id in READ_MAGIC_IDS:
                return ci, si
    return None


def decipher_source(spec: CharacterSpec, data: GameData, instance_id: str
                    ) -> tuple[list[ClassEntry], list[SpellSource]]:
    """Decipher an arcane document with Read Magic: spend a memorized Read Magic
    cast and mark the document ``unlocked``.  Applies to arcane scrolls (magical
    script) and arcane spell books (a captured grimoire only its owner can read
    unaided).  Returns updated (classes, spell_sources); inputs are not mutated.
    Raises if the document is not an un-deciphered arcane source, or no Read Magic
    is memorized."""
    idx = _index(spec.spell_sources, instance_id)
    src = spec.spell_sources[idx]
    if src.location.kind != "carried":
        raise SpellSourceError("you must be carrying the document to read it")
    if src.caster_type != "arcane":
        raise SpellSourceError("only arcane documents are deciphered with Read Magic")
    if src.unlocked:
        raise SpellSourceError("this document is already deciphered")
    found = ready_read_magic_slot(spec, data)
    if found is None:
        raise SpellSourceError("no memorized Read Magic available to read the scroll")
    ci, si = found
    classes = list(spec.classes)
    classes[ci] = spell_engine.cast_slot(classes[ci], si)
    new_src = src.model_copy(update={"unlocked": True})
    sources = [*spec.spell_sources[:idx], new_src, *spec.spell_sources[idx + 1:]]
    return classes, sources


def study_available(ruleset: RuleSet, data: GameData) -> bool:
    """Whether this character may study (copy) spells from documents at all:
    the game's ``study.requires_rule`` is unset (Dolmenwood) or on (OSE's
    Advanced Spell Book rule)."""
    rule = data.game.spell_books.study.requires_rule
    return rule is None or bool(getattr(ruleset, rule, False))


def study_barred(entry: ClassEntry, spell_id: str) -> bool:
    """A spell whose study failed at this Level or later (``failure_scope``
    "level"): it can't be studied again from any book until the next Level."""
    return entry.study_failed.get(spell_id, 0) >= entry.level


def copyable_spell_ids(source: SpellSource, entry: ClassEntry, cls: CharClass,
                       data: GameData, ruleset=None,
                       languages: Collection[str] | None = None,
                       to_hand: bool | None = None) -> set[str]:
    """Spell ids in ``source`` an arcane caster may attempt to study (copy)
    right now: to hand, arcane, spell arcane-learnable for this class (on-list,
    accessible level — including level-0 cantrips when the rule is on — not
    already known), not marked ``copy_failed`` on this source and not barred
    by an earlier failure (``study_barred``).

    ``to_hand``, when given, replaces the "carried" test (a book in a carried
    container is to hand; see ``to_hand``).  With a ``ruleset``, nothing is
    studiable unless ``study_available``.  Where the game's ``study`` says so,
    scrolls aren't studied (``from_scrolls``) and a document must be in a
    language the caster reads (``language_gate``, when ``languages`` is given)
    unless magic unlocked it; only Read Magic (OSE's ids) unlocks one today.

    Arcane *scrolls* additionally require ``unlocked`` (the magical script is
    unreadable until Read Magic is used).  Spell books can be read freely by
    their owner — no decipher step is needed before copying."""
    study = data.game.spell_books.study
    if not (source.location.kind == "carried" if to_hand is None else to_hand):
        return set()
    if ruleset is not None and not study_available(ruleset, data):
        return set()
    if source.caster_type != "arcane":
        return set()
    if source.kind == "scroll" and (not study.from_scrolls or not source.unlocked):
        return set()
    if (study.language_gate and languages is not None and not source.unlocked
            and not reads_language(source.language, languages, data)):
        return set()
    learnable = {s.id for s in spell_engine.learnable_spells(entry, cls, data, ruleset)}
    return {
        e.spell_id for e in source.entries
        if not e.copy_failed and e.spell_id in learnable
        and not study_barred(entry, e.spell_id)
    }


def copy_spell(entry: ClassEntry, cls: CharClass, data: GameData, ruleset,
               int_score: int, sources: list[SpellSource], instance_id: str,
               spell_id: str, rng: Optional[random.Random] = None,
               languages: Collection[str] | None = None,
               to_hand: bool | None = None,
               ) -> tuple[ClassEntry, list[SpellSource], bool]:
    """Attempt to study (copy) ``spell_id`` from the source into the arcane
    caster's learned spells, as the game's ``spell_books.study`` says.

    Validates: studying is available (``study_available``: OSE's Advanced
    rule); the spell is studiable from this source now (``copyable_spell_ids``,
    with ``languages`` and ``to_hand``).  Rolls the ``check``: OSE's 1d100 vs
    ``spells.copy_chance_for_int``, or the game's ability check on INT
    (``ability_mods.ability_check``, DPB p144):
      success -> append to ``entry.spellbook``; source unchanged.
      failure, ``failure_scope`` "source" -> set ``copy_failed`` on this
        source's entry; spellbook unchanged (OSE).
      failure, "level" -> ``entry.study_failed[spell_id] = entry.level``: the
        spell is barred from every book until the next Level (DPB p78).
    Returns ``(entry, sources, success)`` — neither input is mutated."""
    if not study_available(ruleset, data):
        raise SpellSourceError("copying from a source requires the Advanced Spell Book rule")
    study = data.game.spell_books.study
    idx = _index(sources, instance_id)
    src = sources[idx]
    if spell_id not in copyable_spell_ids(src, entry, cls, data, ruleset,
                                          languages=languages, to_hand=to_hand):
        raise SpellSourceError(
            f"{spell_id!r} cannot be copied from this source "
            "(wrong type, not castable yet, already known, or already failed here)"
        )
    if study.check == "ability_check":
        if data.game.ability_check is None:
            raise SpellSourceError("this game has no ability check to study with")
        _die, success = ability_mods.ability_check(int_score, data.game.ability_check, rng)
    else:
        chance = spell_engine.copy_chance_for_int(int_score)
        success = roll("1d100", rng) <= chance
    if success:
        new_entry = entry.model_copy(update={"spellbook": [*entry.spellbook, spell_id]})
        return new_entry, list(sources), True
    if study.failure_scope == "level":
        barred = entry.model_copy(
            update={"study_failed": {**entry.study_failed, spell_id: entry.level}})
        return barred, list(sources), False
    new_entries = [
        e.model_copy(update={"copy_failed": True}) if e.spell_id == spell_id else e
        for e in src.entries
    ]
    new_src = src.model_copy(update={"entries": new_entries})
    return entry, [*sources[:idx], new_src, *sources[idx + 1:]], False


def study_spell(spec: CharacterSpec, data: GameData, class_index: int, instance_id: str,
                spell_id: str, rng: Optional[random.Random] = None) -> bool:
    """Study ``spell_id`` from a held book or scroll for ``spec.classes
    [class_index]`` (:func:`copy_spell`, mutating ``spec``). Under Simple
    spell books a learned spell is also copied into :func:`the_book` when it
    is to hand and doesn't hold it (DPB p78; no capacity). Returns success."""
    from aose.engine.magic import effective_abilities
    from aose.models import Ability
    entry = spec.classes[class_index]
    source = next((s for s in spec.spell_sources if s.instance_id == instance_id), None)
    new_entry, sources, success = copy_spell(
        entry, data.classes[entry.class_id], data, spec.ruleset,
        effective_abilities(spec, data)[Ability.INT], spec.spell_sources, instance_id,
        spell_id, rng=rng, languages=character_languages(spec, data),
        to_hand=to_hand(spec, source) if source is not None else None)
    spec.classes[class_index] = new_entry
    spec.spell_sources = sources
    if success and spec.ruleset.simple_spell_books:
        book = the_book(spec, data)
        if (book is not None and book.instance_id != instance_id
                and all(e.spell_id != spell_id for e in book.entries)):
            idx = _index(spec.spell_sources, book.instance_id)
            spec.spell_sources[idx] = book.model_copy(update={
                "entries": [*book.entries, SpellSourceEntry(spell_id=spell_id)]})
    return success


# ── Writing a learned spell into a book (A74, DPB p78) ──────────────────────
# "Unless learning spells by studying from a spell book, learned spells must
# be written into a spell book." Only games that cap their spell books
# (``spell_books.capacity``) model it; OSE is unaffected.

NEW_BOOK = "new"   # the ``book`` value naming an on-person blank book


def learning_writes_book(cls: CharClass, data: GameData, ruleset: RuleSet) -> bool:
    """Whether a spell learned freely (a Mentor lesson; later, research) must
    be written into a book: an arcane caster in a game that caps its books.
    Advanced Spell Book beginning spells are exempt (that path is the
    starting book itself). The game's own capacity decides, never the
    character's ruleset: under Simple spell books the spell still goes into
    the one book (audit 4b-6.1)."""
    return (data.game.spell_books.capacity is not None
            and not ruleset.advanced_spell_books
            and spell_engine.caster_type_of(cls, data) == "arcane")


def books_with_room(spec: CharacterSpec, data: GameData,
                    spell_id: str | None = None) -> list[SpellSource]:
    """The to-hand arcane spell books with room for one more spell: when
    ``spell_id`` is given, not already holding it, and (where study is gated
    on language) only books in a tongue the character reads. Under Simple
    spell books only :func:`the_book` is offered, even when it already holds
    ``spell_id`` (a forgotten spell is learned again with nothing written)."""
    cap = book_capacity(data, spec.ruleset)
    if spec.ruleset.simple_spell_books:
        book = the_book(spec, data)
        return [book] if book is not None else []
    books = [s for s in spec.spell_sources
             if s.kind == "spellbook" and s.caster_type == "arcane" and to_hand(spec, s)
             and (cap is None or len(s.entries) < cap)
             and (spell_id is None or all(e.spell_id != spell_id for e in s.entries))]
    if data.game.spell_books.study.language_gate and books:
        known = character_languages(spec, data)
        books = [s for s in books if reads_language(s.language, known, data)]
    return books


def the_book(spec: CharacterSpec, data: GameData) -> SpellSource | None:
    """The character's spell book under Simple spell books (DPB p78): the
    earliest-added to-hand arcane spell book that is the character's own (it
    holds a spell the character knows) and, where study is gated on language,
    in a tongue the character reads. None when there is no such book: a found
    book is never silently taken for it, and a blank book can start one."""
    known = {sid for entry in spec.classes for sid in entry.spellbook}
    gate = data.game.spell_books.study.language_gate
    languages = character_languages(spec, data) if gate else set()
    return next((s for s in spec.spell_sources
                 if s.kind == "spellbook" and s.caster_type == "arcane" and to_hand(spec, s)
                 and any(e.spell_id in known for e in s.entries)
                 and (not gate or reads_language(s.language, languages, data))),
                None)


def blank_book(spec: CharacterSpec, data: GameData) -> ItemInstance | None:
    """One blank spell book (``research.rewrite.blank_book_item``) on the
    character's person, or None."""
    from aose.engine.features import on_person
    item_id = data.game.research.rewrite.blank_book_item
    if item_id is None:
        return None
    return next((i for i in on_person(spec) if i.catalog_id == item_id), None)


def book_target(spec: CharacterSpec, data: GameData, book: str, spell_id: str, *,
                language: str = "") -> SpellSource | ItemInstance | None:
    """Check, before anything changes, the book a learned spell is written
    into: ``book`` is the instance id of a to-hand arcane spell book with room
    that doesn't already hold the spell, or ``NEW_BOOK`` for an on-person blank
    book, which becomes a new book in ``language`` (a language the character
    knows). Under Simple spell books the spell goes into :func:`the_book`
    (an empty ``book`` names it, and no other book is accepted), or with none,
    a blank book; when the book already holds it (a forgotten spell learned
    again) nothing is written: None. Raises ``SpellSourceError``."""
    if spec.ruleset.simple_spell_books:
        found = the_book(spec, data)
        if found is None:
            if book != NEW_BOOK:
                raise SpellSourceError("no spell book to hand: use a blank book")
        elif book and book != found.instance_id:
            raise SpellSourceError(
                "under Simple spell books a learned spell goes into the one spell book")
        else:
            if any(e.spell_id == spell_id for e in found.entries):
                return None
            book = found.instance_id
    if book == NEW_BOOK:
        blank = blank_book(spec, data)
        if blank is None:
            raise SpellSourceError("no blank spell book on your person")
        if not language or language.casefold() not in character_languages(spec, data):
            raise SpellSourceError("write the new book in a language the character knows")
        return blank
    if not book:
        raise SpellSourceError(
            "a learned spell must be written into a spell book: choose a book with room")
    src = next((s for s in spec.spell_sources if s.instance_id == book), None)
    if src is None or src.kind != "spellbook" or src.caster_type != "arcane":
        raise SpellSourceError(f"No spell book with id {book!r}")
    if not to_hand(spec, src):
        raise SpellSourceError("the spell book must be on your person")
    if any(e.spell_id == spell_id for e in src.entries):
        raise SpellSourceError("that spell book already holds the spell")
    if (data.game.spell_books.study.language_gate
            and not reads_language(src.language, character_languages(spec, data), data)):
        raise SpellSourceError("that spell book is in a language the character can't read")
    check_book_room(len(src.entries), 1, data, spec.ruleset)
    return src


def write_into_book(spec: CharacterSpec, data: GameData, spell_id: str,
                    target: SpellSource | ItemInstance, *, name: str = "",
                    language: str = "") -> None:
    """Write ``spell_id`` into the ``book_target`` result (mutates ``spec``):
    append it to that book, or consume the blank book and add a new carried
    spell book (stowed as an acquired book is) holding just this spell."""
    if isinstance(target, SpellSource):
        idx = _index(spec.spell_sources, target.instance_id)
        src = spec.spell_sources[idx]
        spec.spell_sources[idx] = src.model_copy(update={
            "entries": [*src.entries, SpellSourceEntry(spell_id=spell_id)]})
        return
    new = new_spell_source("spellbook", "arcane", [spell_id], data, name,
                           language=language, ruleset=spec.ruleset)
    storage.consume_item(spec, target.instance_id, data=data)
    new.location = storage.landing_location_for(spec, "spell_sources", new, data)
    spec.spell_sources.append(new)
