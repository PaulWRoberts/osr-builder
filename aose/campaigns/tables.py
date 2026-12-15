"""The referee's rollable tables (hosted campaigns): roll on the books' tables
(``GameData.roll_tables``) and on the referee's own, roll wandering monster
checks and treasure types, and add a rolled monster to an encounter.

A referee's table belongs to one campaign (table ``roll_tables``) and has the
book tables' shape (``aose/models/tables.py``), plus "slim" monsters typed by
name, Hit Dice and hit points. It may link a book table or another of the
campaign's tables (never in a loop). Every roll is kept on ``table_results``
(the last ``RESULTS_MAX`` per campaign), so the page shows it after the
redirect and its monsters can go to an encounter.
"""
from __future__ import annotations

import json
import time
import uuid

from pydantic import ValidationError

from aose.campaigns.awards import _json, _text
from aose.campaigns.repository import ensure_schema, read_snapshot
from aose.campaigns.service import CampaignError, require_active, require_campaign
from aose.engine import dice
from aose.engine import encounters as encounter_rules
from aose.engine import tables as rules
from aose.models.tables import RollTable, coverage_problem

CUSTOM_PREFIX = "c-"
NAME_MAX = 120
TEXT_MAX = 300
NOTE_MAX = 2000
ENTRIES_MAX = 200
TABLES_MAX = 200
RESULTS_MAX = 30
KINDS = ("encounter", "wandering", "treasure", "other")


