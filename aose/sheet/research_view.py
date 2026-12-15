"""Read model for the sheet's magical research (phase 3r): what each research
class could research and at what cost, the player's own spells and their
standing with the referee, the project under way, finished projects, and the
rewrite-a-lost-book form. Pure view assembly over ``aose/engine/research.py``.
"""
from __future__ import annotations

from typing import Any, ClassVar

from pydantic import BaseModel, Field

from aose.data.loader import GameData
from aose.engine import research as engine
from aose.engine import spell_sources as ss
from aose.engine import spells as spell_engine
from aose.engine.custom_spells import (
    in_research, is_custom, learned, max_level, research_ready, with_custom_spells, written,
)
from aose.engine.languages import display_name
from aose.models import CharacterSpec, CustomSpell, ResearchProject
from aose.models.omit import full_dump
from aose.sheet.view import BookTarget, LanguageOption, _book_targets


def failure_text(die: int | None, fail_at_or_below: int | None) -> str:
    """"15%" on d100, "1-in-6" on any other die; "" with no roll."""
    if die is None or fail_at_or_below is None:
        return ""
    if die == 100:
        return f"{fail_at_or_below}%"
    return f"{fail_at_or_below}-in-{die}"


class ResearchOption(BaseModel):
    id: str
    name: str
    level: int
    weeks: int
    gp: int


class ResearchClassView(BaseModel):
    class_id: str
    class_name: str
    caster_type: str
    max_level: int
    levels: list[int]                 # the spell levels the class casts now
    spells: list[ResearchOption]


class CustomSpellView(CustomSpell):
    omit_when: ClassVar[dict[str, Any]] = {}   # the view keeps every field
    class_name: str
    ready: bool                       # research may start on it
    learned: bool
    researching: bool
    editable: bool
    weeks: int
    gp: int
    failure_text: str
    status_text: str


class ResearchProjectView(BaseModel):
    id: str
    kind: str                         # "spell" | "rewrite"
    class_name: str
    title: str
    weeks: int
    weeks_done: int
    gp: int
    gp_paid: int
    next_week_gp: int                 # 0 once finished
    failure_text: str
    outcome: str
    roll: int | None
    # The final week writes the spell into a book (A74): the choices, as the
    # Mentor form offers them. Empty where the game doesn't cap its books;
    # ``needs_book`` says the final week must name one (empty lists then mean
    # the character carries no book with room and no blank book).
    needs_book: bool = False
    # False under Simple spell books (DPB p78): the spell goes into the one
    # book, so the form asks no book (unless only a blank book is to hand).
    book_choice: bool = True
    book_targets: list[BookTarget] = Field(default_factory=list)
    book_languages: list[LanguageOption] = Field(default_factory=list)


class RewriteView(BaseModel):
    class_id: str
    class_name: str
    spells: list[ResearchOption]      # learned, listed spells, each at the rewrite rate
    capacity: int | None
    blank_book_name: str | None
    blank_books_carried: int
    languages: list[LanguageOption]
    weeks_per_level: int
    gp_per_level: int


class ResearchPanel(BaseModel):
    page: str
    rewrite_page: str
    failure_text: str
    in_campaign: bool
    can_start: bool
    classes: list[ResearchClassView]
    custom_spells: list[CustomSpellView]
    project: ResearchProjectView | None
    finished: list[ResearchProjectView]
    rewrites: list[RewriteView]       # one per arcane class (each rewrites its own)


def _status_text(cs: CustomSpell, in_campaign: bool) -> str:
    if cs.status == "declined":
        return "Declined"
    if not in_campaign:
        return "Your own spell"
    if cs.status == "proposed":
        return "Awaiting the referee"
    if cs.approved_by:
        return f"Approved by {cs.approved_by}"
    return "Needs the referee's approval"


def _castable(spec: CharacterSpec, data: GameData, cs: CustomSpell) -> bool:
    """Whether the spell's level is one its class casts at the character's
    Level (research is only of castable levels, PB p134, DPB p78)."""
    entry = next((e for e in spec.classes if e.class_id == cs.class_id), None)
    cls = data.classes.get(cs.class_id)
    if entry is None or cls is None:
        return False
    return cs.level in spell_engine.accessible_levels(entry, cls, data, spec.ruleset)


def _class_name(data: GameData, class_id: str) -> str:
    cls = data.classes.get(class_id)
    return cls.name if cls else class_id


