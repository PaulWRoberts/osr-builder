"""A class's printed turning table (OSE "Turning the Undead", PB p50, p75).

The book's table crosses the turner's Level with the undead's Hit Dice. Each
cell is one of: a number (the 2d6 turning roll must reach it), ``T`` (turned
without a roll), ``D`` (destroyed without a roll) or ``–`` (can't be turned).
Pack data, never a class id: any class with ``turning`` on its definition
gets the table on its sheet and the roll.
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, field_validator, model_validator

# A printed cell: 2..12 (what 2d6 must reach), T, D, or – (no chance).
_CELL = re.compile(r"^(?:[2-9]|1[0-2]|T|D|–)$")


class TurningColumn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str                          # "2s": stable key for the roll
    label: str                       # as printed: "2*", "7-9"
    note: str = ""                   # the footnote: "2 HD with a special ability"


class TurningTable(BaseModel):
    """The table by Level. The row for a Level is the greatest printed Level
    at or below it ("11+"); below the lowest printed Level the class can't
    turn yet (a paladin before 3rd)."""
    model_config = ConfigDict(extra="forbid")

    name: str = "Turning the Undead"
    page: str = ""
    feature: str | None = None       # the class feature that explains turning
    # The dice rolled for the Hit Dice affected on a success (PB p50: 2d6).
    affected: str = "2d6"
    columns: list[TurningColumn] = Field(min_length=1)
    levels: dict[PositiveInt, list[str]]

    @field_validator("levels", mode="before")
    @classmethod
    def _cells_as_text(cls, v):
        # YAML reads a bare 7 as a number; the table prints it as text.
        if isinstance(v, dict):
            return {k: [str(c) for c in row] if isinstance(row, list) else row
                    for k, row in v.items()}
        return v

    @model_validator(mode="after")
    def _check(self):
        ids = [c.id for c in self.columns]
        if len(ids) != len(set(ids)):
            raise ValueError("turning column ids must be unique")
        if not self.levels:
            raise ValueError("turning needs at least one level row")
        if not re.fullmatch(r"\d+d\d+", self.affected):
            raise ValueError(f"turning affected {self.affected!r} must read NdM")
        for level, row in self.levels.items():
            if len(row) != len(self.columns):
                raise ValueError(f"turning level {level} needs one cell per column")
            for cell in row:
                if not _CELL.match(cell):
                    raise ValueError(f"turning level {level}: bad cell {cell!r}")
        return self

    def row(self, level: int) -> list[str] | None:
        """The printed row for ``level``, or None below the first row."""
        at = [lv for lv in self.levels if lv <= level]
        return self.levels[max(at)] if at else None


class TurningUse(BaseModel):
    """The character's turning this encounter under Limits on turning the undead
    (PB p135): the column of the last attempt and how it went. ``hidden`` is
    an attempt rolled for the referee alone: the sheet can't know the result,
    so it blocks nothing and leaves the call to the referee."""
    model_config = ConfigDict(extra="forbid")
    class_id: str
    last: str
    outcome: Literal["turned", "failed", "hidden"]
