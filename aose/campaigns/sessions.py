"""The referee's play sessions and adventures (spec 2026-12-14-session-xp-flow).

An **adventure** runs from leaving safety to coming back: one Back in town
award (``XpService.town_preview``) closes it, and reversing that award reopens
it. At most one adventure is open at a time. A **play session** is one evening
at the table inside an adventure; its label ("Session N") is the award session
label, so the one-level-per-session cap (PB p91) keys on a real session. Its
``attendance`` says who came: ``present``, ``pc_along`` (the player is away but
the character goes along) or ``away``, keyed like the XP roster (``a:<aid>``,
``r:<aid>:<retainer id>``).

Every haul (treasure recorded, monster XP held, an award's found treasure)
made while a session is open joins its adventure (``treasure_hauls.adventure_id``),
and the adventure's **timeline** shows each character's part in each haul:
``in``, ``back`` (held back for that fight), ``died`` (died in it) or ``-``.

**End fight** prices an encounter's beaten monsters (``EncounterService.xp_prefill``,
read only) and, by the campaign's ``monster_xp_timing``, records a pending
monster haul or makes an immediate award preview; the encounter becomes
``ended``. Reopening deletes a still-pending haul. Referee only throughout;
nothing here reaches a player's payload (pending XP would leak unidentified
magic item values and gem appraisals).
"""
from __future__ import annotations

import json
import time
import uuid

from aose.campaigns.awards import _json, _text
from aose.campaigns.repository import ensure_schema, read_snapshot
from aose.campaigns.service import CampaignError, require_active, require_campaign

ATTENDANCE = ("present", "pc_along", "away")
CELL_STATES = ("in", "back", "died", "-")
OUTCOMES = ("defeated", "partial", "none")
ENCOUNTER_STATUSES = ("planned", "running", "ended")
NAME_MAX = 120
RECENT_ADVENTURES = 8


def encounter_status(row) -> str:
    """An encounter's status: an older row (or one whose combat started
    before the status was kept) reads as running once a round has begun."""
    keys = row.keys()
    status = row["status"] if "status" in keys else "planned"
    if status == "planned" and "combat" in keys:
        combat = json.loads(row["combat"] or "{}") or {}
        if (combat.get("round") or 0) > 0:
            return "running"
    return status if status in ENCOUNTER_STATUSES else "planned"


def mark_running(conn, campaign_id, encounter_id) -> None:
    """Starting combat: a planned encounter becomes running (call it in the
    caller's unit of work). An ended one stays ended."""
    conn.execute("UPDATE encounters SET status='running' WHERE id=? AND campaign_id=? "
                 "AND status='planned'", (encounter_id, campaign_id))


def claim_encounter(conn, campaign_id, encounter_id, status=409):
    """The encounter whose monsters' XP is about to be held or awarded: it
    must belong to the campaign, not have ended, and have no monster haul
    already (so one fight's XP is never counted twice). Returns its row."""
    row = conn.execute("SELECT * FROM encounters WHERE id=? AND campaign_id=?",
                       (encounter_id, campaign_id)).fetchone()
    if row is None:
        raise CampaignError(404 if status != 409 else 409, "Encounter not found.")
    if encounter_status(row) == "ended":
        raise CampaignError(409, "This fight has already ended; reopen it to change its XP.")
    if conn.execute("SELECT 1 FROM treasure_hauls WHERE campaign_id=? AND encounter_id=?",
                    (campaign_id, encounter_id)).fetchone():
        raise CampaignError(409, "This fight's monster XP is already recorded.")
    return row


def set_ended(conn, campaign_id, encounter_id, record):
    """End the fight with its outcome. The status is not a tracker edit: the
    revision stays, so an open encounter form doesn't go stale."""
    conn.execute("UPDATE encounters SET status='ended',outcome=?,updated_at=? WHERE id=? AND campaign_id=?",
                 (_json(record), int(time.time()), encounter_id, campaign_id))


RECENT_LABEL_SECONDS = 12 * 60 * 60


