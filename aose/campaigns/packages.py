"""Referee treasure packages: named, reusable lots (XP, coins, acquisition lines).

A package stores the same ``AcquisitionLine`` dumps an award stores in its
grants.  Lines are validated on save; on read they are re-checked against the
campaign's current content rules and marked ``unavailable`` (never rewritten).
"""
from __future__ import annotations

import json
import time
import uuid

from pydantic import ValidationError

from aose.campaigns.awards import MAX_GRANTS, _integer, _json, _text
from aose.campaigns.repository import ensure_schema, read_snapshot
from aose.campaigns.service import CampaignError, require_active, require_campaign
from aose.engine import acquire
from aose.engine.currency import DENOMINATIONS
from aose.models import RuleSet
from aose.models.acquisition import AcquisitionLine

NAME_MAX = 120
NOTE_MAX = 2000


def validate_package_fields(name, note, xp, coins, lines, data, canonical_rules):
    """Normalize and check the editable fields; raise 400 ``CampaignError``."""
    name = _text(name, "Name", NAME_MAX, True)
    note = _text(note, "Note", NOTE_MAX)
    xp = _integer(xp, "Base XP")
    if not isinstance(coins, dict) or any(d not in {c.id for c in data.game.currency} for d in coins):
        raise CampaignError(400, "Choose valid coin denominations.")
    coins = {d: _integer(n, d.upper()) for d, n in coins.items()}
    if not isinstance(lines, list):
        raise CampaignError(400, "Items must be a list.")
    if len(lines) > MAX_GRANTS:
        raise CampaignError(400, f"Choose at most {MAX_GRANTS} items per package.")
    try:
        lines = json.loads(_json(lines))
    except (TypeError, ValueError):
        raise CampaignError(400, "Items must contain valid JSON values.") from None
    context = acquire.award_context(canonical_rules, data)
    clean = []
    for number, raw in enumerate(lines, 1):
        if not isinstance(raw, dict):
            raise CampaignError(400, f"Item {number}: must be an object.")
        try:
            line = AcquisitionLine.model_validate(raw)
        except ValidationError as error:
            first = error.errors()[0]
            where = ".".join(str(p) for p in first["loc"])
            raise CampaignError(400, f"Item {number}: {where + ' ' if where else ''}{first['msg']}.") from None
        try:
            acquire.validate(line, data, context, "add")
        except acquire.AcquisitionError as error:
            raise CampaignError(400, f"Item {number}: {error}") from error
        clean.append(line.model_dump(mode="json", exclude_defaults=True))
    return {"name": name, "note": note, "xp": xp, "coins": coins, "lines": clean}


def _keep(keep):
    if type(keep) is not bool:
        raise CampaignError(400, "Keep must be true or false.")
    return keep


