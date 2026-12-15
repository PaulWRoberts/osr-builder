"""Game packs: the registry, pinned rules and the game guard.

Every ruleset records its game. A game's pack either offers a rule (its
catalogue binds the field) or pins it (``game.yaml`` ``pinned_rules`` fixes the
value). :class:`Games` holds every loaded pack; ``Games.get`` is the only way
in. May import ``aose.data.loader`` and ``aose.models`` only, never
``aose.engine``, ``aose.characters`` or ``aose.web``.
"""
from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from pathlib import Path

from aose.data.loader import GameData
from aose.models.character import CharacterSpec
from aose.models.game import DEFAULT_GAME_ID
from aose.models.omit import full_dump
from aose.models.ruleset import RuleSet

GAMES_ENV = "AOSE_GAMES"
# What a request for a game this site doesn't offer is told (a 404).
NO_SUCH_GAME_MESSAGE = "No such game."


class GameChangeError(ValueError):
    """A ruleset was asked to move to a different game."""


class UnknownGameError(LookupError):
    """No pack is loaded for the game id."""


def apply_pins(ruleset: RuleSet, data: GameData) -> RuleSet:
    """A copy of ``ruleset`` with ``data``'s pinned rules fixed and every
    catalogue rule a pinned value rules out switched off (a pin of
    ``demihumans: demihuman_classes`` leaves no ``multiclassing``).

    ``ruleset`` must already be in the pack's game: characters never mix
    games, so a ruleset of another game raises :class:`GameChangeError`
    rather than being moved. Build a ruleset for a pack as
    ``RuleSet(game=data.game.id, ...)``."""
    if ruleset.game != data.game.id:
        raise GameChangeError(f"a ruleset of game {ruleset.game!r} cannot take the pins "
                              f"of game {data.game.id!r}")
    pins = data.game.pinned_rules
    values = {**full_dump(ruleset), **pins}   # every rule, even one left out while off
    if pins:
        for setting in data.optional_rules.ruled_out_by(pins):
            if setting in values:
                values[setting] = False
    return RuleSet.model_validate(values)


def pinned_spec(spec: CharacterSpec, data: GameData) -> CharacterSpec:
    """A copy of ``spec`` with ``data``'s pins applied to its ruleset and to
    every retainer's ruleset (pins win on load). A spec or retainer of another
    game raises :class:`GameChangeError` (see :func:`apply_pins`)."""
    retainers = [r.model_copy(update={"spec": r.spec.model_copy(
        update={"ruleset": apply_pins(r.spec.ruleset, data)})}) for r in spec.retainers]
    return spec.model_copy(update={"ruleset": apply_pins(spec.ruleset, data),
                                   "retainers": retainers})


def load_pinned(spec_json: str | bytes | Mapping, data: GameData) -> CharacterSpec:
    """A stored character (JSON text or a mapping) read through ``data``'s
    pins (:func:`pinned_spec`). Services that change a stored character load
    it here and save what they loaded, so the pins are written back (OSE pins
    only values omitted from dumps, so its stored shape never changes)."""
    if isinstance(spec_json, (str, bytes)):
        spec = CharacterSpec.model_validate_json(spec_json)
    else:
        spec = CharacterSpec.model_validate(spec_json)
    return pinned_spec(spec, data)


def ensure_same_game_id(old: str, new: str) -> None:
    if old != new:
        raise GameChangeError(f"a ruleset cannot change game ({old!r} to {new!r})")


def ensure_same_game(old: RuleSet, new: RuleSet) -> None:
    ensure_same_game_id(old.game, new.game)


def mapping_game_id(subject: Mapping) -> str:
    """The game of a raw character or draft mapping: ``subject["ruleset"]["game"]``.
    Only a missing key means the default game (an old file); any other value is
    passed on so a lookup fails loudly. A ruleset that is not a mapping is a
    ``TypeError``."""
    ruleset = subject.get("ruleset", {})
    if isinstance(ruleset, RuleSet):
        return ruleset.game
    if not isinstance(ruleset, Mapping):
        raise TypeError(f"a ruleset must be a mapping, not {type(ruleset).__name__}")
    return ruleset.get("game", DEFAULT_GAME_ID)


