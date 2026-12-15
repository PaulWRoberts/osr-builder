"""A campaign's shared Party stash — the owned-thing lists a party holds in
common (see ``aose/engine/party_stash.py`` and ``aose/campaigns/party_stash.py``).

Top-level things sit at ``StorageLocation(kind="stashed")``; things inside a
stash container keep their ``kind="container"`` pointer to it, exactly as in a
character's own record."""
from pydantic import BaseModel, ConfigDict, Field

from .character import ContainerInstance, ItemInstance, MagicItemInstance, SpellSource
from .storage import CoinStack
from .valuable import GemStack, JewelleryPiece


class PartyStash(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ItemInstance] = Field(default_factory=list)
    magic_items: list[MagicItemInstance] = Field(default_factory=list)
    containers: list[ContainerInstance] = Field(default_factory=list)
    coins: list[CoinStack] = Field(default_factory=list)
    gems: list[GemStack] = Field(default_factory=list)
    jewellery: list[JewelleryPiece] = Field(default_factory=list)
    spell_sources: list[SpellSource] = Field(default_factory=list)
    other_possessions: list[str] = Field(default_factory=list)