def _line_key(line: dict) -> str:
    """What a line *is*, ignoring how many and whether it is identified."""
    dump = AcquisitionLine.model_validate(line).model_dump(mode="json", exclude_defaults=True)
    for key in ("count", "identified", "appearance"):
        dump.pop(key, None)
    return json.dumps(dump, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def package_leftovers(package: dict, allocations: list[dict], stash: dict | None) -> dict:
    """What of ``package`` an award does not hand out.

    XP: the package XP minus the base XP allocated to characters (the stash
    takes none).  Coins: per denomination, minus everything allocated to
    characters, their retainers' shares and the stash.  Lines: a multiset difference keyed on the line
    without ``count``/``identified``/``appearance``, consumed in package order.
    Everything floors at zero; empty ``coins``/``lines`` are omitted."""
    lots = [*allocations, *([stash] if stash is not None else [])]
    xp = max(0, package.get("xp", 0) - sum(a.get("xp", 0) for a in allocations))
    coins = {}
    for denom, amount in package.get("coins", {}).items():
        left = amount - sum(lot.get("coins", {}).get(denom, 0) for lot in lots) - sum(
            coins.get(denom, 0) for a in allocations for coins in a.get("retainer_coins", {}).values())
        if left > 0:
            coins[denom] = left
    awarded: dict[str, int] = {}
    for lot in lots:
        for grant in lot.get("grants", []):
            key = _line_key(grant)
            awarded[key] = awarded.get(key, 0) + grant.get("count", 1)
    lines = []
    for raw in package.get("lines", []):
        raw = {k: v for k, v in raw.items() if k != "unavailable"}
        key, count = _line_key(raw), raw.get("count", 1)
        taken = min(awarded.get(key, 0), count)
        awarded[key] = awarded.get(key, 0) - taken
        if count - taken > 0:
            lines.append(AcquisitionLine.model_validate({**raw, "count": count - taken})
                         .model_dump(mode="json", exclude_defaults=True))
    result = {"xp": xp}
    if coins:
        result["coins"] = coins
    if lines:
        result["lines"] = lines
    return result


def insert_package(conn, campaign_id, *, name, note, xp, coins, lines, keep) -> str:
    """Insert a *ready* package from already-clean fields; return its id."""
    now, package_id = int(time.time()), uuid.uuid4().hex
    conn.execute(
        "INSERT INTO treasure_packages(id,campaign_id,name,note,xp,coins,lines,keep,status,"
        "revision,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,'ready',1,?,?)",
        (package_id, campaign_id, name[:NAME_MAX], note, xp, _json(coins), _json(lines),
         1 if keep else 0, now, now))
    return package_id


class PackagesService:
    def __init__(self, database, data):
        self.database = database
        self.data = data
        ensure_schema(database)

    @staticmethod
    def _referee(conn, campaign_id, uid):
        campaign = require_campaign(conn, campaign_id, uid, referee=True)
        require_active(campaign)
        return campaign

    @staticmethod
    def _row(conn, campaign_id, package_id):
        row = conn.execute("SELECT * FROM treasure_packages WHERE id=? AND campaign_id=?",
                           (package_id, campaign_id)).fetchone()
        if row is None:
            raise CampaignError(404, "Treasure package not found.")
        return row

    def _public(self, row, canonical_rules):
        context = acquire.award_context(canonical_rules, self.data)
        lines = []
        for raw in json.loads(row["lines"]):
            line = dict(raw)
            try:
                acquire.validate(AcquisitionLine.model_validate(raw), self.data, context, "add")
            except (acquire.AcquisitionError, ValidationError, ValueError, KeyError, TypeError) as error:
                line["unavailable"] = str(error) or "No longer available."
            lines.append(line)
        return {"id": row["id"], "campaign_id": row["campaign_id"], "name": row["name"],
                "note": row["note"], "xp": row["xp"], "coins": json.loads(row["coins"]),
                "lines": lines, "keep": bool(row["keep"]), "status": row["status"],
                "awarded_operation_id": row["awarded_operation_id"], "revision": row["revision"],
                "created_at": row["created_at"], "updated_at": row["updated_at"]}

    def list(self, campaign_id, uid):
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            rules = RuleSet.model_validate_json(campaign["ruleset"])
            rows = conn.execute(
                "SELECT * FROM treasure_packages WHERE campaign_id=? ORDER BY updated_at DESC,created_at DESC,id",
                (campaign_id,)).fetchall()
            result = {"ready": [], "awarded": []}
            for row in rows:
                result[row["status"]].append(self._public(row, rules))
            return result

    def get(self, campaign_id, uid, package_id):
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            rules = RuleSet.model_validate_json(campaign["ruleset"])
            return self._public(self._row(conn, campaign_id, package_id), rules)

    def create(self, campaign_id, uid, *, name, note="", xp=0, coins=None, lines=None, keep=False):
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            rules = RuleSet.model_validate_json(campaign["ruleset"])
            fields = validate_package_fields(name, note, xp, {} if coins is None else coins,
                                             [] if lines is None else lines, self.data, rules)
            package_id = insert_package(conn, campaign_id, **fields, keep=_keep(keep))
            return self._public(self._row(conn, campaign_id, package_id), rules)

    def update(self, campaign_id, uid, package_id, revision, *, name, note, xp, coins, lines, keep):
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            rules = RuleSet.model_validate_json(campaign["ruleset"])
            row = self._row(conn, campaign_id, package_id)
            if row["revision"] != revision:
                raise CampaignError(409, "This package changed; reload before saving.")
            fields = validate_package_fields(name, note, xp, coins, lines, self.data, rules)
            conn.execute(
                "UPDATE treasure_packages SET name=?,note=?,xp=?,coins=?,lines=?,keep=?,"
                "revision=revision+1,updated_at=? WHERE id=?",
                (fields["name"], fields["note"], fields["xp"], _json(fields["coins"]),
                 _json(fields["lines"]), 1 if _keep(keep) else 0, int(time.time()), package_id))
            return self._public(self._row(conn, campaign_id, package_id), rules)

    def duplicate(self, campaign_id, uid, package_id):
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            rules = RuleSet.model_validate_json(campaign["ruleset"])
            row = self._row(conn, campaign_id, package_id)
            now, new_id = int(time.time()), uuid.uuid4().hex
            conn.execute(
                "INSERT INTO treasure_packages(id,campaign_id,name,note,xp,coins,lines,keep,status,"
                "revision,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,'ready',1,?,?)",
                (new_id, campaign_id, ("Copy of " + row["name"])[:NAME_MAX], row["note"], row["xp"],
                 row["coins"], row["lines"], row["keep"], now, now))
            return self._public(self._row(conn, campaign_id, new_id), rules)

    def delete(self, campaign_id, uid, package_id):
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            self._row(conn, campaign_id, package_id)
            conn.execute("DELETE FROM treasure_packages WHERE id=?", (package_id,))
