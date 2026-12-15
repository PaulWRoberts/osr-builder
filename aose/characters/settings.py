"""The user's own rules presets and their default preset.

Settings live in one JSON file: the project root locally (gitignored),
``users/<uid>/settings.json`` when hosted. Shape::

    {"presets": [{"id", "name", "ruleset"}...],
     "default_presets": {"<game id>": "<preset id>"}}

The default preset is the user's explicit pick on the settings page, one per
game: a new character starts with its game's default (and opens on the
abilities step). A new character
draft snapshots its preset's ruleset, so later edits to a preset never alter
existing characters. Each preset's ruleset passes through the shared shape
converter on read, so older presets keep working. A missing, unparsable or
pre-preset file (``{"ruleset": ...}``) reads as empty settings. An older
file's ``last_used`` or single ``default_preset`` reads as the OSE default.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError, model_validator

from aose.data.games import DEFAULT_GAME_ID, apply_pins
from aose.engine.presets import Preset, builtin_presets
from aose.models import RuleSet
from aose.models.upgrade import upgrade_ruleset_dict

DEFAULT_SETTINGS_PATH = Path(__file__).resolve().parent.parent.parent / "settings.json"


class UserPreset(BaseModel):
    id: str
    name: str
    ruleset: RuleSet


def _legacy_defaults(raw) -> dict[str, str]:
    """The ``default_presets`` of a settings mapping: the new key when present
    (non-string entries dropped), else an old single ``default_preset`` (or
    ``last_used``) read as the default game's default."""
    chosen = raw.get("default_presets")
    if isinstance(chosen, dict):
        return {k: v for k, v in chosen.items() if isinstance(k, str) and isinstance(v, str)}
    old = raw.get("default_preset", raw.get("last_used"))
    return {DEFAULT_GAME_ID: old} if isinstance(old, str) else {}


class UserSettings(BaseModel):
    presets: list[UserPreset] = Field(default_factory=list)
    default_presets: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _old_default(cls, values):
        """An old single ``default_preset`` (or ``last_used``) is OSE's default."""
        if isinstance(values, dict):
            legacy = _legacy_defaults(values)
            values = {k: v for k, v in values.items() if k not in ("default_preset", "last_used")}
            values["default_presets"] = legacy
        return values


def load_user_settings(settings_path: Path) -> UserSettings:
    """The saved presets, or empty settings for a missing, unparsable or
    old-shape file. A preset that no longer validates is dropped on its own,
    so one bad entry never costs the user the rest."""
    try:
        raw = json.loads(Path(settings_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return UserSettings()
    if not isinstance(raw, dict) or "presets" not in raw or not isinstance(raw["presets"], list):
        return UserSettings()
    presets = []
    for entry in raw["presets"]:
        if isinstance(entry, dict) and isinstance(entry.get("ruleset"), dict):
            entry = {**entry, "ruleset": upgrade_ruleset_dict(entry["ruleset"])}
        try:
            presets.append(UserPreset.model_validate(entry))
        except ValidationError:
            continue
    return UserSettings(presets=presets, default_presets=_legacy_defaults(raw))


def save_user_settings(settings_path: Path, settings: UserSettings) -> None:
    """Replace the settings file atomically (temp file + ``os.replace``), so a
    crash mid-write never leaves a truncated file that reads as empty."""
    settings_path = Path(settings_path)
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=settings_path.parent, prefix=settings_path.stem + ".",
                                suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(settings.model_dump(), handle, indent=2)
        os.replace(temp, settings_path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def all_presets(data, user_settings: UserSettings) -> list[Preset]:
    """``data``'s game's presets: the built-ins (computed from the catalogue),
    then the user's own that belong to the game, each with the game's pins
    applied (as the built-ins have them)."""
    return builtin_presets(data) + [
        Preset(p.id, p.name, apply_pins(p.ruleset, data), builtin=False)
        for p in user_settings.presets
        if p.ruleset.game == data.game.id]


def resolve_preset(data, user_settings: UserSettings, preset_id: str) -> Preset | None:
    return next((p for p in all_presets(data, user_settings) if p.id == preset_id), None)


def default_preset_id(data, user_settings: UserSettings) -> str:
    """The user's default preset for this game while it still exists, else the
    game's first preset."""
    chosen = user_settings.default_presets.get(data.game.id)
    if chosen is not None and resolve_preset(data, user_settings, chosen) is not None:
        return chosen
    return data.game.first_preset


def default_preset(data, user_settings: UserSettings) -> Preset:
    """The preset a new independent character starts from (the default, else
    the game's first preset). Never None: with that gone too (a catalogue
    without presets) the first preset there is, else the plain default
    ruleset of the game with its pins."""
    preset = resolve_preset(data, user_settings, default_preset_id(data, user_settings))
    if preset is not None:
        return preset
    presets = all_presets(data, user_settings)
    if presets:
        return presets[0]
    return Preset(data.game.first_preset, "Default rules",
                  apply_pins(RuleSet(game=data.game.id), data))


def default_ruleset(data, settings_path: Path) -> RuleSet:
    """The ruleset a new independent character (or campaign) starts from."""
    return default_preset(data, load_user_settings(settings_path)).ruleset
