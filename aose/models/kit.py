"""Starting kits: what a new character carries, as data (Carcass Crawler 2
Quick Equipment, p16; Dolmenwood's class and kindred kit lists, p19).

A pack's ``quick_equipment.yaml`` is a :class:`KitData`: a list of ordered
*steps* (items, gold, a table roll, a pick, a note), the *tables* those steps
use, and per-class step lists. A class or race may carry its own ``kit`` (a
:class:`KitSpec`) that replaces the pack's ``{step: class}`` / ``{step: race}``
placeholder. The engine (``aose/engine/quick_equipment.py``) rolls the parts;
nothing here names a game id.
"""
from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .omit import OmitWhen

Size = Literal["small", "medium", "large"]

_DICE = re.compile(r"^\d+d\d+([+-]\d+)?$")


def is_dice(text: str) -> bool:
    return bool(_DICE.match(text))


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KitGrant(OmitWhen, _Model):
    """One thing a kit hands over: an item, ammunition, armour or a shield.
    Exactly one of ``id``, ``ammo``, ``armor``, ``shield`` names it.

    ``by_size`` names the item a kindred of that size gets instead (DW p69
    "shortbow + 20 arrows for Small characters", p71 "spear for Small
    characters"). A grant stored on a draft is already resolved, so it never
    carries ``by_size``; it is left out of dumps while empty."""
    omit_when = {"by_size": {}}

    id: str | None = None
    ammo: str | None = None
    armor: str | None = None
    shield: str | None = None
    n: int | str = 1
    material: str | None = None
    by_size: dict[Size, str] = Field(default_factory=dict)

    @field_validator("n")
    @classmethod
    def _n(cls, v):
        if isinstance(v, bool):
            raise ValueError("n must be a count or dice")
        if isinstance(v, int):
            if v < 1:
                raise ValueError("n must be at least 1")
        elif not is_dice(v):
            raise ValueError(f"n must be a count or dice, not {v!r}")
        return v

    @model_validator(mode="after")
    def _one_thing(self):
        named = [k for k in ("id", "ammo", "armor", "shield") if getattr(self, k) is not None]
        if len(named) != 1:
            raise ValueError("a grant sets exactly one of id, ammo, armor, shield")
        return self

    @property
    def item_id(self) -> str:
        return self.id or self.ammo or self.armor or self.shield  # type: ignore[return-value]

    def with_item(self, item_id: str) -> "KitGrant":
        """This grant naming ``item_id`` in the same role, its ``by_size`` spent."""
        role = next(k for k in ("id", "ammo", "armor", "shield") if getattr(self, k) is not None)
        return self.model_copy(update={role: item_id, "by_size": {}})


class KitRow(_Model):
    grants: list[KitGrant] = Field(default_factory=list)
    # A short label, or a creative table's entry (optional, never transcribed prose).
    text: str = ""
    # How many faces of the table's die this row covers (a printed "1-2" is 2).
    span: int = Field(1, ge=1)

    @model_validator(mode="before")
    @classmethod
    def _bare_list(cls, v):
        return {"grants": v} if isinstance(v, list) else v


class KitTable(_Model):
    name: str = ""
    die: str | None = None
    page: str | None = None
    rows: list[KitRow] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _bare_list(cls, v):
        return {"rows": v} if isinstance(v, list) else v

    @field_validator("die")
    @classmethod
    def _die(cls, v):
        if v is not None and not is_dice(v):
            raise ValueError(f"die must be dice, not {v!r}")
        return v

    def faces(self) -> int:
        return sum(r.span for r in self.rows)

    def dice(self) -> str:
        return self.die or f"1d{self.faces()}"

    def row_at(self, face: int) -> int:
        """The 1-based row covering ``face``, clamped to the table's faces."""
        face = max(1, min(face, self.faces()))
        seen = 0
        for i, row in enumerate(self.rows, start=1):
            seen += row.span
            if face <= seen:
                return i
        return len(self.rows)


class _Step(_Model):
    id: str
    name: str = ""
    page: str | None = None


class ItemsStep(_Step):
    step: Literal["items"]
    items: list[KitGrant]
    # A container this step grants: the step's other gear lands inside it
    # (DW p19 "a backpack containing 2 preserved rations, a waterskin, and a
    # tinder box"), whatever the encumbrance. Weapons, armour, ammunition and
    # containers stay carried. The loader checks it.
    into: str | None = None


class GoldStep(_Step):
    step: Literal["gold"]
    dice: str
    # A container the same kit grants: the coins land inside it (DW p19 "a
    # belt pouch containing 3d6 gold pieces"); else they are carried.
    into: str | None = None

    @field_validator("dice")
    @classmethod
    def _dice(cls, v):
        if not is_dice(v):
            raise ValueError(f"dice must be dice, not {v!r}")
        return v


class RollStep(_Step):
    step: Literal["roll"]
    table: str
    rolls: int = Field(1, ge=1)
    die: str | None = None
    modifier: int = 0
    ignore_shields: bool = False


class ChooseStep(_Step):
    step: Literal["choose"]
    table: str
    picks: int = Field(1, ge=1)
    up_to: bool = False


class NoteStep(_Step):
    step: Literal["note"]
    die: str | None = None
    table: str | None = None

    @model_validator(mode="after")
    def _needs_one(self):
        if self.die is None and self.table is None:
            raise ValueError("a note step needs a die or a table")
        return self


class PlaceholderStep(_Model):
    """Where a class's (or race's) own steps slot into the pack's list."""
    step: Literal["class", "race"]


class HeuristicStep(_Step):
    """Made by the engine for a class the pack lists no kit for; never data."""
    step: Literal["heuristic"] = "heuristic"


KitStep = Annotated[
    ItemsStep | GoldStep | RollStep | ChooseStep | NoteStep | PlaceholderStep,
    Field(discriminator="step"),
]
PartStep = ItemsStep | GoldStep | RollStep | ChooseStep | NoteStep | HeuristicStep


class KitSpec(_Model):
    steps: list[KitStep] = Field(default_factory=list)
    tables: dict[str, KitTable] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _bare_list(cls, v):
        return {"steps": v} if isinstance(v, list) else v


class KitHeuristic(_Model):
    """For classes the pack lists no kit for: a roll among what they may use."""
    name: str = "Class equipment"
    page: str | None = None
    armour_table: str
    weapon_table: str
    weapon_rolls: int = 2
    fallback_weapon: str
    launcher_ammo: dict[str, str] = Field(default_factory=dict)
    ammo_count: int = 20


class KitData(KitSpec):
    name: str = "Starting kit"
    page: str | None = None
    # The method preselected on the equipment step while both buying and the
    # kit are offered (DW p19 makes the kit standard; CC2 p16 offers it).
    default_method: Literal["buy", "kit"] = "buy"
    classes: dict[str, KitSpec] = Field(default_factory=dict)
    heuristic: KitHeuristic | None = None