class Games:
    """Every loaded game pack, keyed by game id.

    Every pack is loaded and reachable through :meth:`get`; ``available_ids``
    only limits what new drafts, presets and campaigns may pick. The first
    available game is the default.
    """

    def __init__(self, packs: Mapping[str, GameData], available: Sequence[str]) -> None:
        if not packs:
            raise ValueError("no game packs were loaded")
        for game_id, data in packs.items():
            if data.game.id != game_id:
                raise ValueError(
                    f"game pack {game_id!r} holds the profile of game {data.game.id!r}")
        available_ids = tuple(dict.fromkeys(available))
        unknown = [g for g in available_ids if g not in packs]
        if unknown:
            raise ValueError(f"unknown game(s) {', '.join(map(repr, unknown))} in the "
                             f"available games (loaded packs: {', '.join(packs)})")
        if not available_ids:
            raise ValueError("no game is available")
        self._packs = dict(packs)
        self.available_ids: tuple[str, ...] = available_ids
        self.default_id: str = available_ids[0]
        # Each pack's folder, where known (Games.load): the public view is
        # built from it.
        self._dirs: dict[str, Path] = {}
        # Set on a public view (see public_registry): the full registry it
        # was made from and the ids each pack's view lacks.
        self.full: Games | None = None
        self.removed: dict[str, frozenset[str]] = {}

    @classmethod
    def from_packs(cls, packs: Mapping[str, GameData],
                   available: Sequence[str] | None = None) -> Games:
        """A registry of ``packs``; every one is available unless ``available``
        names some (in order: the first is the default)."""
        if available is None:
            available = sorted(packs, key=lambda g: (packs[g].game.order, g))
        return cls(packs, available)

    @classmethod
    def load(cls, root: Path, available: Sequence[str] | None = None) -> Games:
        """Load every pack under ``root``: each subfolder holding a ``game.yaml``,
        whose id must be the folder's name.

        ``available`` defaults to the comma-separated ``AOSE_GAMES``, else to
        every pack in ``GameProfile.order``. An unknown id there is an error.
        """
        packs: dict[str, GameData] = {}
        for folder in sorted(p for p in Path(root).iterdir() if (p / "game.yaml").is_file()):
            try:
                data = GameData.load(folder)
            except ValueError as exc:  # pydantic's ValidationError included
                raise ValueError(f"game pack {folder.name!r} ({folder}): {exc}") from exc
            if data.game.id != folder.name:
                raise ValueError(f"{folder / 'game.yaml'}: id {data.game.id!r} must match "
                                 f"its folder name {folder.name!r}")
            packs[folder.name] = data
        if not packs:
            raise ValueError(f"no game packs (folders with a game.yaml) under {root}")
        if available is None:
            listed = os.environ.get(GAMES_ENV, "")
            available = [g.strip() for g in listed.split(",") if g.strip()] or None
            unknown = [g for g in available or () if g not in packs]
            if unknown:
                raise ValueError(f"{GAMES_ENV} names unknown game(s) "
                                 f"{', '.join(map(repr, unknown))} (loaded packs: "
                                 f"{', '.join(packs)})")
        games = cls.from_packs(packs, available)
        games._dirs = {g: Path(root) / g for g in packs}
        return games

    @property
    def is_public_view(self) -> bool:
        return self.full is not None

    def public_registry(self) -> Games | None:
        """The public view: each public pack's sanitized data (see
        aose/data/public.py), private packs left out; ``None`` when no
        available pack is public. Built once per registry."""
        if self.full is not None:
            return self
        if isinstance(self, _Subset):
            public = self._parent.public_registry()
            return None if public is None else public.subset(
                [g for g in self._packs if g in public._packs],
                [g for g in self.available_ids if g in public._packs])
        cached = getattr(self, "_public", False)
        if cached is not False:
            return cached
        from aose.data.public import public_pack

        packs: dict[str, GameData] = {}
        removed: dict[str, frozenset[str]] = {}
        for game_id, folder in self._dirs.items():
            view = public_pack(folder)
            if view is not None:
                packs[game_id], removed[game_id] = view
        available = [g for g in self.available_ids if g in packs]
        public = None
        if available:
            public = Games(packs, available)
            public._dirs = {g: self._dirs[g] for g in packs}
            public.full = self
            public.removed = removed
        self._public = public
        return public

    def get(self, game_id: str) -> GameData:
        try:
            return self._packs[game_id]
        except KeyError:
            raise UnknownGameError(f"no game pack is loaded for {game_id!r}") from None

    def subset(self, pack_ids: Sequence[str], available: Sequence[str] | None = None) -> Games:
        """A registry of only ``pack_ids``, for one request: a pack left out
        can't be reached through it. Its available games are ``available``
        (default: this registry's available games among ``pack_ids``).
        Resolves no pack (building one doesn't count as reading a game)."""
        packs = tuple(g for g in dict.fromkeys(pack_ids) if g in self._packs)
        if available is None:
            available = [g for g in self.available_ids if g in packs]
        available = tuple(dict.fromkeys(available))
        if available == self.available_ids and len(packs) == len(self._packs):
            return self
        return _Subset(self, packs, available)

    def names(self) -> dict[str, str]:
        """``{game id: display name}`` of the available games, in order, without
        resolving any pack (so a picker doesn't count as reading a game)."""
        return {g: self._packs[g].game.name for g in self.available_ids}

    def for_ruleset(self, ruleset: RuleSet) -> GameData:
        return self.get(ruleset.game)

    def is_available(self, game_id: str) -> bool:
        return game_id in self.available_ids

    @property
    def loaded_ids(self) -> tuple[str, ...]:
        """Every loaded pack's id, the available games first."""
        return tuple(dict.fromkeys([*self.available_ids, *self._packs]))

    def is_loaded(self, game_id: str) -> bool:
        """Whether a pack is loaded for the game, offered here or not."""
        return game_id in self._packs


