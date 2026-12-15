"""A campaign's dice log: on-sheet rolls made for the table or for the referee.

A player rolling from a sheet of a character in an active campaign picks who
sees it:
- ``self``: the roller alone. Nothing is stored or announced.
- ``public``: everyone in the campaign. Stored, shown on the campaign's Rolls
  page, and announced live to every member (the roller's own tabs get a
  silent echo).
- ``referee``: the referee alone, hidden even from the roller. Stored, shown
  only to the referee on the Rolls page and announced only to them; the
  roller's request throws no dice and reads back no result.

The character's campaign is always resolved here from the owner and the
character, never named by the client.
"""
from __future__ import annotations

import json
import time

from aose.engine.dice import describe

from .repository import ensure_schema, read_snapshot
from .service import require_campaign

VISIBILITIES = ("self", "public", "referee")
KEEP = 300          # rolls kept per campaign and visibility; older ones are dropped
PAGE = 100          # rolls shown on the Rolls page


class RollLogService:
    def __init__(self, database):
        self.database = database
        ensure_schema(database)

    def campaign_for(self, owner_uid: str, character_id: str) -> dict | None:
        """``{id, name, referee_uid}`` of the owner's character's active
        campaign, or None outside one."""
        with read_snapshot(self.database) as conn:
            row = conn.execute(
                """SELECT c.id, c.name, c.referee_uid FROM assignments a
                   JOIN campaigns c ON c.id=a.campaign_id
                   JOIN characters ch ON ch.id=a.character_id
                   JOIN members m ON m.campaign_id=c.id AND m.uid=ch.owner_uid
                   WHERE a.character_id=? AND ch.owner_uid=? AND c.status='active'""",
                (character_id, owner_uid)).fetchone()
        return dict(row) if row else None

    def record(self, owner_uid: str, character_id: str, character_name: str,
               visibility: str, result) -> dict | None:
        """Store and announce ``result`` (a ``checks.CheckResult``) made with
        ``visibility``. Returns the campaign it went to, or None when there is
        nothing to store (a roll for the roller alone, or no active campaign)."""
        if visibility not in VISIBILITIES:
            raise ValueError("Unknown roll visibility.")
        if visibility == "self":
            return None
        from aose.web import live
        with self.database.transaction() as conn:
            campaign = conn.execute(
                """SELECT c.id, c.name, c.referee_uid FROM assignments a
                   JOIN campaigns c ON c.id=a.campaign_id
                   JOIN characters ch ON ch.id=a.character_id
                   JOIN members m ON m.campaign_id=c.id AND m.uid=ch.owner_uid
                   WHERE a.character_id=? AND ch.owner_uid=? AND c.status='active'""",
                (character_id, owner_uid)).fetchone()
            if campaign is None:
                return None
            member = conn.execute("SELECT display_name FROM members WHERE campaign_id=? AND uid=?",
                                  (campaign["id"], owner_uid)).fetchone()
            roller = member["display_name"] if member else ""
            conn.execute(
                """INSERT INTO campaign_rolls(campaign_id, roller_uid, roller_name, character_id,
                       character_name, visibility, label, notation, dice, total, outcome, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (campaign["id"], owner_uid, roller, character_id, character_name, visibility,
                 result.label, result.notation, json.dumps(result.dice), result.total,
                 result.outcome, int(time.time())))
            _prune(conn, campaign["id"], visibility)
            text = f"{character_name} rolled {result.text()}"
            if visibility == "public":
                hearers = [row["uid"] for row in conn.execute(
                    "SELECT uid FROM members WHERE campaign_id=?", (campaign["id"],))]
            else:
                hearers = [campaign["referee_uid"]]
                text = f"{text} (for your eyes only)"
            live.publish_after_commit(self.database, getattr(self.database, "live_hub", None), [
                (uid, live.event(text, campaign=campaign["id"], mine=uid == owner_uid,
                                 kind="roll"))
                for uid in hearers])
            return dict(campaign)

    def record_referee(self, campaign_id: str, referee_uid: str, subject: str,
                       visibility: str, result: dict) -> None:
        """Store a roll the referee made for a monster (``subject``, an
        encounter's "Goblin 2"): ``referee`` keeps it on the Rolls page for the
        referee alone; ``public`` also shows it to the table, live."""
        if visibility not in ("public", "referee"):
            raise ValueError("Unknown roll visibility.")
        from aose.web import live
        with self.database.transaction() as conn:
            campaign = require_campaign(conn, campaign_id, referee_uid, referee=True)
            member = conn.execute("SELECT display_name FROM members WHERE campaign_id=? AND uid=?",
                                  (campaign_id, referee_uid)).fetchone()
            conn.execute(
                """INSERT INTO campaign_rolls(campaign_id, roller_uid, roller_name, character_id,
                       character_name, visibility, label, notation, dice, total, outcome, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (campaign_id, referee_uid, member["display_name"] if member else "", "", subject,
                 visibility, result["label"].removeprefix(f"{subject}: "), result["notation"], json.dumps(result["dice"]),
                 result["total"], result.get("outcome") or "", int(time.time())))
            _prune(conn, campaign_id, visibility)
            if visibility == "public":
                text = "The referee rolled " + dice_text(result)
                hearers = [row["uid"] for row in conn.execute(
                    "SELECT uid FROM members WHERE campaign_id=?", (campaign_id,))]
                live.publish_after_commit(self.database, getattr(self.database, "live_hub", None), [
                    (uid, live.event(text, campaign=campaign["id"], mine=uid == referee_uid, kind="roll"))
                    for uid in hearers])

    def view(self, campaign_id: str, uid: str) -> dict:
        """The Rolls page: every public roll, and the referee-only ones for the
        referee. Newest first."""
        with read_snapshot(self.database) as conn:
            campaign = require_campaign(conn, campaign_id, uid)
            referee = campaign["referee_uid"] == uid
            rows = conn.execute(
                "SELECT * FROM campaign_rolls WHERE campaign_id=? "
                + ("" if referee else "AND visibility='public' ")
                + "ORDER BY id DESC LIMIT ?", (campaign_id, PAGE)).fetchall()
        return {
            "campaign": {"id": campaign["id"], "name": campaign["name"],
                         "is_referee": referee, "status": campaign["status"]},
            "rolls": [{
                "id": row["id"], "created_at": row["created_at"],
                "roller": row["roller_name"], "character": row["character_name"],
                "mine": row["roller_uid"] == uid,
                "visibility": row["visibility"], "label": row["label"],
                "notation": row["notation"], "dice": json.loads(row["dice"]),
                "total": row["total"], "outcome": row["outcome"],
            } for row in rows],
        }


def dice_text(result: dict) -> str:
    return describe([result])


def _prune(conn, campaign_id: str, visibility: str) -> None:
    """Keep the newest ``KEEP`` rolls of one visibility: the referee's own
    rolls (a long fight's monster rolls) never push the table's off the log."""
    conn.execute(
        """DELETE FROM campaign_rolls WHERE campaign_id=? AND visibility=? AND id <= (
               SELECT id FROM campaign_rolls WHERE campaign_id=? AND visibility=?
               ORDER BY id DESC LIMIT 1 OFFSET ?)""",
        (campaign_id, visibility, campaign_id, visibility, KEEP))
