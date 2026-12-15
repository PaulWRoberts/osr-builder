"""A campaign's content footprint, for the public view.

A user with the public tier sees a campaign only if nothing in it is beyond
their view: its game, the referee's rules and every character's rule
overrides, every assigned character, and every stored campaign row (party
stash, retainers for hire, award previews, operations and their receipts,
treasure). Otherwise the campaign is refused whole, like a character
(aose/data/games.py ``view_lacks``), on every read and write.
"""
from __future__ import annotations

import json

from aose.data.games import Games, _strings, _without_rules, rules_beyond_view, view_lacks
from aose.models.character import CharacterSpec
from aose.models.ruleset import RuleSet

# Columns holding a RuleSet: compared through the pins, not scanned.
_RULE_COLUMNS = {("campaigns", "ruleset"), ("assignments", "rules_overrides")}


def _tables_with_campaign_id(conn) -> list[tuple[str, list[str]]]:
    tables = []
    for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
        columns = [row[1] for row in conn.execute(f'PRAGMA table_info("{name}")')]
        if name == "campaigns":
            tables.append((name, columns))
        elif "campaign_id" in columns:
            tables.append((name, columns))
    return tables


def _cell_strings(value):
    if not isinstance(value, str):
        return
    try:
        parsed = json.loads(value)
    except ValueError:
        yield value
        return
    yield from _strings(_without_rules(parsed))


def _rules_lack(ruleset_json: str, overrides: list[str], view: Games, game: str) -> bool:
    try:
        base = json.loads(ruleset_json or "{}")
    except ValueError:
        return True
    full_data, view_data = view.full.get(game), view.get(game)
    for override in [None, *overrides]:
        values = dict(base)
        if override:
            values.update(json.loads(override))
        values["game"] = game
        if rules_beyond_view(RuleSet.model_validate(values), view_data, full_data):
            return True
    return False


def campaign_lacks(conn, campaign_id: str, view: Games) -> bool:
    """Whether the public view ``view`` lacks anything campaign ``campaign_id``
    holds. ``False`` for a full registry or an unknown campaign."""
    if view.full is None:
        return False
    row = conn.execute("SELECT game, ruleset FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
    if row is None:
        return False
    game = row["game"]
    removed = view.removed.get(game)
    if removed is None or not view.is_loaded(game):
        return True
    overrides = [r[0] for r in conn.execute(
        "SELECT rules_overrides FROM assignments WHERE campaign_id = ?", (campaign_id,))]
    if _rules_lack(row["ruleset"], overrides, view, game):
        return True
    for (spec_json,) in conn.execute("""SELECT c.spec FROM characters c
            JOIN assignments a ON a.character_id = c.id WHERE a.campaign_id = ?""", (campaign_id,)):
        if view_lacks(CharacterSpec.model_validate_json(spec_json), view):
            return True
    for table, columns in _tables_with_campaign_id(conn):
        key = "id" if table == "campaigns" else "campaign_id"
        scanned = [c for c in columns if (table, c) not in _RULE_COLUMNS]
        quoted = ", ".join(f'"{c}"' for c in scanned)
        for cells in conn.execute(f'SELECT {quoted} FROM "{table}" WHERE "{key}" = ?',
                                  (campaign_id,)):
            for cell in cells:
                if not removed.isdisjoint(_cell_strings(cell)):
                    return True
    has_recipients = conn.execute("""SELECT 1 FROM sqlite_master
        WHERE type = 'table' AND name = 'operation_recipients'""").fetchone()
    if has_recipients:
        for cells in conn.execute("""SELECT r.name, r.before_spec, r.after_spec, r.details
                FROM operation_recipients r JOIN operations o ON o.id = r.operation_id
                WHERE o.campaign_id = ?""", (campaign_id,)):
            for cell in cells:
                if not removed.isdisjoint(_cell_strings(cell)):
                    return True
    return False
