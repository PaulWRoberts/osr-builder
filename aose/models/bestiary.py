"""The referee's monster catalogue (``data/<game>/bestiary/``): every stat block
of a game's monster books, for building encounters.

Separate from :class:`aose.models.monster.Monster`, which holds the few stat
blocks a character can hire as a retainer: a catalogue entry is only ever an
opponent, so it keeps the block as printed (its THAC0 and saves included) and
adds what an encounter needs to roll its attacks and hit points.

A monster whose Hit Dice vary (the ankheg's 3** to 8**, an elemental's
8/12/16*) lists each size as a ``variant``; a variant's THAC0 and saves come
from the monster tables at its Hit Dice when the block gives none.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .game import DEFAULT_CORE_SOURCE, SaveKey


class BestiaryAttack(BaseModel):
    """One attack of a routine: ``2 × claw (1d4 + 1)``."""
    model_config = ConfigDict(extra="forbid")

    name: str
    count: int = 1
    # Shown in place of the count when the block gives a range ("4–6").
    count_text: str | None = None
    # Dice per hit ("1d6", "2d4+1", "1d6x10", "1", "3d10+1d10"); none for an
    # attack that deals no damage of its own (a gaze, a breath, "magic").
    damage: str | None = None
    # What else a hit does, as printed ("poison", "petrification").
    effect: str | None = None


class BestiaryAbility(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    text: str


class BestiaryVariant(BaseModel):
    """One size of a monster whose Hit Dice vary."""
    model_config = ConfigDict(extra="forbid")

    hd: str
    hp: int
    xp: int
    thac0: int | None = None
    ac: int | None = None
    # Fixed hit points instead of rolling the Hit Dice (a hydra's 8 per head).
    hp_roll: str | None = None
    # This size's own attack routines, when its damage differs (an elemental's
    # blow 1d8/2d8/3d8, a piercer's 1d6 per Hit Die); else the block's.
    attacks: list[list["BestiaryAttack"]] | None = None


class BestiaryMonster(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    source: str = DEFAULT_CORE_SOURCE
    page: str = ""
    # The heading it sits under (``Bat`` for Giant Bat).
    family: str | None = None
    description: str = ""
    # Descending; none for a monster needing no attack roll (the moulds).
    ac: int | None
    # The AC as printed when it is more than one number ("6 [13] or 4 [15]").
    ac_text: str | None = None
    # A Hit Dice rating the XP table reads ("6*", "1+1", "½", "<1"); for a
    # monster with variants, its smallest.
    hd: str
    # The Hit Dice as printed, when they differ from ``hd`` ("1hp*", "¼").
    hd_text: str | None = None
    hp: int                       # the block's average
    # Fixed hit points (or dice) in place of the Hit Dice: the 1hp vermin.
    hp_roll: str | None = None
    variants: list[BestiaryVariant] = Field(default_factory=list)
    thac0: int | None = None      # printed; else by Hit Dice
    thac0_text: str | None = None
    attacks_text: str
    # Each routine is one round's attacks; a monster with several ("bite or
    # breath") lists one routine per alternative.
    attacks: list[list[BestiaryAttack]] = Field(default_factory=list)
    movement: str
    saves: dict[SaveKey, int] | None = None   # printed; else by Hit Dice
    save_as: str | None = None    # "6", "Cleric 1", "NH"
    saves_text: str | None = None
    morale: int | None = None
    morale_text: str | None = None
    alignment: str
    xp: int
    xp_text: str | None = None
    number_appearing: str = ""
    treasure_type: str = ""
    abilities: list[BestiaryAbility] = Field(default_factory=list)
