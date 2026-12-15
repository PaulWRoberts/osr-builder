"""Deities and cults a clerical spell caster may worship (CC4 p10-17,
CC6 p10-15, DG p15-63).

A cult swaps a few standard cleric spells for its own, grants a cosmetic mark
of servitude at each spell level the worshipper gains, and (demon lords)
replaces the cleric's blunt-only holy doctrine with its own weapon list.
Loaded from ``data/<game>/cults/``; checked against spells and weapons by
``aose.data.loader._validate_cults``.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Alignment = Literal["law", "neutral", "chaos"]

# Each book's cults are one optional rule in that book's panel (the RuleSet
# field the source binds in SUPPLEMENT_RULES).
CULT_RULE_BY_SOURCE: dict[str, str] = {
    "carcass_crawler_4": "cults_carcass_crawler_4",
    "carcass_crawler_6": "cults_carcass_crawler_6",
    "ose_demonic_grimoire": "cults_demonic_grimoire",
}


class AlternativeSpell(BaseModel):
    """"Frozen heart: 1st level, replaces purify food and water." Both ids."""
    model_config = ConfigDict(extra="forbid")

    spell: str
    replaces: str


class Cult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    epithet: str
    source: str
    page: str
    # The deity's own alignment; the CC books add notes such as "favours
    # non-reversed spells" (shown as text only).
    deity_alignment: Alignment
    deity_alignment_note: str | None = None
    # Who may worship: the "Worshippers → Alignment" line (DG: Chaotic only).
    alignments: list[Alignment] = Field(min_length=1)
    description: str
    depiction: str
    domain: str
    holy_symbol: str
    worshippers: str
    holy_garb: str
    prayer: str
    strictures: str
    # DG "Cleric weapon restrictions": weapon ids replacing the blunt-only
    # doctrine of classes with CharClass.cult_weapon_restrictions. Empty for
    # the Carcass Crawler deities.
    cleric_weapons: list[str] = Field(default_factory=list)
    alternative_spells: list[AlternativeSpell] = Field(default_factory=list)
    # Spell level (1-5) -> trait gained on first being able to cast it.
    marks: dict[int, str]

    @field_validator("marks")
    @classmethod
    def _five_marks(cls, v: dict[int, str]) -> dict[int, str]:
        if sorted(v) != [1, 2, 3, 4, 5]:
            raise ValueError("marks must give spell levels 1 to 5")
        return v
