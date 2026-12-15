"""A portrait in a game pack's library (``data/<game>/portraits/``).

The manifest ``portraits.yaml`` lists them in order; each ``id`` names two
files beside it: ``<id>.webp`` (the sheet image) and ``<id>.thumb.webp`` (the
picker thumbnail). ``tools/portraits.py`` builds both from source PNGs.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

# The two files of a portrait, by id.
SHEET_SUFFIX = ".webp"
THUMB_SUFFIX = ".thumb.webp"


class Portrait(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    # The races it is offered first for; a race's default is its first
    # portrait in manifest order.
    races: list[str] = Field(min_length=1)
    # A short caption beside the race name ("Female, bearded").
    label: str | None = None
    # Set only when every race it shows comes from one private source, so the
    # public view drops it like any other entry of that source.
    source: str | None = None
    # Set by the loader: a fingerprint of both files, for cache busting.
    version: str = ""

    @property
    def sheet_file(self) -> str:
        return self.id + SHEET_SUFFIX

    @property
    def thumb_file(self) -> str:
        return self.id + THUMB_SUFFIX
