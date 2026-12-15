import json
import os
import re
import uuid
from pathlib import Path

from aose.models import CharacterSpec, RuleSet
from aose.characters.database import HostedCharacters
from aose.data.games import apply_pins, ensure_same_game_id, mapping_game_id

DEFAULT_CHARACTERS_DIR = Path("characters")
CharacterStorage = Path | HostedCharacters


_CHARACTER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class InvalidCharacterId(ValueError):
    """Raised by safe_character_id for a value that isn't a valid character id."""


NOT_IN_VIEW_MESSAGE = "This character uses content that isn't available on this site."


class NotInView(LookupError):
    """A character uses content the request's public view lacks (see
    :func:`aose.data.games.view_lacks`): refused whole, never shown in part or
    saved through the view. ``name`` is the character's, for its index card."""

    def __init__(self, name: str = ""):
        super().__init__(NOT_IN_VIEW_MESSAGE)
        self.name = name


def check_view(spec: CharacterSpec, games) -> CharacterSpec:
    """``spec``, or :class:`NotInView` when ``games`` is a public view that
    lacks something it uses."""
    from aose.data.games import view_lacks
    if games is not None and getattr(games, "full", None) is not None and view_lacks(spec, games):
        raise NotInView(spec.name)
    return spec


class CharacterRulesConflict(ValueError):
    """An owner attempted to replace a campaign's effective character policy."""


class StorageLimitReached(ValueError):
    """A hosted user already holds as many characters as one account may
    (``AOSE_MAX_CHARACTERS``, default :data:`DEFAULT_MAX_CHARACTERS`)."""


DEFAULT_MAX_CHARACTERS = 200


def max_characters() -> int:
    try:
        return int(os.environ.get("AOSE_MAX_CHARACTERS", DEFAULT_MAX_CHARACTERS))
    except ValueError:
        return DEFAULT_MAX_CHARACTERS


class CharacterEmployed(ValueError):
    """A for-hire character is out on hire: its record is locked until the
    retainer is dismissed (spec 2026-12-11-hireable-characters). 409."""


class ForHireRule(ValueError):
    """A character for hire may hold no retainers, animals, vehicles,
    strongholds or specialists. 400."""


def _employed_message(employment: dict, name: str = "") -> str:
    who = employment.get("employer_name") or "another character"
    return (f"{name or 'This character'} is employed by {who}. Manage them from "
            f"{who}'s sheet until they are dismissed.")


def _check_for_hire(spec: CharacterSpec) -> None:
    if spec.for_hire:
        from aose.engine.retainers import companion_kind
        kind = companion_kind(spec)
        if kind:
            raise ForHireRule(f"{spec.name} is for hire, and a retainer for hire can't have {kind}.")


