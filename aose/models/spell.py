from pydantic import ConfigDict, Field, field_validator

from .effect import SpellEffect, SpellRoll
from .game import DEFAULT_CORE_SOURCE
from .source import CoreTagged


class Spell(CoreTagged):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    level: int
    # Spell-list IDs this spell belongs to (e.g. ["magic_user"], ["cleric",
    # "druid"]). The list ID is decoupled from class ID, so race-as-class
    # entries can reuse a list (elf -> magic_user) without re-tagging spells.
    spell_lists: list[str] = Field(default_factory=list)
    source: str = DEFAULT_CORE_SOURCE
    # Where the entry sits in its book ("PB p96"): the public view points
    # readers there in place of the book's text.
    page: str = ""
    range: str
    duration: str
    description: str
    reversible: bool = False
    # A cult's own spell (data/<game>/cults/): on no list (spell_lists is empty), known
    # only to that cult's worshippers in place of the cleric spell it replaces.
    cult: str | None = None
    # A spell bundled with an optional rule (the RuleSet flag that brings it,
    # e.g. "cantrips"), not with its book's content switch: in play whenever
    # that rule is, and not counted as the book's content.
    rule: str | None = None
    reverse_name: str | None = None
    # Dice the caster rolls (damage, healing, counts, in-text durations) and
    # what the spell does to a subject's numbers (aose/engine/effects.py).
    rolls: list[SpellRoll] = Field(default_factory=list)
    effects: list[SpellEffect] = Field(default_factory=list)

    @field_validator("rolls")
    @classmethod
    def _rolled_dice(cls, rolls):
        for r in rolls:
            if "d" not in r.dice:
                raise ValueError(f"spell roll {r.label!r}: {r.dice!r} is not dice")
        return rolls
