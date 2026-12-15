"""A campaign's shared Party stash: persistence, authority and the atomic move.

One ``party_stashes`` row per campaign holds the ``PartyStash`` JSON; the
``party_stash_log`` ledger records who moved what.  Only a character assigned
to an *active* campaign reaches its stash, and always its own campaign's — the
client never names one.

Dupe safety: every move runs in one SQLite transaction (``BEGIN IMMEDIATE`` —
a single writer, and the hosted request's own transaction when one is open),
reading the character and the stash fresh under that lock, then writing both or
neither.  The stash row is updated only at the revision it was read at, so even
a writer outside the lock could never overwrite a newer stash.  The hosted
middleware also rejects a stale character revision, so a double-submitted form
cannot repeat a move.
"""
from __future__ import annotations

import time

from aose.data.games import pinned_spec
from aose.engine import party_stash as engine
from aose.engine.storage import StorageError
from aose.models import PartyStash, RuleSet

from .repository import ensure_schema, read_snapshot
from .service import CampaignError, require_active, require_campaign

LOG_LIMIT = 30


def load_stash(conn, campaign_id: str) -> tuple[PartyStash, int]:
    """The campaign's stash and its revision (0 when it has never been written)."""
    row = conn.execute("SELECT contents, revision FROM party_stashes WHERE campaign_id=?",
                       (campaign_id,)).fetchone()
    if row is None:
        return PartyStash(), 0
    return PartyStash.model_validate_json(row["contents"]), row["revision"]


def save_stash(conn, campaign_id: str, stash: PartyStash, revision: int) -> None:
    """Write ``stash`` only if it is still at ``revision`` (409 otherwise)."""
    if revision == 0:
        changed = conn.execute(
            "INSERT INTO party_stashes(campaign_id, contents, revision) VALUES (?,?,1) "
            "ON CONFLICT(campaign_id) DO NOTHING", (campaign_id, stash.model_dump_json()))
    else:
        changed = conn.execute(
            "UPDATE party_stashes SET contents=?, revision=revision+1 "
            "WHERE campaign_id=? AND revision=?",
            (stash.model_dump_json(), campaign_id, revision))
    if changed.rowcount != 1:
        raise CampaignError(409, "The party stash changed — showing it as it is now.")


def log_stash(conn, campaign_id: str, actor: str, summary: str) -> None:
    conn.execute("INSERT INTO party_stash_log(campaign_id, created_at, actor, summary) "
                 "VALUES (?,?,?,?)", (campaign_id, int(time.time()), actor, summary))


