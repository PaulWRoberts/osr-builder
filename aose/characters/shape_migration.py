"""Hosted startup migration: rewrite stored pre-2026 shapes in place.

The hosted SQLite DB holds tester data, so every column that stores a
serialised ``CharacterSpec`` or ``RuleSet`` goes through the shared converter
(:mod:`aose.models.upgrade`) inside the caller's transaction:

- ``characters.spec`` (retainers included)
- ``campaigns.ruleset``; when the ``campaigns.strict_mode`` column is first
  added, the policy's old ``strict_mode`` is copied into it (Strict Mode is
  campaign-wide); afterwards the column alone is the truth
- ``assignments.rules_overrides`` (keys renamed, values translated; an
  exception the conversion leaves equal to the policy is dropped)
- ``operation_recipients.before_spec`` / ``after_spec`` and the recipient specs
  inside ``operations.payload`` (receipts: a shape translation, not a content
  change, so award reversal still matches the migrated live character)
- the recipient specs inside ``award_previews.payload``, re-dumped through
  ``CharacterSpec`` because confirming a preview compares them to
  ``spec.model_dump(mode="json")`` of the live character

No other table stores either shape: ``party_stashes.contents`` and
``operation_stash.*_contents`` are ``PartyStash`` dumps, ``treasure_packages``
holds coins and acquisition lines, the rest are ids and text.

Per-user wizard drafts (``users/<uid>/drafts/*.json``) are upgraded too.
``users/<uid>/settings.json`` is not rewritten: its loader passes each
preset's ruleset through the same converter on read.
``campaigns.rules_revision`` is never touched: the rules mean the same thing,
so in-flight campaign drafts keep matching their policy.

Idempotent: only a row or file whose content changes is written, and the
converter leaves the current shape alone, so a second run returns 0.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Callable

from aose.models.upgrade import upgrade_ruleset_dict, upgrade_spec_dict

log = logging.getLogger(__name__)

_STRICT_COLUMN = ("ALTER TABLE campaigns ADD COLUMN strict_mode "
                  "INTEGER NOT NULL DEFAULT 0 CHECK(strict_mode IN (0,1))")
_MISSING = object()


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _parse(text: Any) -> Any:
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _tables(conn) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _columns(conn, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _spec(value: Any) -> Any:
    return upgrade_spec_dict(value) if isinstance(value, dict) else value


def _canonical_spec(value: Any) -> Any:
    """The upgraded spec exactly as ``CharacterSpec`` dumps it (mode="json").
    A spec that no longer validates keeps its upgraded dict: confirming that
    preview then fails as out of date, which is the right answer."""
    from aose.models import CharacterSpec
    upgraded = _spec(value)
    if not isinstance(upgraded, dict):
        return upgraded
    try:
        return CharacterSpec.model_validate(upgraded).model_dump(mode="json")
    except ValueError:
        return upgraded


def _recipient_specs(convert: Callable[[Any], Any]) -> Callable[[Any], Any]:
    """Convert ``before_spec``/``after_spec`` of each recipient in a payload."""
    def apply(payload: Any) -> Any:
        if not isinstance(payload, dict) or not isinstance(payload.get("recipients"), list):
            return payload
        recipients = []
        for recipient in payload["recipients"]:
            if isinstance(recipient, dict):
                recipient = dict(recipient)
                for key in ("before_spec", "after_spec"):
                    if key in recipient:
                        recipient[key] = convert(recipient[key])
            recipients.append(recipient)
        return {**payload, "recipients": recipients}
    return apply


def _rewrite(conn, table: str, converters: dict[str, Callable[[Any], Any]]) -> int:
    """Apply each column's converter to every row; write only changed rows."""
    columns = list(converters)
    changed = 0
    rows = conn.execute(f"SELECT rowid, {', '.join(columns)} FROM {table}").fetchall()
    for row in rows:
        rowid, texts = row[0], row[1:]
        updates = {}
        for column, text in zip(columns, texts):
            value = _parse(text)
            if value is None:
                continue
            new = converters[column](value)
            if new != value:
                updates[column] = _dump(new)
        if updates:
            assignments = ", ".join(f"{column}=?" for column in updates)
            conn.execute(f"UPDATE {table} SET {assignments} WHERE rowid=?", (*updates.values(), rowid))
            changed += 1
    return changed


