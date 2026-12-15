from typing import Literal

from pydantic import ConfigDict

from .game import DEFAULT_CORE_SOURCE
from .source import CoreTagged


class SpellList(CoreTagged):
    """A spell pool / tradition (e.g. magic_user, druid).  Its ``caster_type``
    decides whether classes casting from it are arcane (spellbook, limited
    known) or divine (knows the whole list, prays daily).  Classes reference a
    list by id via ``CharClass.spell_lists``; spells via ``Spell.spell_lists``.
    """
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    caster_type: Literal["arcane", "divine", "mental"]
    source: str = DEFAULT_CORE_SOURCE
    # Where the entry sits in its book ("PB p96"): the public view points
    # readers there in place of the book's text.
    page: str = ""
    # In the 1981 Basic/Expert game (data/<game>/bx_content.yaml; set by the loader).
    bx: bool = False
    description: str | None = None