def recent_award_label(conn, campaign_id) -> str:
    """The session label of the referee's latest award, if made in the last
    twelve hours (the Monster XP page's default when no session is open): the
    one-level-per-session cap counts awards under the same label."""
    row = conn.execute("SELECT session_label,created_at FROM operations WHERE campaign_id=? "
                       "AND kind='award' AND session_label!='' ORDER BY created_at DESC,rowid DESC LIMIT 1",
                       (campaign_id,)).fetchone()
    return row["session_label"] if row and row["created_at"] >= time.time() - RECENT_LABEL_SECONDS else ""


def open_session(conn, campaign_id):
    return conn.execute("SELECT * FROM play_sessions WHERE campaign_id=? AND status='open' "
                        "ORDER BY number DESC LIMIT 1", (campaign_id,)).fetchone()


def open_adventure(conn, campaign_id):
    return conn.execute("SELECT * FROM adventures WHERE campaign_id=? AND status='open' "
                        "ORDER BY created_at DESC LIMIT 1", (campaign_id,)).fetchone()


def current_adventure(conn, campaign_id):
    """The open session's adventure, else the open adventure, else None."""
    session = open_session(conn, campaign_id)
    if session is not None and session["adventure_id"]:
        row = conn.execute("SELECT * FROM adventures WHERE id=?", (session["adventure_id"],)).fetchone()
        if row is not None:
            return row
    return open_adventure(conn, campaign_id)


def _session_view(row) -> dict | None:
    if row is None:
        return None
    return {"id": row["id"], "number": row["number"], "label": row["label"], "status": row["status"],
            "adventure_id": row["adventure_id"], "attendance": json.loads(row["attendance"]),
            "revision": row["revision"], "started_at": row["started_at"], "ended_at": row["ended_at"]}


def _adventure_view(conn, row) -> dict | None:
    if row is None:
        return None
    sessions = [r["label"] for r in conn.execute(
        "SELECT label FROM play_sessions WHERE adventure_id=? ORDER BY number", (row["id"],))]
    return {"id": row["id"], "name": row["name"], "status": row["status"],
            "closed_operation_id": row["closed_operation_id"], "sessions": sessions,
            "revision": row["revision"], "created_at": row["created_at"], "updated_at": row["updated_at"]}


def _haul_kind(entries) -> str:
    return "monsters" if any(e.get("kind") == "monsters" for e in entries) else "treasure"


def cell_state(key, participants, marks) -> str:
    mark = marks.get(key)
    if mark == "died":
        return "died"
    if mark == "back":
        return "back"
    return "in" if key in participants else "-"


def _nest(people: list[dict], extra) -> list[dict]:
    """Characters with their retainers nested (``retainers``); ``extra(person)``
    adds each row's own fields."""
    rows, by_aid = [], {}
    for person in people:
        row = {k: person[k] for k in ("key", "name", "kind", "alive", "death_state", "earns_xp")
               if k in person}
        row.update(player=person.get("player"), **extra(person))
        if person.get("no_xp"):
            row["no_xp"] = person["no_xp"]
        if person["kind"] == "character":
            row["retainers"] = []
            by_aid[person["assignment_id"]] = row
            rows.append(row)
        elif person["assignment_id"] in by_aid:
            by_aid[person["assignment_id"]]["retainers"].append(row)
    return rows


