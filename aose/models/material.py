from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .game import DEFAULT_CORE_SOURCE
from .source import CoreTagged
from .enchantment import AppliesTo

Nature = Literal["weapon", "armor", "shield", "ammunition"]


class MaterialEffect(BaseModel):
    """What a material does to one nature of item (Issue 5 p16-17)."""
    model_config = ConfigDict(extra="forbid")

    ac_adjust: int = 0              # + is better (adamantine +1, bone/bronze -1)
    attack_adjust: int = 0
    damage_adjust: int = 0
    halve_damage: bool = False      # used by condition only; kept for one effect shape
    weight_multiplier: float = 1.0
    movement_impact: Literal["none", "leather", "medium", "metal"] | None = None
    breakage: Literal["bend", "break"] | None = None
    notes: list[str] = Field(default_factory=list)


class MaterialPrice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["dominant_table", "steel_multiplier"]
    multiplier: float = 1.0
    # ammunition catalog id -> steel-dominant gp per unit
    unit_prices: dict[str, float] = Field(default_factory=dict)


class MaterialExtension(CoreTagged):
    """A wider fit that switches on with another rule (silver, enhanced)."""
    model_config = ConfigDict(extra="forbid")

    rule: str                       # RuleSet bool field
    source: str                     # the book defining that rule; it must be in play too
    applies_to: AppliesTo


class Material(CoreTagged):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    source: str = DEFAULT_CORE_SOURCE
    # The book page it is described on ("CC5 p16"), for the public view's pointer.
    page: str | None = None
    bx: bool = False
    rule: str | None = None         # RuleSet bool field gating it; None = always
    applies_to: AppliesTo
    extended_by: MaterialExtension | None = None
    effects: dict[Nature, MaterialEffect]
    price: MaterialPrice
    description: str | None = None
    # A buyer's wait, shown on the shop row and the receipt line ("Made to
    # order: ready in 2d6 days"). Text only: the item arrives at once.
    wait: str | None = None
