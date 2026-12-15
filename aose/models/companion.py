"""Bonded companions: creatures a feature, spell or ritual lets a character keep.

A beast master's animals (CC3), a Dolmenwood hunter's animal companion (DPB
p68), a mossling's charmed bird (DPB p112), a druid's befriended animals
(*Animal Friendship*, PB p154), a paladin's or chaos knight's summoned steed
(PB p62, DG p118) and a demonic familiar (DG p142).

A :class:`CompanionGrant` sits on the feature that grants it (``companions:``
on a class or race feature, a chosen option or one of its tiers) or, for one
that comes from a spell or a ritual rather than a feature, in the pack's
``companions.yaml`` with what it requires. A bonded companion is an
``AnimalInstance`` whose ``bond`` names the grant and whose ``stats`` hold its
own stat block (see ``aose/engine/bonds.py``).
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .modifier import GrantedModifier

# "level": as many as (or no more than) the granting class's level.
PerLevel = Literal["level"]


class CompanionOverrides(BaseModel):
    """Numbers a summoned steed has in place of its catalogue animal's: the
    paladin's holy charger is a warhorse with better numbers: AC 5 [14],
    5+5 HD, movement 180′ (60′) (PB p62)."""
    model_config = ConfigDict(extra="forbid")

    ac: int | None = None
    hd: str | None = None
    movement: str | None = None
    # Saves at this Hit Dice rating (the monster tables) and THAC0 by ``hd``,
    # in place of the catalogue animal's printed ones.
    by_hd: bool = True


class CompanionGrant(BaseModel):
    """What a character may keep, and how many.

    Limits (any may be left out):

    - ``max_count``: how many at once (an int, or ``level``: one per level of
      the granting class, the beast master's).
    - ``hd_per_level``: their Hit Dice together at most this many per level
      (beast master 1, *Animal Friendship* 2).
    - ``max_hd``: each one's Hit Dice (or Dolmenwood Level) at most this (an
      int, or ``level``: the hunter's companion "may not exceed the hunter's
      Level").

    What it may be: ``animal`` names one catalogue animal, which is the only
    choice (the steed; ``overrides`` change its numbers); else ``monsters``
    lists the only catalogue monsters allowed (the familiars); else any
    monster of the referee's catalogue, any catalogue animal, or one typed in
    (``custom``), as the referee judges what counts as an animal.
    """
    model_config = ConfigDict(extra="forbid")

    # A grant in companions.yaml only (a feature's grant is keyed by the
    # feature's id): what a bond records.
    id: str | None = None
    # What one is called on the sheet: "animal companion", "warhorse".
    noun: str = "animal companion"
    max_count: int | PerLevel | None = None
    hd_per_level: float | None = None
    max_hd: int | PerLevel | None = None
    animal: str | None = None
    overrides: CompanionOverrides | None = None
    monsters: list[str] = Field(default_factory=list)
    custom: bool = True
    # The owner's maximum hit points rise by this roll while it serves (the
    # familiar's 1d4, DG p143).
    owner_hp: str | None = None
    # Bonuses its owner has while it serves (the familiar's +2 to saves versus
    # magic), situational like any ``save:vs:*`` bonus.
    owner_modifiers: list[GrantedModifier] = Field(default_factory=list)
    # Its death costs the owner a level (the familiar, DG p143).
    level_lost_on_death: bool = False
    # Shown on the companion's card: what the book says happens when it dies
    # or is dismissed.
    note: str = ""

    # ── companions.yaml only: a grant no feature carries ──────────────────
    name: str = ""
    source: str | None = None
    page: str = ""
    text: str = ""
    # A spell the character must be able to cast (on a class's list, at a
    # spell level it has slots for); the grant scales with that class's level.
    requires_spell: str | None = None
    # Any spell caster may (the familiar's ritual); scales with the highest
    # casting class's level.
    requires_caster: bool = False
    # The owner's alignment must be one of these (lowercase ids).
    alignments: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_kind(self):
        if self.animal and self.monsters:
            raise ValueError("a companion grant names one animal or a list of monsters, not both")
        if self.overrides and not self.animal:
            raise ValueError("companion overrides need a fixed animal")
        return self