class SessionService:
    def __init__(self, database, data):
        self.database = database
        self.data = data
        ensure_schema(database)

    @staticmethod
    def _referee(conn, campaign_id, uid):
        return require_active(require_campaign(conn, campaign_id, uid, referee=True))

    def _xp(self):
        from aose.campaigns.treasure_xp import XpService
        return XpService(self.database, self.data)

    def _roster(self, conn, campaign_id):
        from aose.campaigns.treasure_xp import roster
        return roster(conn, campaign_id, self.data)

    @staticmethod
    def _session_row(conn, campaign_id, session_id):
        row = conn.execute("SELECT * FROM play_sessions WHERE id=? AND campaign_id=?",
                           (session_id, campaign_id)).fetchone()
        if row is None:
            raise CampaignError(404, "Session not found.")
        return row

    # ── sessions ───────────────────────────────────────────────────────────

    def default_attendance(self, conn, campaign_id) -> dict:
        """Every PC and its XP-earning retainers, present."""
        return {p["key"]: "present" for p in self._roster(conn, campaign_id)
                if p["kind"] == "character" or p["earns_xp"]}

    def start(self, campaign_id, uid, *, adventure="continue", name=""):
        """Start a session: in the open adventure (``continue``) or a new one
        (``new``, named ``name``; any open adventure is closed unpaid)."""
        if adventure not in ("continue", "new"):
            raise CampaignError(400, "Choose to continue the adventure or start a new one.")
        name = _text(name, "Adventure name", NAME_MAX)
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            if open_session(conn, campaign_id) is not None:
                raise CampaignError(409, "A session is already running; end it first.")
            now = int(time.time())
            current = open_adventure(conn, campaign_id)
            if adventure == "new" or current is None:
                if current is not None:
                    conn.execute("UPDATE adventures SET status='closed',revision=revision+1,updated_at=? "
                                 "WHERE id=?", (now, current["id"]))
                count = conn.execute("SELECT COUNT(*) AS n FROM adventures WHERE campaign_id=?",
                                     (campaign_id,)).fetchone()["n"]
                adventure_id = uuid.uuid4().hex
                conn.execute("INSERT INTO adventures(id,campaign_id,name,status,revision,created_at,updated_at) "
                             "VALUES (?,?,?,'open',1,?,?)",
                             (adventure_id, campaign_id, name or f"Adventure {count + 1}", now, now))
            else:
                adventure_id = current["id"]
            number = (conn.execute("SELECT MAX(number) AS n FROM play_sessions WHERE campaign_id=?",
                                   (campaign_id,)).fetchone()["n"] or 0) + 1
            session_id = uuid.uuid4().hex
            conn.execute("INSERT INTO play_sessions(id,campaign_id,adventure_id,number,label,status,attendance,"
                         "revision,started_at) VALUES (?,?,?,?,?,'open',?,1,?)",
                         (session_id, campaign_id, adventure_id, number, f"Session {number}",
                          _json(self.default_attendance(conn, campaign_id)), now))
            return _session_view(self._session_row(conn, campaign_id, session_id))

    def set_attendance(self, campaign_id, uid, session_id, attendance: dict):
        """Set who came (``{key: present|pc_along|away}``); keys not given keep
        their state."""
        if not isinstance(attendance, dict):
            raise CampaignError(400, "Choose who came to the session.")
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._session_row(conn, campaign_id, session_id)
            if row["status"] != "open":
                raise CampaignError(409, "This session has ended.")
            people = {p["key"] for p in self._roster(conn, campaign_id)}
            current = json.loads(row["attendance"])
            for key, state in attendance.items():
                if key not in people:
                    raise CampaignError(409, "A character has left the campaign; reload the page.")
                if state not in ATTENDANCE:
                    raise CampaignError(400, "Attendance is present, PC along or away.")
                current[key] = state
            conn.execute("UPDATE play_sessions SET attendance=?,revision=revision+1 WHERE id=?",
                         (_json(current), session_id))
            return _session_view(self._session_row(conn, campaign_id, session_id))

    def end(self, campaign_id, uid, session_id):
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._session_row(conn, campaign_id, session_id)
            if row["status"] != "open":
                raise CampaignError(409, "This session has already ended.")
            conn.execute("UPDATE play_sessions SET status='ended',ended_at=?,revision=revision+1 WHERE id=?",
                         (int(time.time()), session_id))
            return _session_view(self._session_row(conn, campaign_id, session_id))

    def current(self, conn, campaign_id) -> dict:
        """The open session and the current adventure (each None if none)."""
        return {"session": _session_view(open_session(conn, campaign_id)),
                "adventure": _adventure_view(conn, current_adventure(conn, campaign_id))}

    def summary(self, campaign_id, uid) -> dict:
        """The referee's roster banner: the open session (or None) and the
        pending XP not yet home."""
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            current = self.current(conn, campaign_id)
            session = current["session"]
            return {"open_session": (None if session is None else {
                        "id": session["id"], "label": session["label"],
                        "adventure": ({"id": current["adventure"]["id"], "name": current["adventure"]["name"]}
                                      if current["adventure"] else None)}),
                    "pending_xp": self.pending_tally(conn, campaign)["total"]}

    # ── pending XP, timeline ───────────────────────────────────────────────

    def pending_tally(self, conn, campaign) -> dict:
        """Monster XP + treasure XP of every pending haul of the campaign."""
        from aose.campaigns.treasure_xp import haul_xp
        magic_on = bool(campaign["magic_item_xp"])
        tally = {"monster_xp": 0, "treasure_xp": 0, "magic_xp": 0, "total": 0, "hauls": 0}
        for row in conn.execute("SELECT entries FROM treasure_hauls WHERE campaign_id=? AND status='pending'",
                                (campaign["id"],)):
            priced = haul_xp(json.loads(row["entries"]), magic_on)
            for key in ("monster_xp", "treasure_xp", "magic_xp", "total"):
                tally[key] += priced[key]
            tally["hauls"] += 1
        return tally

    def timeline(self, conn, campaign, adventure_id, people=None) -> dict | None:
        """Rows = characters (retainers nested), columns = the adventure's
        hauls in order, each cell ``in``|``back``|``died``|``-``."""
        if not adventure_id:
            return None
        from aose.campaigns.treasure_xp import haul_xp
        magic_on = bool(campaign["magic_item_xp"])
        rows = conn.execute("SELECT * FROM treasure_hauls WHERE campaign_id=? AND adventure_id=? "
                            "ORDER BY created_at,rowid", (campaign["id"], adventure_id)).fetchall()
        hauls, cells = [], []
        for row in rows:
            entries = json.loads(row["entries"])
            hauls.append({"id": row["id"], "name": row["name"], "status": row["status"],
                          "kind": _haul_kind(entries), "encounter_id": row["encounter_id"],
                          "total": haul_xp(entries, magic_on)["total"], "revision": row["revision"]})
            cells.append((set(json.loads(row["participants"])), json.loads(row["marks"] or "{}")))
        people = people if people is not None else self._roster(conn, campaign["id"])
        return {"adventure_id": adventure_id, "hauls": hauls,
                "rows": _nest(people, lambda p: {
                    "cells": [cell_state(p["key"], who, marks) for who, marks in cells]})}

    def set_cell(self, campaign_id, uid, haul_id, key, state):
        """Edit one timeline cell: the pending haul's participants and marks."""
        from aose.campaigns.treasure_xp import refuse_non_earners
        if state not in CELL_STATES:
            raise CampaignError(400, "A timeline cell is in, back, died or -.")
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = conn.execute("SELECT * FROM treasure_hauls WHERE id=? AND campaign_id=?",
                               (haul_id, campaign_id)).fetchone()
            if row is None:
                raise CampaignError(404, "Treasure not found.")
            if row["status"] != "pending":
                raise CampaignError(409, "This treasure's XP has already been awarded.")
            people = {p["key"]: p for p in self._roster(conn, campaign_id)}
            if key not in people:
                raise CampaignError(409, "A character has left the campaign; reload the page.")
            if state in ("in", "died"):
                refuse_non_earners(people, [key])
            participants = [k for k in json.loads(row["participants"]) if k != key]
            marks = {k: v for k, v in json.loads(row["marks"] or "{}").items() if k != key}
            if state in ("in", "died"):
                participants.append(key)
            if state in ("back", "died"):
                marks[key] = state
            conn.execute("UPDATE treasure_hauls SET participants=?,marks=?,revision=revision+1,updated_at=? "
                         "WHERE id=?", (_json(participants), _json(marks), int(time.time()), haul_id))
            return {"haul_id": haul_id, "key": key, "state": state}

    # ── the session hub and Back in town ───────────────────────────────────

    def _encounters(self, conn, campaign_id) -> list[dict]:
        result = []
        for row in conn.execute("SELECT * FROM encounters WHERE campaign_id=? "
                                "ORDER BY updated_at DESC,created_at DESC,id", (campaign_id,)):
            monsters = json.loads(row["monsters"])
            outcome = json.loads(row["outcome"] or "{}") if "outcome" in row.keys() else {}
            result.append({"id": row["id"], "name": row["name"], "status": encounter_status(row),
                           "monsters": len(monsters), "standing": sum(1 for m in monsters if m["hp"] > 0),
                           "outcome": outcome, "updated_at": row["updated_at"]})
        return result

    def hub(self, campaign_id, uid) -> dict:
        """The session page: the open session (or None), its adventure, the
        attendance roster (retainers nested, with death states), encounters
        by status, the pending tally, the adventure's timeline and recent
        adventures."""
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            current = self.current(conn, campaign_id)
            people = self._roster(conn, campaign_id)
            attendance = (current["session"] or {}).get("attendance") or {}
            roster = _nest(people, lambda p: {"attendance": attendance.get(p["key"], "away")
                                              if current["session"] else None})
            adventures = [_adventure_view(conn, row) for row in conn.execute(
                "SELECT * FROM adventures WHERE campaign_id=? ORDER BY created_at DESC,rowid DESC LIMIT ?",
                (campaign_id, RECENT_ADVENTURES))]
            adventure = current["adventure"]
            return {"session": current["session"], "adventure": adventure, "roster": roster,
                    "encounters": self._encounters(conn, campaign_id),
                    "pending": self.pending_tally(conn, campaign),
                    "timeline": self.timeline(conn, campaign, adventure and adventure["id"], people),
                    "adventures": adventures, "attendance_states": list(ATTENDANCE)}

    def town(self, campaign_id, uid) -> dict:
        """The Back in town page: every pending haul (the current adventure's
        ticked, or all when there is no adventure), the roster with the
        default survivors ticked and the division default."""
        xp = self._xp()
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            people = self._roster(conn, campaign_id)
            magic_on = bool(campaign["magic_item_xp"])
            adventure = current_adventure(conn, campaign_id)
            adventure_id = adventure["id"] if adventure is not None else None
            rows = conn.execute("SELECT * FROM treasure_hauls WHERE campaign_id=? AND status='pending' "
                                "ORDER BY created_at,rowid", (campaign_id,)).fetchall()
            # Hauls recorded outside any adventure (between sessions) come home
            # with the current one by default.
            ticked = [row for row in rows if adventure_id is None
                      or row["adventure_id"] in (adventure_id, None)]
            ticked_ids = {row["id"] for row in ticked}
            hauls = [{**xp._public(row, people, magic_on), "kind": _haul_kind(json.loads(row["entries"])),
                      "ticked": row["id"] in ticked_ids} for row in rows]
            survivors = set(xp.default_survivors(conn, campaign_id, ticked, adventure_id))
            session = open_session(conn, campaign_id)
            label = session["label"] if session is not None else ""
            if not label and adventure_id:
                last = conn.execute("SELECT label FROM play_sessions WHERE adventure_id=? "
                                    "ORDER BY number DESC LIMIT 1", (adventure_id,)).fetchone()
                label = last["label"] if last else ""
            return {"hauls": hauls, "adventure": _adventure_view(conn, adventure),
                    "roster": _nest(people, lambda p: {"survivor": p["key"] in survivors}),
                    "division": campaign["xp_division"],
                    "divisions": [{"id": "book", "label": "By the book: survivors share everything"},
                                  {"id": "per_fight", "label": "Per fight: each fight shared by who was in it"}],
                    "session_label": label, "pending": self.pending_tally(conn, campaign)}

    # ── End fight ──────────────────────────────────────────────────────────

    @staticmethod
    def _encounter_row(conn, campaign_id, encounter_id):
        row = conn.execute("SELECT * FROM encounters WHERE id=? AND campaign_id=?",
                           (encounter_id, campaign_id)).fetchone()
        if row is None:
            raise CampaignError(404, "Encounter not found.")
        return row

    def end_fight(self, campaign_id, uid, encounter_id, *, outcome, partial_pct=100, participants=(),
                  session_label="", note="", timing=None) -> dict:
        """End the fight. ``participants`` are the XP keys of who was in it
        (held-back party members are marked ``back``; those down now ``died``).
        By ``timing`` (default: the campaign's ``monster_xp_timing``) the
        beaten monsters become a pending monster haul (``{"kind": "haul",
        "haul"}``) or an award preview (``{"kind": "preview", "preview"}``);
        ``none`` awards nothing (``{"kind": "none"}``)."""
        from aose.campaigns.encounters import EncounterService
        from aose.campaigns.treasure_xp import _keys
        if outcome not in OUTCOMES:
            raise CampaignError(400, "Choose how the fight ended: defeated, partial or no XP.")
        if timing not in (None, "town", "immediate"):
            raise CampaignError(400, "Choose when Monster XP is paid: back in town or at once.")
        keys = _keys(list(participants))
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            claim_encounter(conn, campaign_id, encounter_id, status=404)
            timing = timing or campaign["monster_xp_timing"]
        pct = 100
        if outcome == "partial":
            if type(partial_pct) is not int or not 1 <= partial_pct <= 100:
                raise CampaignError(400, "The partial award must be a percentage from 1 to 100.")
            pct = partial_pct
        record = {"outcome": outcome, "partial_pct": pct if outcome != "none" else 0,
                  "participants": keys, "timing": timing, "ended_at": int(time.time())}
        if outcome == "none":
            with self.database.transaction() as conn:
                self._referee(conn, campaign_id, uid)
                claim_encounter(conn, campaign_id, encounter_id)
                self._set_ended(conn, campaign_id, encounter_id, record)
            return {"kind": "none"}
        prefill = EncounterService(self.database, self.data).xp_prefill(campaign_id, uid, encounter_id)
        monsters = prefill["monsters"]
        if not monsters:
            raise CampaignError(400, "This encounter has no monsters to price.")
        if not keys:
            raise CampaignError(400, "Choose at least one character who took part.")
        xp = self._xp()
        if timing == "immediate":
            # The fight ends when the award is confirmed (awards.confirm), so
            # an abandoned preview leaves it running and a second preview of
            # the same fight is refused there.
            preview = xp.encounter_preview(campaign_id, uid, participants=keys, monsters=monsters,
                                           partial_pct=pct, session_label=session_label,
                                           note=_text(note, "Note", 500) or prefill["name"][:500],
                                           encounter_id=encounter_id, outcome=record)
            return {"kind": "preview", "preview": preview}
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = claim_encounter(conn, campaign_id, encounter_id)
            marks = self._fight_marks(conn, campaign_id, row, keys)
            haul = xp.record_monster_haul(campaign_id, uid, participants=keys, monsters=monsters,
                                          partial_pct=pct, name=prefill["name"], note=note,
                                          encounter_id=encounter_id, marks=marks, conn=conn)
            self._set_ended(conn, campaign_id, encounter_id, {**record, "haul_id": haul["id"]})
        return {"kind": "haul", "haul": haul}

    def fight_panel(self, campaign_id, uid, encounter: dict) -> dict:
        """The End fight panel on the encounter page: who can be in the fight
        (the encounter's characters and XP-earning retainers, those down
        included: dying in it still counts as being in it, ticked; then the
        session's other attendees, unticked), the beaten monsters' XP at full
        award (None when a foe has no price yet), the campaign's timing and
        the open session's label."""
        from aose.campaigns.encounters import EncounterService
        from aose.engine import xp_awards
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            people = {p["key"]: p for p in self._roster(conn, campaign_id)}
            session = open_session(conn, campaign_id)
            attending = ([k for k, v in json.loads(session["attendance"]).items() if v in ("present", "pc_along")]
                         if session is not None else [])
            label = session["label"] if session is not None else recent_award_label(conn, campaign_id)
        rows, seen = [], set()
        for p in encounter.get("party") or []:
            if p.get("gone") or p.get("kind") not in ("character", "retainer"):
                continue
            key = (f"a:{p['assignment_id']}" if p["kind"] == "character"
                   else f"r:{p['assignment_id']}:{p.get('ref')}")
            person = people.get(key)
            if person is None or not person["earns_xp"] or key in seen:
                continue
            seen.add(key)
            rows.append({"key": key, "name": person["name"], "kind": person["kind"], "down": bool(p.get("down")),
                         "alive": person["alive"], "ticked": True})
        for key in attending:
            person = people.get(key)
            if person is None or not person["earns_xp"] or key in seen:
                continue
            seen.add(key)
            rows.append({"key": key, "name": person["name"], "kind": person["kind"], "down": not person["alive"],
                         "alive": person["alive"], "ticked": False})
        total = None
        if encounter.get("monsters"):
            prefill = EncounterService(self.database, self.data).xp_prefill(campaign_id, uid, encounter["id"])
            try:
                total = xp_awards.encounter_xp(prefill["monsters"], 100,
                                               table=self.data.game.xp_awards.monster_table)["total"]
            except xp_awards.XpError:
                total = None
        return {"participants": rows, "xp": total, "timing": campaign["monster_xp_timing"],
                "session_label": label}

    def _fight_marks(self, conn, campaign_id, row, keys) -> dict:
        """``back`` for the party (in the encounter, or attending the open
        session) who were not in the fight; ``died`` for fighters down now."""
        people = {p["key"]: p for p in self._roster(conn, campaign_id)}
        around = set()
        for entry in json.loads(row["party"] or "[]"):
            if entry.get("kind") == "character":
                around.add(f"a:{entry['assignment_id']}")
            elif entry.get("kind") == "retainer":
                around.add(f"r:{entry['assignment_id']}:{entry.get('ref')}")
        session = open_session(conn, campaign_id)
        if session is not None:
            around.update(k for k, v in json.loads(session["attendance"]).items()
                          if v in ("present", "pc_along"))
        marks = {k: "back" for k in around - set(keys) if k in people and people[k]["earns_xp"]}
        marks.update({k: "died" for k in keys if k in people and not people[k]["alive"]})
        return marks

    @staticmethod
    def _set_ended(conn, campaign_id, encounter_id, record):
        set_ended(conn, campaign_id, encounter_id, record)

    def reopen(self, campaign_id, uid, encounter_id) -> dict:
        """Reopen an ended fight: its still-pending monster haul is deleted
        (an awarded one must be reversed first) and it runs again."""
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._encounter_row(conn, campaign_id, encounter_id)
            if encounter_status(row) != "ended":
                raise CampaignError(409, "This fight hasn't ended.")
            outcome = json.loads(row["outcome"] or "{}")
            operation_id = outcome.get("operation_id")
            if operation_id and conn.execute(
                    "SELECT 1 FROM operations o WHERE o.id=? AND o.campaign_id=? AND NOT EXISTS("
                    "SELECT 1 FROM operations v WHERE v.reverses_id=o.id)",
                    (operation_id, campaign_id)).fetchone():
                raise CampaignError(409, "This fight's XP has been awarded; reverse that award first.")
            haul_id = outcome.get("haul_id")
            if haul_id:
                haul = conn.execute("SELECT status FROM treasure_hauls WHERE id=? AND campaign_id=?",
                                    (haul_id, campaign_id)).fetchone()
                if haul is not None and haul["status"] != "pending":
                    raise CampaignError(409, "This fight's XP has been awarded; reverse that award first.")
                conn.execute("DELETE FROM treasure_hauls WHERE id=? AND campaign_id=? AND status='pending'",
                             (haul_id, campaign_id))
            conn.execute("UPDATE encounters SET status='running',outcome='{}',updated_at=? "
                         "WHERE id=? AND campaign_id=?", (int(time.time()), encounter_id, campaign_id))
            return {"id": encounter_id, "status": "running"}
