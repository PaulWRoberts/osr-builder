"""Rollable tables (``data/<game>/tables/``): the books' wandering monster,
treasure and magic item tables, and the shape the referee's own tables share.

An entry covers a span of the table's die (``roll: 4`` or ``roll: "2-3"``) and
says what came up: always ``text``, optionally a catalogue monster
(``monster``), a "slim" monster typed by name and Hit Dice (custom tables
only), how many appear (``count``), an item of the pack (``item``), and
another table to roll on too (``table``, ``rolls`` times).

Treasure types (``tables/treasure_types.yaml``) are separate: each letter is a
list of rows rolled against a percentage chance.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .game import DEFAULT_CORE_SOURCE

TableKind = Literal["wandering", "encounter", "treasure", "other"]
TreasureWhat = Literal["cp", "sp", "ep", "gp", "pp", "gems", "jewellery", "magic"]


def _tens_units(text: str) -> int:
    """``"2/7"`` on a d4/d10 table (RB p138: d4 tens, d10 units, 0 = 0) → 18."""
    tens, units = (int(p) for p in text.split("/"))
    if not (1 <= tens <= 10 and 0 <= units <= 9):
        raise ValueError(f"roll {text!r} is not a d4/d10 result like 2/7")
    return (tens - 1) * 10 + units + 1


def parse_span(roll: int | str) -> tuple[int, int]:
    """``4`` → (4, 4); ``"2-3"`` / ``"2–3"`` → (2, 3); ``"00"`` → (100, 100);
    on a tens-and-units table, ``"2/7"`` → (18, 18) and ``"1/0-1/4"`` → (1, 5)."""
    text = str(roll).strip().replace("–", "-").replace("—", "-")
    if "/" in text:
        parts = [p.strip() for p in text.split("-")]
        if not 1 <= len(parts) <= 2:
            raise ValueError(f"roll {roll!r} is not a d4/d10 result like 2/7")
        try:
            low, high = (_tens_units(p) for p in (parts * 2)[:2])
        except ValueError:
            raise ValueError(f"roll {roll!r} is not a d4/d10 result like 2/7") from None
        if low > high:
            raise ValueError(f"roll {roll!r} runs backwards")
        return low, high
    parts = [p.strip() for p in text.split("-") if p.strip()]
    if not 1 <= len(parts) <= 2 or not all(p.isdigit() for p in parts):
        raise ValueError(f"roll {roll!r} is not a number or a range like 2-3")
    low, high = (100 if p == "00" else int(p) for p in (parts * 2)[:2])
    if low > high:
        raise ValueError(f"roll {roll!r} runs backwards")
    return low, high


class SlimMonster(BaseModel):
    """A monster typed on a referee's table, as the encounter page takes one."""
    model_config = ConfigDict(extra="forbid")

    name: str
    hd: str
    hp: int | None = None          # fixed hit points; none: roll the Hit Dice
    ac: int | None = None          # as the campaign reads AC (ascending or descending)
    morale: int | None = None


class TableEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    roll: int | str
    text: str
    monster: str | None = None     # a bestiary id
    variant: int | None = None     # its size, when its Hit Dice vary
    slim: SlimMonster | None = None
    count: str | None = None       # number appearing (dice); else the monster's
    item: str | None = None        # an item id of the pack
    table: str | None = None       # roll on this table too
    rolls: int = 1                 # times to roll ``table``
    note: str | None = None

    @field_validator("roll")
    @classmethod
    def _span(cls, value):
        parse_span(value)
        return value

    @property
    def span(self) -> tuple[int, int]:
        return parse_span(self.roll)


class RollTable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    kind: TableKind = "other"
    group: str = ""
    source: str = DEFAULT_CORE_SOURCE
    page: str = ""
    die: str                       # "1d20", "2d6", "1d100"
    # Wilderness and lair tables read a monster's bracketed number appearing.
    wilderness: bool = False
    note: str = ""
    entries: list[TableEntry] = Field(default_factory=list)


class MagicPick(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table: str
    count: int | str = 1           # a number or dice ("2d4 potions")


class TreasureRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    what: TreasureWhat
    chance: int = 100              # percent
    amount: str | None = None      # dice (coins, gems, jewellery)
    text: str | None = None        # as printed ("Any 3")
    rolls: list[MagicPick] = Field(default_factory=list)


class TreasureType(BaseModel):
    model_config = ConfigDict(extra="forbid")

    letter: str
    # Coins per individual (OSE P–T): the amount is rolled for each one.
    individual: bool = False
    lair: bool = False
    average_gp: float | None = None   # as printed
    page: str = ""
    rows: list[TreasureRow] = Field(default_factory=list)


class WanderingChance(BaseModel):
    """A wandering monster check's chance in some terrain or place
    (``tables/wandering_chances.yaml``): an encounter on 1–``chance`` of d``sides``."""
    model_config = ConfigDict(extra="forbid")

    terrain: str
    chance: int
    sides: int = 6
    # How often to check, as printed ("every 2 turns", "once a day").
    when: str = ""
    # The table to roll on an encounter, when the book names one.
    table: str | None = None
    page: str = ""
    note: str = ""


class TreasureRules(BaseModel):
    """``tables/treasure_types.yaml``: the letters, and how a gem's and a piece
    of jewellery's values are rolled (a table id, or dice in gp)."""
    model_config = ConfigDict(extra="forbid")

    source: str = DEFAULT_CORE_SOURCE
    page: str = ""
    gems: str | None = None
    jewellery: str | None = None
    types: list[TreasureType] = Field(default_factory=list)


def tens_and_units(die: str) -> tuple[int, int] | None:
    """``"d4/d10"`` → (4, 10): a tens die and a units die read together."""
    text = str(die).strip().lower().replace(" ", "")
    if "/" not in text:
        return None
    tens, _, units = text.partition("/")
    if not (tens.startswith("d") and tens[1:].isdigit() and units == "d10"):
        raise ValueError(f"die {die!r} is not like d4/d10")
    return int(tens[1:]), 10


def die_range(die: str) -> tuple[int, int]:
    """``1d20`` → (1, 20); ``2d6`` → (2, 12); ``d%`` → (1, 100); ``d4/d10`` →
    (1, 40)."""
    pair = tens_and_units(die)
    if pair:
        return 1, pair[0] * 10
    text = str(die).strip().lower().replace(" ", "")
    if text in ("d%", "1d%", "d100"):
        text = "1d100"
    count, _, rest = text.partition("d")
    mod = 0
    for sign in "+-":
        if sign in rest:
            rest, _, extra = rest.partition(sign)
            mod = int(extra) * (1 if sign == "+" else -1)
    if not (count or "1").isdigit() or not rest.isdigit():
        raise ValueError(f"die {die!r} is not dice like 1d20, 2d6 or d%")
    n, sides = int(count or 1), int(rest)
    if not (1 <= n <= 10 and 2 <= sides <= 1000):
        raise ValueError(f"die {die!r} is out of range")
    return n + mod, n * sides + mod


def coverage_problem(die: str, entries: list[TableEntry]) -> str | None:
    """Why the entries don't cover the die exactly once, or None."""
    try:
        low, high = die_range(die)
    except ValueError as error:
        return str(error)
    if not entries:
        return "it has no entries"
    spans = sorted(e.span for e in entries)
    expected = low
    for start, end in spans:
        if start != expected:
            return (f"{expected} is missing" if start > expected
                    else f"{start} is covered twice")
        expected = end + 1
    if expected != high + 1:
        return (f"{expected}–{high} is missing" if expected <= high
                else f"it runs past {high}")
    return None