def _campaigns(conn) -> int:
    """Convert each policy. When the ``strict_mode`` column is first added, each
    policy's old Strict Mode is copied into it; from then on the column is the
    only truth and a leftover ruleset key is just dropped."""
    adding_column = "strict_mode" not in _columns(conn, "campaigns")
    if adding_column:
        conn.execute(_STRICT_COLUMN)
    changed = 0
    for rowid, text, strict in conn.execute(
            "SELECT rowid, ruleset, strict_mode FROM campaigns").fetchall():
        rules = _parse(text)
        if not isinstance(rules, dict):
            continue
        new_strict = strict
        if adding_column and "strict_mode" in rules:
            new_strict = 1 if rules["strict_mode"] else 0
        new_rules = upgrade_ruleset_dict(rules)
        if new_rules != rules or new_strict != strict:
            conn.execute("UPDATE campaigns SET ruleset=?, strict_mode=? WHERE rowid=?",
                         (_dump(new_rules), new_strict, rowid))
            changed += 1
    return changed


def _policy_bases(conn) -> dict[str, dict]:
    """Each (already converted) campaign policy as a full RuleSet dump."""
    from aose.models import RuleSet
    from aose.models.omit import full_dump
    bases = {}
    for campaign_id, text in conn.execute("SELECT id, ruleset FROM campaigns").fetchall():
        try:
            bases[campaign_id] = full_dump(RuleSet.model_validate_json(text), mode="json")
        except ValueError:
            continue
    return bases


def _assignments(conn) -> int:
    bases = _policy_bases(conn) if "campaigns" in _tables(conn) else {}
    changed = 0
    for rowid, campaign_id, text in conn.execute(
            "SELECT rowid, campaign_id, rules_overrides FROM assignments").fetchall():
        overrides = _parse(text)
        if not isinstance(overrides, dict):
            continue
        new = upgrade_ruleset_dict(overrides)
        if new == overrides:
            continue
        base = bases.get(campaign_id)
        if base is not None:
            new = {key: value for key, value in new.items() if base.get(key, _MISSING) != value}
        # Same serialisation as CampaignService.update_rules.
        conn.execute("UPDATE assignments SET rules_overrides=? WHERE rowid=?",
                     (json.dumps(new, sort_keys=True), rowid))
        changed += 1
    return changed


def _write_json(path: Path, value: Any) -> None:
    """Replace ``path`` atomically, in the indented form ``save_draft`` writes."""
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=path.stem + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def _drafts(users_root: Path | None) -> int:
    if users_root is None or not users_root.is_dir():
        return 0
    changed = 0
    for path in sorted(users_root.glob("*/drafts/*.json")):
        try:
            draft = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("Skipping unreadable draft %s", path)
            continue
        if not isinstance(draft, dict):
            continue
        # A draft is spec-shaped: its ruleset is converted and race_method is
        # backfilled from the old bool, exactly as for a character.
        new = upgrade_spec_dict(draft)
        if new != draft:
            # Runs inside the DB-init transaction: one unwritable draft must not
            # stop startup. It stays in the old shape (read-time upgrade still
            # converts it) and the next start tries again.
            try:
                _write_json(path, new)
            except OSError:
                log.warning("Could not rewrite draft %s", path, exc_info=True)
                continue
            changed += 1
    return changed


def migrate_stored_shapes(conn, state_root: Path | None, *, users_root: Path | None = None) -> int:
    """Rewrite every stored pre-2026 shape; return the rows + files changed.

    Runs inside the caller's transaction (``Database.__init__``). Tables that
    do not exist yet are skipped: they will be created in the current shape.
    Drafts are read from ``users_root`` (default ``state_root / "users"``);
    with neither given, only the database is migrated.
    """
    tables = _tables(conn)
    changed = 0
    if "characters" in tables:
        changed += _rewrite(conn, "characters", {"spec": _spec})
    if "campaigns" in tables:
        changed += _campaigns(conn)
    if "assignments" in tables:
        changed += _assignments(conn)
    if "operation_recipients" in tables:
        changed += _rewrite(conn, "operation_recipients", {"before_spec": _spec, "after_spec": _spec})
    if "operations" in tables:
        changed += _rewrite(conn, "operations", {"payload": _recipient_specs(_spec)})
    if "award_previews" in tables:
        changed += _rewrite(conn, "award_previews", {"payload": _recipient_specs(_canonical_spec)})
    if users_root is None and state_root is not None:
        users_root = Path(state_root) / "users"
    changed += _drafts(users_root)
    if changed:
        log.info("Upgraded %d stored rows and drafts to the 2026 shape", changed)
    return changed