def _project_view(p: ResearchProject, spec: CharacterSpec, data: GameData) -> ResearchProjectView:
    names = [data.spells[s].name if s in data.spells else s for s in p.spell_ids]
    if p.kind == "spell":
        title = names[0]
    else:
        title = f"Rewriting {p.book_name or 'a spell book'}: {', '.join(names)}"
    extra: dict = {}
    cls = data.classes.get(p.class_id)
    if p.kind == "spell" and not p.outcome and cls is not None:
        extra = _book_targets(spec, data, cls, p.spell_ids[0])
    return ResearchProjectView(
        id=p.id, kind=p.kind, class_name=_class_name(data, p.class_id), title=title,
        weeks=p.weeks, weeks_done=p.weeks_done, gp=p.gp, gp_paid=p.gp_paid,
        next_week_gp=0 if p.outcome else engine.week_gp(p.gp, p.weeks, p.weeks_done + 1),
        failure_text=failure_text(p.die, p.fail_at_or_below), outcome=p.outcome, roll=p.roll,
        needs_book=bool(extra), book_choice=not spec.ruleset.simple_spell_books, **extra)


def _rewrite_views(spec: CharacterSpec, data: GameData) -> list[RewriteView]:
    """A rewrite form per arcane class: each class rewrites its own known spells."""
    rw = data.game.research.rewrite
    views: list[RewriteView] = []
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is None:
            continue
        try:
            if spell_engine.caster_type_of(cls, data) != "arcane":
                continue
        except spell_engine.SpellError:
            continue
        spells = sorted(
            (data.spells[s] for s in entry.spellbook
             if s in data.spells and (is_custom(s) or data.spells[s].spell_lists)
             and data.spells[s].level >= 1),
            key=lambda s: (s.level, s.name))
        blank_name = None
        carried = 0
        if rw.blank_book_item is not None:
            item = data.items.get(rw.blank_book_item)
            blank_name = item.name if item else rw.blank_book_item
            from aose.engine.features import on_person
            carried = sum(i.count for i in on_person(spec) if i.catalog_id == rw.blank_book_item)
        views.append(RewriteView(
            class_id=cls.id, class_name=cls.name,
            spells=[ResearchOption(id=s.id, name=s.name, level=s.level,
                                   weeks=s.level * rw.weeks_per_level,
                                   gp=s.level * rw.gp_per_level) for s in spells],
            capacity=ss.book_capacity(data, spec.ruleset), blank_book_name=blank_name,
            blank_books_carried=carried,
            languages=[LanguageOption(id=l, name=display_name(l, data.languages))
                       for l in sorted(ss.character_languages(spec, data))],
            weeks_per_level=rw.weeks_per_level, gp_per_level=rw.gp_per_level))
    return views


def research_panel(spec: CharacterSpec, data: GameData, *,
                   in_campaign: bool) -> ResearchPanel | None:
    """The sheet's research panel, or None for a character with no research:
    no class's grant reached, no spells of its own and no projects."""
    data = with_custom_spells(data, spec)
    rules = data.game.research
    classes: list[ResearchClassView] = []
    for entry in spec.classes:
        cls = data.classes.get(entry.class_id)
        if cls is None or not engine.grant_reached(entry, cls):
            continue
        try:
            ctype = spell_engine.caster_type_of(cls, data)
        except spell_engine.SpellError:
            continue
        if ctype not in ("arcane", "divine"):
            continue
        options = engine.spell_options(spec, data, cls.id)
        classes.append(ResearchClassView(
            class_id=cls.id, class_name=cls.name, caster_type=ctype,
            max_level=max_level(cls),
            levels=sorted(l for l in spell_engine.accessible_levels(entry, cls) if l >= 1),
            spells=[ResearchOption(id=s.id, name=s.name, level=s.level,
                                   **dict(zip(("weeks", "gp"), engine.cost(
                                       [s.level], rules.weeks_per_level, rules.gp_per_level))))
                    for s in options]))
    if not classes and not spec.custom_spells and not spec.research:
        return None
    customs = []
    for cs in spec.custom_spells:
        weeks, gp = engine.cost([cs.level], rules.weeks_per_level, rules.gp_per_level)
        is_learned, researching = learned(spec, cs), in_research(spec, cs.id)
        approved = cs.status != "declined" and research_ready(cs, in_campaign=in_campaign)
        castable = _castable(spec, data, cs)
        status = _status_text(cs, in_campaign)
        if approved and not castable and not is_learned:
            status = "Castable from a higher level"
        customs.append(CustomSpellView(
            **full_dump(cs), class_name=_class_name(data, cs.class_id),
            ready=approved and castable,
            learned=is_learned, researching=researching,
            editable=not (is_learned or researching or written(spec, cs)), weeks=weeks, gp=gp,
            failure_text=failure_text(rules.failure.die,
                                      cs.fail_at_or_below or rules.failure.fail_at_or_below),
            status_text=status))
    current = engine.active(spec)
    return ResearchPanel(
        page=rules.page, rewrite_page=rules.rewrite.page,
        failure_text=failure_text(rules.failure.die, rules.failure.fail_at_or_below),
        in_campaign=in_campaign, can_start=current is None,
        classes=classes, custom_spells=customs,
        project=_project_view(current, spec, data) if current else None,
        finished=[_project_view(p, spec, data) for p in spec.research if p.outcome],
        rewrites=_rewrite_views(spec, data))
