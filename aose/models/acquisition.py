"""One line of an acquisition — a thing being bought, awarded or added.

The single wire/storage shape shared by the sheet shop, the creation wizard and
GM campaign awards (see ``aose/engine/acquire.py``)."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool


class AcquisitionLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["catalog", "enchanted", "spell_source", "gem", "jewellery", "possession"]
    catalog_id: str = ""        # catalog item, or the base for ``enchanted``
    enchantment_id: str = ""
    material_id: str = ""       # catalog/enchanted lines: "" = steel (or not a material item)
    count: int = Field(1, ge=1, le=1000)
    identified: StrictBool = True   # strict: it decides whether a player learns a true name
    appearance: str = Field("", max_length=200)
    source_kind: Literal["scroll", "spellbook"] = "scroll"
    caster_type: Literal["arcane", "divine"] = "arcane"
    spell_ids: list[str] = Field(default_factory=list, max_length=1000)
    # Parallel to ``spell_ids``: which entries are written in reversed form
    # (empty = none).
    reversed: list[StrictBool] = Field(default_factory=list, max_length=1000)
    list_id: str = ""
    name: str = Field("", max_length=200)
    author: str = Field("", max_length=200)
    language: str = Field("Common", max_length=200)
    value: int | None = None    # gp per gem/jewellery piece; None on jewellery = roll 3d6x100
    damaged: StrictBool = False
    label: str = Field("", max_length=200)
    text: str = Field("", max_length=2000)


class ShopReceiptLine(BaseModel):
    """One purchase on a shop visit's receipt: what was bought, what it cost,
    and what a Return takes back (``acquire.return_purchase``). Stackable
    goods merge into the stacks the character holds, so they go back by
    catalog id and material, ``units`` of them; anything else goes back by
    the ``instances`` the purchase created."""
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    catalog_id: str
    material_id: str = ""
    units: int = Field(1, ge=1)
    paid_cp: int = Field(0, ge=0)
    stacked: bool = False
    instances: list[str] = Field(default_factory=list)
    # The material's made-to-order wait (DPB p119), shown on the line.
    wait: str | None = None
