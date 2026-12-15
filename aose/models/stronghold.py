"""Strongholds (OSE Advanced, *Strongholds*, pp123–127).

Three groups of models:

* **Book data** (``data/<game>/strongholds.yaml``): the structure price list (p126),
  the interior features (p127) and the constants behind the formulas for
  non-standard towers, bastions and walls, interiors, town building, time and
  engineers.
* **Class grant**: ``ClassFeature.stronghold`` marks the feature that lets a
  class build, and any price factor (a cleric in favour builds at half price).
* **Character record**: ``CharacterSpec.strongholds`` — each a plan of priced
  lines and, once built, the record of what the character owns.

The arithmetic lives in ``aose/engine/strongholds.py``.
"""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

Material = Literal["stone", "wood"]


# ── Book data ───────────────────────────────────────────────────────────────

class StructureDef(BaseModel):
    """One row of the Structure Prices table (p126)."""
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    cost_gp: int = Field(gt=0)
    # each: a whole structure; 100ft: per 100' of length (wall, moat);
    # section: per 10' × 10' × 10' section (subterranean delving).
    per: Literal["each", "100ft", "section"] = "each"
    material: Material
    dimensions: str = ""
    description: str = ""
    page: int | None = None


class InteriorDef(BaseModel):
    """One row of the Structure Interior Features table (p127)."""
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    dimensions: str = ""
    cost_gp: int = Field(gt=0)
    # Doors and trapdoors may be made secret at 5 × the normal cost.
    can_be_secret: bool = False


class WallRates(BaseModel):
    """Castle wall cost per 100' of length by height (p126)."""
    model_config = ConfigDict(extra="forbid")

    base_height_ft: int = 20
    base_gp: int = 5000
    step_height_ft: int = 30
    step_gp: int = 7500
    extra_per_10ft_gp: int = 5000
    max_height_ft: int = 60


class TowerRates(BaseModel):
    """Non-standard towers (p126): each 10' of height up to the base diameter
    costs ``low_gp`` × the diameter, each 10' above it ``high_gp`` × the
    diameter; the height is at most ``max_height_factor`` × the diameter.
    Bastions follow the tower rule × ``bastion_factor``."""
    model_config = ConfigDict(extra="forbid")

    low_gp: int = 200
    high_gp: int = 400
    max_height_factor: int = 2
    bastion_factor: float = 0.5


class StrongholdConstants(BaseModel):
    model_config = ConfigDict(extra="forbid")

    interior_simple_rate: float = 0.25          # simple approach: +25% (p127)
    town_discount: dict[Material, float] = Field(  # building in towns (p124)
        default_factory=lambda: {"stone": 0.6, "wood": 0.8})
    gp_per_day: int = 500                       # one day per 500gp (p124)
    gp_per_engineer: int = 100000               # one engineer per 100,000gp (p124)
    engineer_wage_gp: int = 750                 # per month (p120)
    days_per_month: int = 30
    tower: TowerRates = Field(default_factory=TowerRates)
    wall: WallRates = Field(default_factory=WallRates)


class StrongholdRules(BaseModel):
    """Everything ``data/<game>/strongholds.yaml`` holds."""
    model_config = ConfigDict(extra="forbid")

    structures: list[StructureDef]
    interior_features: list[InteriorDef]
    constants: StrongholdConstants = Field(default_factory=StrongholdConstants)
    wall_id: str = "wall_castle"                # the run priced by WallRates
    moat_id: str = "moat"

    @model_validator(mode="after")
    def _unique_and_known(self):
        for label, rows in (("structure", self.structures), ("interior feature", self.interior_features)):
            seen: set[str] = set()
            for row in rows:
                if row.id in seen:
                    raise ValueError(f"strongholds.yaml: duplicate {label} id {row.id!r}")
                seen.add(row.id)
        for rid in (self.wall_id, self.moat_id):
            row = self.structure(rid)
            if row is None or row.per != "100ft":
                raise ValueError(f"strongholds.yaml: {rid!r} must be a per-100ft structure")
        return self

    def structure(self, sid: str) -> StructureDef | None:
        return next((s for s in self.structures if s.id == sid), None)

    def feature(self, fid: str) -> InteriorDef | None:
        return next((f for f in self.interior_features if f.id == fid), None)


# ── Class grant ─────────────────────────────────────────────────────────────

