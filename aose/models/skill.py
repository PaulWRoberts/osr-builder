"""Skill data shapes: the profile block (``SkillRules``) a game pack sets once,
and the block a class carries (``ClassSkills``). Imports pydantic only (never
``ruleset``), so ``game.py`` and ``character_class.py`` can both use it."""
from typing import Literal

from pydantic import (BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt,
                      model_validator)

# "chance" shows "3-in-6"; "target" shows "Target 4".
SkillDisplay = Literal["chance", "target"]


class Skill(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str
    # A general skill nobody has by default: its row appears only for a
    # character whom a feature, choice or item grants it (a ``skill:<id>``
    # modifier), e.g. a dwarf's 2-in-6 to detect construction tricks.
    granted: bool = False


class SkillRules(BaseModel):
    """The profile block. Defaults are OSE's (Carcass Crawler 1 p29)."""
    model_config = ConfigDict(extra="forbid")

    page: str = "CC1 p29"
    # Skills every character has (Dolmenwood: Listen, Search, Survival).
    general: list[Skill] = Field(default_factory=list)
    base_target: int = Field(6, ge=2, le=6)   # an unimproved skill
    floor: int = Field(2, ge=2, le=6)         # below which no target goes
    display: SkillDisplay = "chance"

    @model_validator(mode="after")
    def _check(self):
        if self.floor > self.base_target:
            raise ValueError("floor must not exceed base_target")
        ids = [s.id for s in self.general]
        if len(ids) != len(set(ids)):
            raise ValueError("general skill ids must be unique")
        return self

    def payload(self) -> dict:
        return {"display": self.display,
                "general": [{"id": s.id, "name": s.name} for s in self.general
                            if not s.granted]}


class SkillExpertise(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: NonNegativeInt
    per_level: NonNegativeInt
    floor: int = Field(ge=2, le=6)
    requires_rule: str | None = None


class ClassSkills(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requires_rule: str | None = None
    skills: list[Skill] = Field(min_length=1)
    # level -> skill id -> target; empty means no printed table
    targets: dict[PositiveInt, dict[str, int]] = Field(default_factory=dict)
    expertise: SkillExpertise | None = None

    @model_validator(mode="after")
    def _check(self):
        ids = [s.id for s in self.skills]
        if len(ids) != len(set(ids)):
            raise ValueError("skill ids must be unique")
        if not self.targets and self.expertise is None:
            raise ValueError("a skills block needs targets or expertise")
        if self.targets:
            if 1 not in self.targets:
                raise ValueError("targets need a level 1 row")
            for level, row in self.targets.items():
                missing, extra = set(ids) - set(row), set(row) - set(ids)
                if missing or extra:
                    raise ValueError(
                        f"targets level {level} must name exactly the skill ids "
                        f"(missing {sorted(missing)}, extra {sorted(extra)})")
        return self


# How a skill on a class's printed table is rolled: "percent" on d% at or
# under the value (PB p66: "a result of less than or equal to the listed
# percentage"); "in_six" on 1d6 within 1..value (hear noise's "1–2"); "none"
# for a column that is read, not rolled (the assassin's AS penalty).
TableSkillRoll = Literal["percent", "in_six", "none"]


class TableSkill(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str
    short: str                       # the book's column heading: "CS", "HN"
    roll: TableSkillRoll = "percent"
    # The best effective chance (PB p66 pick pockets: "always at least a 1%
    # chance of failure", so 99). None: the value as printed.
    cap: int | None = None


class SkillTable(BaseModel):
    """A class's printed skills table (OSE's "Thief Skills Chance of
    Success", PB p66): the book's columns and the value per Level. The row for
    a Level is the greatest printed Level at or below it ("10+")."""
    model_config = ConfigDict(extra="forbid")

    name: str                        # the table's heading: "Thief Skills"
    page: str = ""
    feature: str | None = None       # the class feature that explains the skills
    excluded_when_rule: str | None = None
    skills: list[TableSkill] = Field(min_length=1)
    levels: dict[PositiveInt, dict[str, int]]

    @model_validator(mode="after")
    def _check(self):
        ids = [s.id for s in self.skills]
        if len(ids) != len(set(ids)):
            raise ValueError("skill_table skill ids must be unique")
        if 1 not in self.levels:
            raise ValueError("skill_table levels need a level 1 row")
        rolls = {s.id: s.roll for s in self.skills}
        for level, row in self.levels.items():
            missing, extra = set(ids) - set(row), set(row) - set(ids)
            if missing or extra:
                raise ValueError(
                    f"skill_table level {level} must name exactly the skill ids "
                    f"(missing {sorted(missing)}, extra {sorted(extra)})")
            for sid, value in row.items():
                if rolls[sid] == "in_six" and not 0 <= value <= 6:
                    raise ValueError(f"skill_table {sid!r}: an in-six value runs 0 to 6")
                if rolls[sid] == "percent" and value < 0:
                    raise ValueError(f"skill_table {sid!r}: a percentage can't be negative")
        return self