class PartyStashService:
    def __init__(self, database, data):
        self.database = database
        self.data = data
        ensure_schema(database)

    # -- lookups -----------------------------------------------------------

    @staticmethod
    def _campaign_for(conn, owner_uid: str, character_id: str):
        return conn.execute(
            """SELECT c.id, c.name, c.ruleset FROM assignments a
               JOIN campaigns c ON c.id=a.campaign_id
               JOIN characters ch ON ch.id=a.character_id
               JOIN members m ON m.campaign_id=c.id AND m.uid=ch.owner_uid
               WHERE a.character_id=? AND ch.owner_uid=? AND c.status='active'""",
            (character_id, owner_uid)).fetchone()

    def campaign_for(self, owner_uid: str, character_id: str) -> dict | None:
        """``{campaign_id, name, ruleset}`` when the owner's character is in an
        active campaign (and so may use its party stash), else None. The
        ``RuleSet`` is the campaign's, for the stash's stand-in character."""
        with read_snapshot(self.database) as conn:
            row = self._campaign_for(conn, owner_uid, character_id)
        if row is None:
            return None
        return {"campaign_id": row["id"], "name": row["name"],
                "ruleset": RuleSet.model_validate_json(row["ruleset"])}

    def stash(self, campaign_id: str) -> tuple[PartyStash, int]:
        with read_snapshot(self.database) as conn:
            return load_stash(conn, campaign_id)

    # -- the move ----------------------------------------------------------

    def move(self, characters, character_id: str, *, deposit: bool, category: str,
             ref_id: str, dest=None, src=None, count: int | None = None,
             text: str | None = None) -> str:
        """Deposit (character → stash) or withdraw (stash → ``dest``) one thing,
        atomically.  ``characters`` is the owner's ``HostedCharacters``."""
        from aose.characters.storage import load_character, save_character
        with self.database.transaction() as conn:
            campaign = self._campaign_for(conn, characters.uid, character_id)
            if campaign is None:
                raise CampaignError(404, "The party stash is only open to characters in an active campaign.")
            # Pinned on read and so written back pinned: the GM-control guard in
            # save_character compares pinned rules, so an unpinned spec would
            # read as a rules change.
            spec = pinned_spec(load_character(character_id, characters), self.data)
            stash, revision = load_stash(conn, campaign["id"])
            try:
                if deposit:
                    what = engine.deposit(spec, stash, category, ref_id, count=count, src=src,
                                          data=self.data, text=text)
                else:
                    if dest is None:
                        raise CampaignError(400, "Choose where to put it.")
                    what = engine.withdraw(spec, stash, category, ref_id, dest, count=count,
                                           src=src, data=self.data, text=text)
            except engine.GoneError as error:
                raise CampaignError(409, str(error)) from error
            except (StorageError, KeyError) as error:
                raise CampaignError(400, str(error)) from error
            save_character(character_id, spec, characters)
            save_stash(conn, campaign["id"], stash, revision)
            summary = f"{'put' if deposit else 'took'} {what} {'in' if deposit else 'from'} the party stash"
            log_stash(conn, campaign["id"], spec.name, summary)
            self._announce(conn, campaign["id"], characters.uid, f"{spec.name} {summary}.", [character_id])
            return what

    def _announce(self, conn, campaign_id: str, actor_uid: str | None, text: str,
                  characters: list[str]) -> None:
        """After commit: every member hears of it (the actor's tabs just
        refresh), and every page showing this stash re-reads."""
        from aose.web import live
        members = [row["uid"] for row in conn.execute(
            "SELECT uid FROM members WHERE campaign_id=?", (campaign_id,))]
        live.publish_after_commit(self.database, getattr(self.database, "live_hub", None), [
            (uid, live.event(text, campaign=campaign_id, characters=characters,
                             mine=uid == actor_uid, kind="stash"))
            for uid in members])

    # -- campaign page -----------------------------------------------------

    def view(self, campaign_id: str, uid: str) -> dict:
        """The stash as a member sees it: disguised names unless referee."""
        with read_snapshot(self.database) as conn:
            campaign = require_campaign(conn, campaign_id, uid)
            stash, revision = load_stash(conn, campaign_id)
            log = conn.execute(
                "SELECT created_at, actor, summary FROM party_stash_log WHERE campaign_id=? "
                "ORDER BY id DESC LIMIT ?", (campaign_id, LOG_LIMIT)).fetchall()
        referee = campaign["referee_uid"] == uid
        return {"revision": revision, "is_referee": referee,
                "entries": engine.listing(stash, self.data, reveal=referee),
                "log": [dict(row) for row in log]}

    def identify(self, campaign_id: str, uid: str, instance_id: str, revision: int) -> str:
        """Referee only: identify one unidentified thing in the stash."""
        from aose.engine import identify as identify_engine
        with self.database.transaction() as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid, referee=True))
            stash, current = load_stash(conn, campaign["id"])
            if current != revision:
                raise CampaignError(409, "The party stash changed; refresh before identifying.")
            world = engine.stash_world(
                stash, ruleset=RuleSet.model_validate_json(campaign["ruleset"]))
            entry = next((e for e in identify_engine.unidentified_entries(world, self.data)
                          if e["instance_id"] == instance_id), None)
            try:
                identify_engine.identify(world, instance_id, self.data)
            except ValueError as error:
                raise CampaignError(400, str(error)) from error
            save_stash(conn, campaign["id"], engine.stash_from_world(world), current)
            name = f"{entry['disguise']} — it is {entry['name']}" if entry else "an item"
            log_stash(conn, campaign["id"], "The referee", f"identified {name}")
            self._announce(conn, campaign["id"], uid,
                           f"The referee identified {name} in the party stash.", [])
            return entry["name"] if entry else ""