class TableService:
    def __init__(self, database, data):
        self.database = database
        self.data = data
        ensure_schema(database)

    # ── reading ────────────────────────────────────────────────────────────

    @staticmethod
    def _referee(conn, campaign_id, uid):
        return require_active(require_campaign(conn, campaign_id, uid, referee=True))

    @staticmethod
    def _custom(row) -> RollTable:
        return RollTable(id=row["id"], name=row["name"], kind=row["kind"], die=row["die"],
                         wilderness=bool(row["wilderness"]), note=row["note"], group="",
                         source="", entries=json.loads(row["entries"]))

    def _customs(self, conn, campaign_id) -> dict[str, RollTable]:
        rows = conn.execute("SELECT * FROM roll_tables WHERE campaign_id=? ORDER BY name COLLATE NOCASE",
                            (campaign_id,)).fetchall()
        return {row["id"]: self._custom(row) for row in rows}

    def _lookup(self, customs):
        return lambda table_id: customs.get(table_id) or self.data.roll_tables.get(table_id)

    def _source_name(self, source_id):
        source = self.data.sources.get(source_id)
        return (source.short_name or source.name) if source else ""

    def _summary(self, table: RollTable, custom: bool) -> dict:
        return {"id": table.id, "name": table.name, "kind": table.kind, "group": table.group,
                "die": table.die, "custom": custom, "page": table.page,
                "source_name": "" if custom else self._source_name(table.source),
                "entries": len(table.entries)}

    def _results(self, conn, campaign_id) -> list[dict]:
        rows = conn.execute("SELECT * FROM table_results WHERE campaign_id=? ORDER BY id DESC LIMIT ?",
                            (campaign_id, RESULTS_MAX)).fetchall()
        return [{"id": row["id"], "title": row["title"], "at": row["created_at"],
                 **json.loads(row["result"])} for row in rows]

    def overview(self, campaign_id, uid) -> dict:
        """The tables page: book tables by group, the campaign's own, the
        wandering chances, the treasure letters and the recent results."""
        with read_snapshot(self.database) as conn:
            self._referee(conn, campaign_id, uid)
            customs = self._customs(conn, campaign_id)
            results = self._results(conn, campaign_id)
        groups: dict[str, list] = {}
        for table in self.data.roll_tables.values():
            groups.setdefault(table.group or "Other tables", []).append(self._summary(table, False))
        treasure = self.data.treasure
        return {
            "book": [{"name": name, "tables": tables} for name, tables in groups.items()],
            "custom": [self._summary(t, True) for t in customs.values()],
            "chances": [c.model_dump() for c in self.data.wandering_chances],
            "treasure": ([{"letter": t.letter, "individual": t.individual, "lair": t.lair}
                          for t in treasure.types] if treasure else []),
            "results": results,
        }

    def wandering_tables(self, campaign_id, uid) -> list[dict]:
        """``[{id, name}]`` of the tables to roll on a wandering monster check:
        the books' wandering tables and the campaign's encounter and
        wandering tables."""
        with read_snapshot(self.database) as conn:
            self._referee(conn, campaign_id, uid)
            customs = self._customs(conn, campaign_id)
        return ([{"id": t.id, "name": t.name} for t in customs.values()
                 if t.kind in ("encounter", "wandering")]
                + [{"id": t.id, "name": t.name} for t in self.data.roll_tables.values()
                   if t.kind == "wandering"])

    def get(self, campaign_id, uid, table_id) -> dict:
        with read_snapshot(self.database) as conn:
            self._referee(conn, campaign_id, uid)
            customs = self._customs(conn, campaign_id)
            results = [r for r in self._results(conn, campaign_id) if r.get("table_id") == table_id]
        table = self._lookup(customs)(table_id)
        if table is None:
            raise CampaignError(404, "Table not found.")
        custom = table_id in customs
        names = {t.id: t.name for t in [*customs.values(), *self.data.roll_tables.values()]}
        entries = []
        for entry in table.entries:
            view = entry.model_dump(exclude_none=True)
            if entry.monster:
                block = self.data.bestiary.get(entry.monster)
                view["monster_name"] = block.name if block else entry.monster
                view["number_appearing"] = block.number_appearing if block else ""
            if entry.table:
                view["table_name"] = names.get(entry.table, entry.table)
            entries.append(view)
        return {**self._summary(table, custom), "wilderness": table.wilderness, "note": table.note,
                "entries": entries, "results": results[:10]}

    def linkable(self, campaign_id, uid, exclude=None) -> list[dict]:
        """Tables an entry may link: the campaign's and the books'."""
        with read_snapshot(self.database) as conn:
            self._referee(conn, campaign_id, uid)
            customs = self._customs(conn, campaign_id)
        return ([{"id": t.id, "name": t.name, "custom": True} for t in customs.values() if t.id != exclude]
                + [{"id": t.id, "name": t.name, "custom": False} for t in self.data.roll_tables.values()])

    # ── editing ────────────────────────────────────────────────────────────

    def _validated(self, raw, table_id, customs, ascending=False) -> RollTable:
        """A posted table (``{name, kind, die, wilderness, note, entries}``),
        checked: entries cover the die once, monsters and links exist, and no
        link leads back to this table."""
        if not isinstance(raw, dict):
            raise CampaignError(400, "The table is not in the right shape.")
        name = _text(raw.get("name", ""), "Table name", NAME_MAX, True)
        kind = raw.get("kind") or "encounter"
        if kind not in KINDS:
            raise CampaignError(400, "Choose what kind of table it is.")
        entries = raw.get("entries") or []
        if not isinstance(entries, list) or len(entries) > ENTRIES_MAX:
            raise CampaignError(400, f"A table holds at most {ENTRIES_MAX} entries.")
        for e in entries:
            if not isinstance(e, dict):
                raise CampaignError(400, "An entry is not in the right shape.")
            _text(e.get("text", ""), "An entry's text", TEXT_MAX, True)
        try:
            table = RollTable(id=table_id, name=name, kind=kind, die=str(raw.get("die") or "1d6"),
                              wilderness=bool(raw.get("wilderness")),
                              note=_text(raw.get("note", "") or "", "Note", NOTE_MAX),
                              source="", entries=entries)
        except (ValidationError, ValueError) as error:
            raise CampaignError(400, f"The table can't be saved: {_first_error(error)}") from None
        problem = coverage_problem(table.die, table.entries)
        if problem:
            raise CampaignError(400, f"The rolls don't fit the die ({table.die}): {problem}.")
        for entry in table.entries:
            where = f"Roll {entry.roll}"
            if entry.monster and entry.monster not in self.data.bestiary:
                raise CampaignError(400, f"{where}: that monster is not in the catalogue.")
            if entry.slim:
                _text(entry.slim.name, f"{where}: monster name", NAME_MAX, True)
                try:
                    encounter_rules.parse_rating(entry.slim.hd)
                except encounter_rules.EncounterError as error:
                    raise CampaignError(400, f"{where}: {error}") from None
                if entry.slim.hp is not None and not 1 <= entry.slim.hp <= 100_000:
                    raise CampaignError(400, f"{where}: hit points must be 1 or more.")
                low, high = (-1, 39) if ascending else (-20, 20)
                if entry.slim.ac is not None and not low <= entry.slim.ac <= high:
                    raise CampaignError(400, f"{where}: AC must be from {low} to {high}.")
                if entry.slim.morale is not None and not 2 <= entry.slim.morale <= 12:
                    raise CampaignError(400, f"{where}: morale must be from 2 to 12.")
            if entry.count:
                try:
                    encounter_rules.check_amount(entry.count)
                except encounter_rules.EncounterError as error:
                    raise CampaignError(400, f"{where}: {error}") from None
            if entry.table:
                if entry.table not in customs and entry.table not in self.data.roll_tables:
                    raise CampaignError(400, f"{where}: the linked table is gone.")
                if not 1 <= entry.rolls <= 20:
                    raise CampaignError(400, f"{where}: roll the linked table 1 to 20 times.")
        trial = {**customs, table_id: table}
        if _loops(table_id, trial):
            raise CampaignError(400, "Those links would loop back to this table.")
        return table

    def create(self, campaign_id, uid, raw) -> str:
        table_id = CUSTOM_PREFIX + uuid.uuid4().hex[:12]
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            customs = self._customs(conn, campaign_id)
            if len(customs) >= TABLES_MAX:
                raise CampaignError(400, f"A campaign holds at most {TABLES_MAX} tables.")
            table = self._validated(raw, table_id, customs, _ascending(campaign))
            now = int(time.time())
            conn.execute(
                "INSERT INTO roll_tables(id, campaign_id, name, kind, die, wilderness, note, entries,"
                " created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (table_id, campaign_id, table.name, table.kind, table.die, int(table.wilderness),
                 table.note, self._entries_json(table), now, now))
        return table_id

    @staticmethod
    def _entries_json(table):
        return _json([e.model_dump(exclude_none=True, exclude_defaults=True) | {"roll": e.roll, "text": e.text}
                      for e in table.entries])

    def update(self, campaign_id, uid, table_id, raw):
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            customs = self._customs(conn, campaign_id)
            if table_id not in customs:
                raise CampaignError(404, "Table not found.")
            table = self._validated(raw, table_id, customs, _ascending(campaign))
            conn.execute(
                "UPDATE roll_tables SET name=?, kind=?, die=?, wilderness=?, note=?, entries=?,"
                " revision=revision+1, updated_at=? WHERE id=? AND campaign_id=?",
                (table.name, table.kind, table.die, int(table.wilderness), table.note,
                 self._entries_json(table), int(time.time()), table_id, campaign_id))

    def delete(self, campaign_id, uid, table_id):
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            customs = self._customs(conn, campaign_id)
            users = [t.name for t in customs.values() if t.id != table_id
                     and any(e.table == table_id for e in t.entries)]
            if users:
                raise CampaignError(409, f"{users[0]} rolls on this table; unlink it first.")
            conn.execute("DELETE FROM roll_tables WHERE id=? AND campaign_id=?", (table_id, campaign_id))

    # ── rolling ────────────────────────────────────────────────────────────

    def _keep(self, conn, campaign_id, title, result) -> int:
        cursor = conn.execute(
            "INSERT INTO table_results(campaign_id, title, result, created_at) VALUES(?,?,?,?)",
            (campaign_id, title, _json(result), int(time.time())))
        conn.execute(
            "DELETE FROM table_results WHERE campaign_id=? AND id NOT IN "
            "(SELECT id FROM table_results WHERE campaign_id=? ORDER BY id DESC LIMIT ?)",
            (campaign_id, campaign_id, RESULTS_MAX))
        return cursor.lastrowid

    def roll(self, campaign_id, uid, table_id) -> int:
        """Roll on a table; returns the kept result's id."""
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            customs = self._customs(conn, campaign_id)
            lookup = self._lookup(customs)
            table = lookup(table_id)
            if table is None:
                raise CampaignError(404, "Table not found.")
            try:
                result = rules.roll_table(table, lookup, self.data)
            except rules.TableError as error:
                raise CampaignError(400, str(error)) from None
            lines = rules.flatten(result)
            dice.notice(f"{table.name}: " + "; ".join(lines))
            return self._keep(conn, campaign_id, table.name,
                              {"kind": "table", "table_id": table.id, "lines": lines,
                               "monsters": _monsters(result), "roll": result})

    def check(self, campaign_id, uid, *, chance, sides=6, table_id="") -> int:
        """A wandering monster check; on an encounter, roll ``table_id`` too."""
        chance, sides = _whole(chance, "Chance", 0, 100), _whole(sides or 6, "Die", 2, 100)
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            customs = self._customs(conn, campaign_id)
            lookup = self._lookup(customs)
            table = lookup(table_id) if table_id else None
            if table_id and table is None:
                raise CampaignError(404, "Table not found.")
            try:
                checked = rules.wandering_check(chance, sides)
                rolled = (rules.roll_table(table, lookup, self.data)
                          if checked["encounter"] and table else None)
            except rules.TableError as error:
                raise CampaignError(400, str(error)) from None
            head = (f"Wandering check ({chance}-in-{sides}): rolled {checked['total']}, "
                    + ("encounter!" if checked["encounter"] else "no encounter"))
            lines = [head] + (rules.flatten(rolled) if rolled else [])
            dice.notice("; ".join(lines))
            return self._keep(conn, campaign_id, "Wandering monster check",
                              {"kind": "check", "table_id": table.id if rolled else None,
                               "encounter": checked["encounter"], "lines": lines,
                               "monsters": _monsters(rolled) if rolled else [], "roll": rolled})

    def treasure(self, campaign_id, uid, *, letter, individuals=1) -> int:
        if self.data.treasure is None:
            raise CampaignError(400, "This game has no treasure types.")
        individuals = _whole(individuals or 1, "Individuals", 1, 1000)
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            lookup = self._lookup(self._customs(conn, campaign_id))
            try:
                result = rules.roll_treasure(self.data.treasure, str(letter), lookup, self.data,
                                             individuals=individuals)
            except rules.TableError as error:
                raise CampaignError(400, str(error)) from None
            title = f"Treasure type {result['letter']}" + (
                f" × {individuals}" if result["individuals"] > 1 else "")
            dice.notice(f"{title}: " + "; ".join(result["lines"]) + f" (≈{result['gp_value']:,} gp)")
            return self._keep(conn, campaign_id, title,
                              {"kind": "treasure", "lines": result["lines"],
                               "gp_value": result["gp_value"], "monsters": [], "roll": result})

    def clear_results(self, campaign_id, uid):
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            conn.execute("DELETE FROM table_results WHERE campaign_id=?", (campaign_id,))

    def to_encounter(self, campaign_id, uid, result_id, index, *, encounter_id="", hp_mode="roll"):
        """Add the ``index``-th monster of a kept result to an encounter (a new
        one named after the result when ``encounter_id`` is empty). Returns the
        encounter id."""
        from aose.campaigns.encounters import MAX_ADD, EncounterService
        with read_snapshot(self.database) as conn:
            self._referee(conn, campaign_id, uid)
            row = conn.execute("SELECT * FROM table_results WHERE id=? AND campaign_id=?",
                               (_whole(result_id, "Result", 0, 2**62), campaign_id)).fetchone()
        if row is None:
            raise CampaignError(404, "That result has gone; roll again.")
        monsters = json.loads(row["result"]).get("monsters") or []
        index = _whole(index, "Monster", 0, max(0, len(monsters) - 1))
        if not monsters:
            raise CampaignError(400, "That result has no monster to add.")
        monster = monsters[index]
        count = max(1, monster.get("count") or 1)
        if count > MAX_ADD:
            dice.notice(f"Added {MAX_ADD} of the {count} rolled; add the rest again.")
            count = MAX_ADD
        raw = {"count": count, "hp_mode": hp_mode}
        if monster.get("monster_id"):
            raw["monster_id"] = monster["monster_id"]
            if monster.get("variant") is not None:
                raw["variant"] = monster["variant"]
        else:
            raw.update(name=monster["name"], hd=monster.get("hd") or "1")
            for key in ("ac", "morale"):
                if monster.get(key) is not None:
                    raw[key] = monster[key]
            if monster.get("hp"):
                raw.update(hp_mode="fixed", hp=monster["hp"])
        service = EncounterService(self.database, self.data)
        created = not encounter_id
        if created:
            encounter_id = service.create(campaign_id, uid, name=f"{monster['name']} ({row['title']})"[:120])
        try:
            service.add(campaign_id, uid, encounter_id, raw)
        except CampaignError:
            if created:   # leave no empty encounter behind
                service.delete(campaign_id, uid, encounter_id)
            raise
        return encounter_id


