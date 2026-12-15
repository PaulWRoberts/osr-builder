"""Hired specialists (OSE Advanced, *Hired Help*, pp120-121; CC1 p25; CC2 p27).

A specialist *type* is data (``data/<game>/specialists.yaml``): common fields plus
optional typed mechanic blocks. A new book's type reuses a block by writing
YAML; only a new *kind* of mechanic needs a new block here. A *hire* is one
row on the character (``CharacterSpec.specialists``) with a count.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .source import DEFAULT_CORE_SOURCE, CoreTagged


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Wage(_Strict):
    gp: int | None = Field(default=None, ge=0)
    per: Literal["month", "mission", "service"] = "month"
    minimum: bool = False            # "500gp+": the referee may ask more


class TextBlock(_Strict):
    title: str = ""
    text: str


class Speciality(_Strict):
    """A choice the hire records: an animal type, a race, or free text."""
    kind: Literal["animal", "race", "text"]
    prompt: str
    required: bool = True


class OutputLine(_Strict):
    """``count`` of a product every ``months`` months: a laser gun is
    ``{count: 1, months: 2}``."""
    label: str                      # singular, e.g. "weapon"
    plural: str | None = None       # default: label + "s"
    count: int = Field(ge=1)
    months: int = Field(default=1, ge=1)

    def name(self, n) -> str:
        return self.label if n == 1 else (self.plural or self.label + "s")


class Boost(_Strict):
    """Helpers working under the boss multiply its output (and troops)."""
    needs: dict[str, int]
    factor: int = Field(ge=2)

    @model_validator(mode="after")
    def _positive(self) -> "Boost":
        if not self.needs or any(n < 1 for n in self.needs.values()):
            raise ValueError("a boost needs at least one helper type, each at least 1")
        return self


class Output(_Strict):
    one_of: list[OutputLine] = Field(min_length=1)
    troops_maintained: int | None = Field(default=None, ge=1)
    boosts: list[Boost] = Field(default_factory=list)
    max_factor: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def _ordered(self) -> "Output":
        factors = [b.factor for b in self.boosts]
        if factors != sorted(set(factors)):
            raise ValueError("boosts must ascend by factor, each factor once")
        if any(f > self.max_factor for f in factors):
            raise ValueError("a boost's factor exceeds max_factor")
        return self


class Capacity(_Strict):
    label: str
    count: int = Field(ge=1)


class Construction(_Strict):
    """How much of a construction project one of these covers (engineer)."""
    gp_per_specialist: int = Field(ge=1)


class ServicePrice(_Strict):
    label: str
    gp: int = Field(ge=0)


class Crafting(_Strict):
    speed_factor: float = Field(gt=0)
    cost_factor: float = Field(gt=0)
    research_time_factor: float = Field(gt=0)
    research_cost_factor: float = Field(gt=0)
    page: int | None = None


class Crew(_Strict):
    role: Literal["navigator", "captain", "sailor", "rower"]
    combatant: bool = False


class Specialist(_Strict, CoreTagged):
    id: str
    name: str
    page: int | None = None
    source: str = DEFAULT_CORE_SOURCE
    additional_sources: list[str] = Field(default_factory=list)
    rule: str | None = None
    available_when: dict[str, list[str]] = Field(default_factory=dict)
    wage: Wage
    summary: str
    text: list[TextBlock] = Field(default_factory=list)
    speciality: Speciality | None = None
    output: Output | None = None
    capacity: Capacity | None = None
    construction: Construction | None = None
    service_prices: list[ServicePrice] = Field(default_factory=list)
    crafting: Crafting | None = None
    crew: Crew | None = None
    bx: bool = False                 # set by the loader for core-book types

    @model_validator(mode="after")
    def _wage_shape(self) -> "Specialist":
        if self.wage.per == "month" and self.wage.gp is None:
            raise ValueError(f"{self.id}: a monthly wage needs gp")
        return self


class HiredSpecialist(_Strict):
    instance_id: str
    specialist_id: str
    count: int = Field(default=1, ge=1, le=10_000)
    name: str = Field(default="", max_length=80)
    wage_gp: int | None = Field(default=None, ge=0)     # negotiated, per unit; None = book
    speciality: str = Field(default="", max_length=80)
    works_under: str | None = None                       # the boss's instance_id
    project: str | None = None                           # a stronghold's instance_id
    months_paid: int = Field(default=0, ge=0)
    paid_gp: int = Field(default=0, ge=0)
    notes: str = Field(default="", max_length=4000)