class StrongholdGrant(BaseModel):
    """On a ``ClassFeature``: the class may build a stronghold from the
    feature's ``gained_at_level``. ``price_factor`` < 1 is a discount that
    applies only under ``price_condition`` (the player ticks *in favour*)."""
    model_config = ConfigDict(extra="forbid")

    price_factor: float = Field(1.0, gt=0, le=1)
    price_condition: str | None = None

    @model_validator(mode="after")
    def _condition_for_discount(self):
        if self.price_factor < 1 and not self.price_condition:
            raise ValueError("a stronghold price_factor below 1 needs a price_condition")
        return self


# ── Character record ────────────────────────────────────────────────────────

class _Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line_id: str


class StructureLine(_Line):
    """A fixed-price structure from the table, ``count`` of them."""
    kind: Literal["structure"] = "structure"
    structure_id: str
    count: int = Field(1, ge=1, le=999)


class RunLine(_Line):
    """A length of castle wall (with a height) or of moat."""
    kind: Literal["run"] = "run"
    structure_id: str
    length_ft: int = Field(ge=10, le=100000)
    height_ft: int | None = Field(None, ge=10, le=1000)


class DelvingLine(_Line):
    """Subterranean delving, in 10' × 10' × 10' sections."""
    kind: Literal["delving"] = "delving"
    sections: int = Field(ge=1, le=100000)


class TowerLine(_Line):
    """A designed tower (or bastion) of non-standard size, priced by formula."""
    kind: Literal["tower"] = "tower"
    diameter_ft: int = Field(ge=10, le=1000)
    height_ft: int = Field(ge=10, le=2000)
    bastion: bool = False
    count: int = Field(1, ge=1, le=999)


class InteriorLine(_Line):
    """An interior feature (detailed approach only)."""
    kind: Literal["interior"] = "interior"
    feature_id: str
    count: int = Field(1, ge=1, le=99999)
    secret: bool = False


class OtherLine(_Line):
    """A referee-priced item, e.g. buying an existing building. Never
    discounted."""
    kind: Literal["other"] = "other"
    label: str = Field(min_length=1, max_length=80)
    cost_gp: int = Field(ge=0, le=100_000_000)


PlanLine = Annotated[
    Union[StructureLine, RunLine, DelvingLine, TowerLine, InteriorLine, OtherLine],
    Field(discriminator="kind"),
]


StrongholdStatus = Literal["plan", "approved", "building", "complete"]


class Approval(BaseModel):
    """The referee's approval of a plan (Strict Mode, p124 step 4): the
    figures as approved, frozen so later edits or data changes move nothing."""
    model_config = ConfigDict(extra="forbid")

    by: str = Field("", max_length=80)
    value_gp: int = Field(ge=0)
    price_gp: int = Field(ge=0)
    price_factor: float = Field(1.0, gt=0, le=1)
    days_total: int = Field(ge=0)
    engineers_required: int = Field(ge=0)
    engineers_book: int = Field(0, ge=0)     # the book's count, kept when waived
    engineers_waived: bool = False
    delivery_months: int = Field(0, ge=0, le=60)
    buy: bool = False                        # approved to buy outright, not to build


class ConstructionState(BaseModel):
    """A stronghold being built (or bought): fixed at Begin from the estimate
    or the approval. The engineers are ``HiredSpecialist`` rows tied to the
    stronghold (``project``)."""
    model_config = ConfigDict(extra="forbid")

    value_gp: int = Field(ge=0)
    price_gp: int = Field(ge=0)
    price_paid_gp: int = Field(0, ge=0)
    days_total: int = Field(ge=0)
    engineers_required: int = Field(0, ge=0)
    engineers_book: int = Field(0, ge=0)     # restored by un-waiving mid-build
    delivery_months: int = Field(0, ge=0, le=60)
    delivery_done: int = Field(0, ge=0)
    days_done: int = Field(0, ge=0)
    wages_paid_gp: int = Field(0, ge=0)
    bought: bool = False


class Stronghold(BaseModel):
    """A planned or built stronghold (any building the character owns)."""
    model_config = ConfigDict(extra="forbid")

    instance_id: str
    name: str = Field(min_length=1, max_length=80)
    site: Literal["wilderness", "town"] = "wilderness"
    site_note: str = Field("", max_length=400)
    status: StrongholdStatus = "plan"
    interior: Literal["none", "simple", "detailed"] = "simple"
    in_favour: bool = False
    engineers_waived: bool = False
    lines: list[PlanLine] = Field(default_factory=list)
    notes: str = Field("", max_length=4000)
    approval: Approval | None = None
    construction: ConstructionState | None = None
