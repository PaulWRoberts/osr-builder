from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .game import DEFAULT_CORE_SOURCE

# The shelves a source sits on in the rules form: the core game, supplements
# (closest to core), Carcass Crawler issues, adventures.
SourceGroup = Literal["core", "supplement", "carcass_crawler", "adventure"]
SOURCE_GROUPS: tuple[str, ...] = ("core", "supplement", "carcass_crawler", "adventure")


class Source(BaseModel):
    """A published content source (rulebook).  Content models reference a
    source by id via their ``source`` field. Core content is always in play
    (``RuleSet.core_content`` may narrow it to B/X); any other source's content
    is in play only when its id is in ``RuleSet.content_sources``."""
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    publisher: str
    core: bool = False
    group: SourceGroup = "supplement"
    # The name within its group ("Issue 1" under Carcass Crawler).
    short_name: str | None = None

    @property
    def label(self) -> str:
        return self.short_name or self.name


class CoreTagged(BaseModel):
    """Mixin for content that names a ``source`` (and maybe
    ``additional_sources``). ``core_source`` is the id of the pack's core book
    (the loader sets it from ``GameProfile.core_source``; an object built by
    hand defaults to :data:`DEFAULT_CORE_SOURCE`) and :attr:`is_core` says
    whether the object is sourced from it, so the engine never needs the id.
    Runtime only: never dumped or stored."""
    core_source: str = Field(default=DEFAULT_CORE_SOURCE, exclude=True, repr=False)

    @property
    def is_core(self) -> bool:
        return self.core_source in (self.source, *getattr(self, "additional_sources", ()))
