"""Stored shapes for magical research: player-written spells and research
projects (new spells, rewritten books). Both live on ``CharacterSpec`` and
leave every key at its default out of their dumps."""
from typing import Literal

from pydantic import ConfigDict, Field, NonNegativeInt, PositiveInt

from .omit import OmitWhen

# The id prefix of a player-written spell. No pack spell may use it.
CUSTOM_SPELL_PREFIX = "custom_"


class CustomSpell(OmitWhen):
    """A spell a player wrote for research, awaiting or past the referee's
    ruling (``status``). ``level`` is the level (Rank) the referee set;
    ``fail_at_or_below`` overrides the game's research failure chance."""
    model_config = ConfigDict(extra="forbid")
    omit_when = {"range": "", "duration": "", "reversible": False, "reverse_name": "",
                 "fail_at_or_below": None, "approved_by": "", "referee_note": ""}

    id: str = Field(pattern=r"^custom_[0-9a-f]{12}$")
    class_id: str
    name: str = Field(min_length=1, max_length=80)
    level: int = Field(ge=1, le=9)
    range: str = Field("", max_length=80)
    duration: str = Field("", max_length=80)
    description: str = Field(min_length=1, max_length=4000)
    reversible: bool = False
    reverse_name: str = Field("", max_length=80)
    fail_at_or_below: PositiveInt | None = None
    status: Literal["proposed", "approved", "declined"] = "proposed"
    approved_by: str = ""
    referee_note: str = Field("", max_length=2000)


class ResearchProject(OmitWhen):
    """Research under way or finished: a new spell (``kind`` "spell") or
    rewriting a lost book's spells ("rewrite"). Weeks and gold are totals,
    paid as worked. ``die`` and ``fail_at_or_below`` are the failure roll
    fixed at the start (None: no roll); ``roll`` is its result.
    ``book_name`` and ``language`` name the book a project writes: the
    rewritten book, or (A74) the new book a research success starts from a
    blank one when the game caps its spell books."""
    model_config = ConfigDict(extra="forbid")
    omit_when = {"weeks_done": 0, "gp_paid": 0, "die": None, "fail_at_or_below": None,
                 "book_name": "", "language": "", "outcome": "", "roll": None}

    id: str = Field(pattern=r"^[0-9a-f]{12}$")
    kind: Literal["spell", "rewrite"]
    class_id: str
    spell_ids: list[str] = Field(min_length=1)
    weeks: PositiveInt
    weeks_done: NonNegativeInt = 0
    gp: PositiveInt
    gp_paid: NonNegativeInt = 0
    die: int | None = None
    fail_at_or_below: int | None = None
    book_name: str = ""
    language: str = ""
    outcome: Literal["", "succeeded", "failed"] = ""
    roll: int | None = None