def stored_employment(character_id: str, characters_dir: "CharacterStorage") -> dict | None:
    """The stored record's ``employment`` (a dict), or None when it is free or
    missing. Hosted: whoever owns it."""
    if isinstance(characters_dir, HostedCharacters):
        with characters_dir.database.connect() as conn:
            row = conn.execute("SELECT json_extract(spec, '$.employment') FROM characters "
                               "WHERE id = ?", (safe_character_id(character_id),)).fetchone()
        return json.loads(row[0]) if row and row[0] else None
    path = _character_path(character_id, characters_dir)
    try:
        with path.open("r", encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return None    # missing or unreadable: no record out on hire (as for its game)
    return (raw.get("employment") if isinstance(raw, dict) else None) or None


def safe_character_id(character_id: str) -> str:
    """Return ``character_id`` if it is a path-safe token, else raise ``InvalidCharacterId``.

    Ids are normally minted by :func:`new_character_id`, but they also arrive from URL
    path params and from the share registry — both untrusted. Validating here,
    at the one place paths are built, means no call site can forget.

    ``InvalidCharacterId`` subclasses ``ValueError`` — the pydantic
    ``ValidationError`` raised by a corrupted or stale character file is also
    a ``ValueError`` in v2, so route handlers must catch this narrower type
    rather than bare ``ValueError`` to avoid misreporting a broken file as
    "not found".

    Lives here rather than beside ``safe_uid`` in ``aose/web/auth/identity.py``
    because ``aose/characters/`` must not import from ``aose/web/``, and
    character ids exist with auth off too.
    """
    if not _CHARACTER_ID_RE.match(character_id or ""):
        raise InvalidCharacterId(f"unsafe character id: {character_id!r}")
    return character_id


def _character_path(character_id: str, characters_dir: Path) -> Path:
    return characters_dir / f"{safe_character_id(character_id)}.json"


def new_character_id() -> str:
    """A permanent, random, path-safe id for a newly created character.

    Never derived from the name, so renaming a character keeps its URL.
    """
    return uuid.uuid4().hex


def list_character_ids(characters_dir: CharacterStorage = DEFAULT_CHARACTERS_DIR) -> list[str]:
    if isinstance(characters_dir, HostedCharacters):
        with characters_dir.database.connect() as conn:
            return [row[0] for row in conn.execute(
                "SELECT id FROM characters WHERE owner_uid = ? ORDER BY id", (characters_dir.uid,))]
    if not characters_dir.exists():
        return []
    return sorted(p.stem for p in characters_dir.glob("*.json"))


def load_character(
    character_id: str, characters_dir: CharacterStorage = DEFAULT_CHARACTERS_DIR,
    *, identity: str | None = None,
) -> CharacterSpec:
    if isinstance(characters_dir, HostedCharacters):
        row = characters_dir.row(safe_character_id(character_id), identity=identity)
        spec = check_view(CharacterSpec.model_validate_json(row["spec"]), characters_dir.games)
        characters_dir.loaded_revisions[character_id] = row["revision"]
        characters_dir.loaded_identities[character_id] = row["id"]
        return spec
    path = _character_path(character_id, characters_dir)
    if not path.exists():
        raise FileNotFoundError(f"No character at {path}")
    with path.open("r", encoding="utf-8") as f:
        raw = json.load(f)
    return CharacterSpec.model_validate(raw)


def save_character(
    character_id: str,
    spec: CharacterSpec,
    characters_dir: CharacterStorage = DEFAULT_CHARACTERS_DIR,
    *, release: bool = False,
) -> Path | str:
    """Write ``spec``. A record whose stored copy is out on hire
    (``employment``) is locked: only the check-out/check-in paths pass
    ``release=True``."""
    _check_for_hire(spec)
    if not release:
        employment = stored_employment(character_id, characters_dir)
        if employment is not None:
            raise CharacterEmployed(_employed_message(employment, spec.name))
    if isinstance(characters_dir, HostedCharacters):
        safe_character_id(character_id)
        with characters_dir.database.transaction() as conn:
            assigned = None
            has_campaigns = conn.execute("""SELECT 1 FROM sqlite_master
                WHERE type = 'table' AND name = 'assignments'""").fetchone()
            if has_campaigns:
                assigned = conn.execute("""SELECT c.spec, p.ruleset AS campaign_rules, a.grandfathered_items,
                    p.strict_mode, a.grant_roll_modifier FROM characters c
                    JOIN assignments a ON a.character_id = c.id
                    JOIN campaigns p ON p.id = a.campaign_id
                    WHERE c.owner_uid = ? AND c.id = ?""",
                    (characters_dir.uid, character_id)).fetchone()
                if assigned:
                    before = CharacterSpec.model_validate_json(assigned["spec"])
                    # Routes write the spec with its game's pins applied
                    # (spec_and_game), so the stored rules are pinned the same
                    # way before they are compared: a pin added after the
                    # character was stored is not a rules change.
                    data = (None if characters_dir.games is None
                            else characters_dir.games.for_ruleset(before.ruleset))
                    rules_before = before.ruleset if data is None else apply_pins(before.ruleset, data)
                    if rules_before != spec.ruleset:
                        raise CharacterRulesConflict("Campaign rules and content are controlled by the GM.")
                    from aose.campaigns.content import (
                        CampaignContentError, campaign_acquisitions_changed, validate_campaign_acquisitions,
                    )
                    if data is None:
                        if campaign_acquisitions_changed(before, spec):
                            raise CampaignContentError("Game data is required to validate campaign acquisitions.")
                    else:
                        validate_campaign_acquisitions(
                            before, spec, rules_before, data,
                            canonical_rules=RuleSet.model_validate_json(assigned["campaign_rules"]),
                            grandfathered_items=json.loads(assigned["grandfathered_items"]),
                            grant_roll_modifier=(int(assigned["grant_roll_modifier"])
                                                 if assigned["strict_mode"] else None))
            if assigned:
                stored = assigned["spec"]
            else:
                existing = conn.execute("SELECT spec FROM characters WHERE owner_uid = ? AND id = ?",
                                        (characters_dir.uid, character_id)).fetchone()
                stored = existing["spec"] if existing else None
                if existing is None:
                    held = conn.execute("SELECT COUNT(*) FROM characters WHERE owner_uid = ?",
                                        (characters_dir.uid,)).fetchone()[0]
                    if held >= max_characters():
                        raise StorageLimitReached(
                            f"This account already has {held} characters, the most one account "
                            "can keep. Delete one to make room.")
            if stored is not None:
                ensure_same_game_id(mapping_game_id(json.loads(stored)), spec.ruleset.game)
            # A foreign owner's id matches no update row, so row() below raises.
            conn.execute("""INSERT INTO characters(id, owner_uid, spec, revision)
                VALUES (?, ?, ?, 1) ON CONFLICT(id) DO UPDATE
                SET spec = excluded.spec, revision = characters.revision + 1
                WHERE characters.owner_uid = excluded.owner_uid""",
                (character_id, characters_dir.uid, spec.model_dump_json()))
            row = characters_dir.row(character_id)
            characters_dir.loaded_revisions[character_id] = row["revision"]
            characters_dir.loaded_identities[character_id] = row["id"]
            return row["id"]
    path = _character_path(character_id, characters_dir)
    try:
        stored_game = mapping_game_id(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, AttributeError, TypeError):
        stored_game = None   # no readable prior file: no prior game
    if stored_game is not None:
        ensure_same_game_id(stored_game, spec.ruleset.game)
    characters_dir.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(spec.model_dump(mode="json"), f, indent=2)
    return path


def delete_character(
    character_id: str, characters_dir: CharacterStorage = DEFAULT_CHARACTERS_DIR
) -> None:
    employment = stored_employment(character_id, characters_dir)
    if employment is not None:
        raise CharacterEmployed(_employed_message(employment))
    if isinstance(characters_dir, HostedCharacters):
        safe_character_id(character_id)
        with characters_dir.database.transaction() as conn:
            conn.execute("DELETE FROM characters WHERE owner_uid = ? AND id = ?",
                         (characters_dir.uid, character_id))
        return
    path = _character_path(character_id, characters_dir)
    if path.exists():
        path.unlink()


def release_character(
    record_id: str, spec: CharacterSpec, *, employer_id: str, retainer_id: str,
    characters_dir: CharacterStorage,
) -> bool:
    """Check a dismissed retainer back in: overwrite its record with ``spec``
    (already freed). Only a record whose stored ``employment`` names this
    employer and retainer is written; hosted, whoever owns it (a referee's
    campaign offer is written by the employer's owner). Returns False when no
    such record is out (deleted, or never had one): the caller makes a new one."""
    employment = stored_employment(record_id, characters_dir)
    if not employment or employment.get("employer_id") != employer_id \
            or employment.get("retainer_id") != retainer_id:
        return False
    if isinstance(characters_dir, HostedCharacters):
        with characters_dir.database.transaction() as conn:
            conn.execute("UPDATE characters SET spec = ?, revision = revision + 1 WHERE id = ?",
                         (spec.model_dump_json(), record_id))
        return True
    save_character(record_id, spec, characters_dir, release=True)
    return True