class _Subset(Games):
    """:meth:`Games.subset`: lookups go through the parent's ``get`` (so
    anything watching the app's registry sees them), refused for a game
    outside the subset."""

    def __init__(self, parent: Games, packs: tuple[str, ...], available: tuple[str, ...]) -> None:
        super().__init__({g: parent._packs[g] for g in packs}, available)
        self._parent = parent
        self._dirs = {g: d for g, d in parent._dirs.items() if g in packs}
        self.full = parent.full
        self.removed = parent.removed

    def get(self, game_id: str) -> GameData:
        if game_id not in self._packs:
            raise UnknownGameError(f"game {game_id!r} isn't reachable here")
        return self._parent.get(game_id)


def view_lacks(spec: CharacterSpec, view: Games) -> bool:
    """Whether a character uses anything the public view ``view`` lacks: an
    id the view removed (a class, item, spell, material or rule value of a
    private source) anywhere in it, or a rule its pins would change. Such a
    character is refused whole rather than shown in part, and never saved
    through the view. Always ``False`` for a full registry."""
    if view.full is None:
        return False
    game = spec.ruleset.game
    removed = view.removed.get(game)
    if removed is None:
        return True  # a private game: the view has no pack for it
    if removed and not removed.isdisjoint(_strings(_without_rules(spec.model_dump(mode="json")))):
        return True
    view_data, full_data = view.get(game), view.full.get(game)
    if any(rules_beyond_view(r, view_data, full_data)
           for r in [spec.ruleset, *(h.spec.ruleset for h in spec.retainers)]):
        return True
    return pinned_spec(spec, view_data) != pinned_spec(spec, full_data)


def rules_beyond_view(ruleset: RuleSet, view_data: GameData, full_data: GameData) -> bool:
    """Whether a ruleset holds a value the view doesn't offer (a private
    source's option, such as slot encumbrance) or that its pins would change."""
    if view_data.optional_rules.unoffered_values(ruleset):
        return True
    return apply_pins(ruleset, view_data) != apply_pins(ruleset, full_data)


def _without_rules(node):
    """The spec's JSON without its rulesets (their field names aren't
    content; the pins check covers their values)."""
    if isinstance(node, dict):
        return {k: _without_rules(v) for k, v in node.items() if k != "ruleset"}
    if isinstance(node, list):
        return [_without_rules(v) for v in node]
    return node


def _strings(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(key, str):
                yield key
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)
    elif isinstance(node, str):
        yield node