def _ascending(campaign) -> bool:
    from aose.campaigns.encounters import EncounterService
    return EncounterService._ascending(campaign)


def _monsters(result: dict | None) -> list[dict]:
    """Every monster a result (and the rolls it led to) turned up."""
    if not result:
        return []
    found = [{**result["monster"], "count": result.get("count") or 1}] if result.get("monster") else []
    for sub in result.get("then", []):
        found += _monsters(sub)
    return found


def _loops(start: str, tables: dict[str, RollTable]) -> bool:
    """Does following links from ``start`` (custom tables only; book tables
    never link back) reach ``start`` again?"""
    seen: set[str] = set()
    stack = [start]
    while stack:
        current = tables.get(stack.pop())
        if current is None:
            continue
        for entry in current.entries:
            if entry.table == start:
                return True
            if entry.table and entry.table not in seen:
                seen.add(entry.table)
                stack.append(entry.table)
    return False


def _first_error(error) -> str:
    if isinstance(error, ValidationError):
        first = error.errors()[0]
        where = ".".join(str(p) for p in first.get("loc", ()))
        return f"{where}: {first.get('msg', '')}".strip(": ")
    return str(error)


def _whole(value, label, minimum, maximum):
    text = str(value if value is not None else "").strip()
    try:
        number = int(text)
    except ValueError:
        raise CampaignError(400, f"{label} must be a whole number.") from None
    if not minimum <= number <= maximum:
        raise CampaignError(400, f"{label} must be from {minimum} to {maximum}.")
    return number
