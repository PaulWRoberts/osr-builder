"""The referee's XP for defeated monsters and recovered treasure (Referee's
Tome, Awarding XP pp10–11), on top of the atomic award pipeline.

* **Monster XP** is held with the treasure by default (campaign setting
  ``monster_xp_timing`` = ``town``): the priced foes become a *monster haul*,
  a treasure haul whose one entry is ``{"kind": "monsters", ...}``.  With
  ``immediate`` the priced total is split evenly into an award preview at once.
* **Treasure XP** waits: a *treasure haul* records what the party found and
  who helped find it.  Its XP stays pending until the party is back in town.
* **Back in town** (``town_preview``) prices every chosen pending haul (plus
  any Other XP) and divides the sum once between the survivors
  (``xp_awards.divide_party_xp``, by the book or per fight), so each person's
  whole share goes into one award: a retainer's -50% and the prime requisite
  run once.  Confirming marks every haul awarded (and may close the
  adventure); reversing the award puts them back to pending.  The per-haul
  "Return to base" (``return_preview``) is the old one-haul path.

A participant key is ``a:<assignment id>`` (a player character) or
``r:<assignment id>:<retainer id>`` (one of that character's retainers).  A
retainer's share takes its own -50% where it lands (``AwardsService``).
"""
from __future__ import annotations

import json
import time
import uuid

from aose.campaigns.awards import AwardsService, _integer, _json, _text
from aose.campaigns.repository import ensure_schema, open_adventure_id, read_snapshot
from aose.campaigns.service import CampaignError, require_active, require_campaign
from aose.campaigns.sessions import claim_encounter, set_ended
from aose.data.games import load_pinned
from aose.engine import death
from aose.engine import xp_awards
from aose.engine.currency import DENOMINATIONS

NAME_MAX = 120
NOTE_MAX = 2000
MAX_ENTRIES = 200
MAX_MONSTERS = 100
MAX_PARTICIPANTS = 200


def _state(spec, data) -> str:
    try:
        return death.effective_state(spec, data)
    except (ValueError, KeyError, TypeError, AttributeError):
        return "alive"


def _alive(spec, data) -> bool:
    return _state(spec, data) in ("alive", "dying")


def _earns_xp(spec, data) -> bool:
    """False for a retainer whose stat block earns no XP (Dolmenwood
    townsfolk, DPB p25, p135: not counted in the division)."""
    entry = spec.monster
    monster = data.monsters.get(entry.monster_id) if entry else None
    return monster is None or monster.earns_xp


def _no_xp_message(spec, data) -> str:
    monster = data.monsters.get(spec.monster.monster_id) if spec.monster else None
    return f"{monster.name if monster else 'These'} retainers gain no XP."


def roster(conn, campaign_id, data) -> list[dict]:
    """Every character who can share XP: each assigned PC, then its retainers.
    ``earns_xp`` is false for a retainer whose stat block earns none."""
    rows = conn.execute(
        """SELECT a.id AS assignment_id,c.spec,m.display_name FROM assignments a
           JOIN characters c ON c.id=a.character_id
           JOIN members m ON m.campaign_id=a.campaign_id AND m.uid=c.owner_uid
           WHERE a.campaign_id=? ORDER BY a.rowid""", (campaign_id,)).fetchall()
    result = []
    for row in rows:
        spec = load_pinned(row["spec"], data)
        aid = row["assignment_id"]
        result.append({"key": f"a:{aid}", "assignment_id": aid, "retainer_id": None,
                       "name": spec.name, "player": row["display_name"], "kind": "character",
                       "alive": _alive(spec, data), "death_state": _state(spec, data),
                       "earns_xp": True})
        for retainer in spec.retainers:
            result.append({"key": f"r:{aid}:{retainer.id}", "assignment_id": aid,
                           "retainer_id": retainer.id, "name": retainer.spec.name or "Retainer",
                           "player": row["display_name"], "kind": "retainer",
                           "employer": spec.name, "alive": _alive(retainer.spec, data),
                           "death_state": _state(retainer.spec, data),
                           "earns_xp": _earns_xp(retainer.spec, data),
                           **({} if _earns_xp(retainer.spec, data)
                              else {"no_xp": _no_xp_message(retainer.spec, data)})})
    return result


def refuse_non_earners(by_key: dict, keys) -> None:
    """400 for a participant who gains no XP: townsfolk are not party members
    for the XP division (DPB p25)."""
    for key in keys:
        if by_key.get(key, {}).get("earns_xp") is False:
            raise CampaignError(400, by_key[key]["no_xp"])


def _keys(value) -> list[str]:
    if not isinstance(value, list) or len(value) > MAX_PARTICIPANTS:
        raise CampaignError(400, "Choose the characters who took part.")
    keys = [_text(k, "Participant", 400, True) for k in value]
    if len(keys) != len(set(keys)):
        raise CampaignError(400, "Choose each character once.")
    return keys


def split_allocations(people: list[dict], keys: list[str], total: int) -> dict:
    """Split ``total`` evenly between the participants ``keys`` names, as award
    allocations: one per player character (with its retainers' shares)."""
    by_key = {p["key"]: p for p in people}
    missing = [k for k in keys if k not in by_key]
    if missing:
        raise CampaignError(409, "A character taking part has left the campaign; reload the page.")
    if not keys:
        raise CampaignError(400, "Choose at least one character to share the XP.")
    refuse_non_earners(by_key, keys)
    each, leftover = xp_awards.split_evenly(total, len(keys))
    allocations: dict[str, dict] = {}
    for key in keys:
        person = by_key[key]
        allocation = allocations.setdefault(person["assignment_id"], {
            "assignment_id": person["assignment_id"], "xp": 0, "coins": {}, "grants": []})
        if person["kind"] == "character":
            allocation["xp"] = each
        else:
            allocation.setdefault("retainer_xp", {})[person["retainer_id"]] = each
    return {"allocations": list(allocations.values()), "each": each, "leftover": leftover,
            "shares": len(keys), "names": [by_key[k]["name"] for k in keys],
            "phrase": people_phrase([by_key[k] for k in keys])}


def share_allocations(people: list[dict], shares: dict[str, int]) -> list[dict]:
    """Award allocations giving each person (by key) their whole share: one
    per player character, its retainers' shares beside it."""
    by_key = {p["key"]: p for p in people}
    allocations: dict[str, dict] = {}
    for key, amount in shares.items():
        if amount <= 0:  # nothing to give: no receipt
            continue
        person = by_key[key]
        allocation = allocations.setdefault(person["assignment_id"], {
            "assignment_id": person["assignment_id"], "xp": 0, "coins": {}, "grants": []})
        if person["kind"] == "character":
            allocation["xp"] = amount
        else:
            allocation.setdefault("retainer_xp", {})[person["retainer_id"]] = amount
    return list(allocations.values())


def _monsters(value, table=True) -> list[dict]:
    """The posted foes: by Hit Dice (``table``), else by the referee's XP."""
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_MONSTERS:
        raise CampaignError(400, f"List from 1 to {MAX_MONSTERS} defeated monsters.")
    clean = []
    for number, monster in enumerate(value, 1):
        if not isinstance(monster, dict):
            raise CampaignError(400, f"Monster {number}: must be an object.")
        if not table:
            clean.append({"name": _text(monster.get("name", ""), f"Monster {number} name", 120),
                          "xp": monster.get("xp"), "count": monster.get("count", 1)})
            continue
        clean.append({"name": _text(monster.get("name", ""), f"Monster {number} name", 120),
                      "hd": _text(monster.get("hd", ""), f"Monster {number} Hit Dice", 40, True),
                      "count": monster.get("count", 1), "peril": monster.get("peril") is True})
    return clean


def _count(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def people_phrase(people: list[dict]) -> str:
    """"4 characters", or "3 characters and 1 retainer" when retainers share."""
    retainers = sum(1 for p in people if p.get("kind") == "retainer")
    characters = len(people) - retainers
    if not retainers:
        return _count(characters, "character")
    if not characters:
        return _count(retainers, "retainer")
    return f"{_count(characters, 'character')} and {_count(retainers, 'retainer')}"


def _ways(split):
    n = split["shares"]
    who = split.get("phrase") or _count(n, "character")
    return f"to {who}" if n == 1 else f"split between {who}: {split['each']:,} each"


def _plural(count, name):
    return f"{count} × {name}" if count > 1 else name


def encounter_reason(encounter: dict, split: dict) -> str:
    """The receipt's reason line: what was defeated and how the XP divided."""
    pieces = []
    for m in encounter["monsters"]:
        label = m["name"] or "Monster"
        if not m["hd"]:      # typed by the referee: no Hit Dice
            pieces.append(f"{_plural(m['count'], label)} ({m['each']:,} XP each)")
            continue
        extra = ", extraordinary peril" if m["peril"] else ""
        pieces.append(f"{_plural(m['count'], label)} (HD {m['hd']}{extra}, {m['each']:,} XP each)")
    partial = (f", {encounter['partial_pct']}% partial award of {encounter['subtotal']:,}"
               if encounter["partial_pct"] != 100 else "")
    text = f"Monster XP: {'; '.join(pieces)}. {encounter['total']:,} XP{partial}, {_ways(split)}"
    if split["leftover"]:
        text += f" ({split['leftover']} left over)"
    text += "."
    return text if len(text) <= 2000 else text[:1997] + "…"


# ── treasure hauls ─────────────────────────────────────────────────────────

def _entry(raw, number, denoms=frozenset(DENOMINATIONS)) -> dict:
    if not isinstance(raw, dict):
        raise CampaignError(400, f"Treasure {number}: must be an object.")
    kind = raw.get("kind")
    label = _text(raw.get("label", ""), f"Treasure {number} description", 200)
    if kind == "coins":
        coins = raw.get("coins", {})
        if not isinstance(coins, dict) or any(d not in denoms for d in coins):
            raise CampaignError(400, f"Treasure {number}: choose valid coin denominations.")
        coins = {d: _integer(n, d.upper()) for d, n in coins.items() if n}
        if not coins:
            raise CampaignError(400, f"Treasure {number}: enter some coins.")
        return {"kind": "coins", "label": label, "coins": coins}
    if kind == "valuable":
        return {"kind": "valuable", "label": label,
                "gp": _integer(raw.get("gp", 0), f"Treasure {number} value (gp)")}
    if kind == "magic":
        item_type = raw.get("item_type")
        if item_type not in xp_awards.MAGIC_ITEM_XP:
            raise CampaignError(400, f"Treasure {number}: choose a magic item type.")
        entry = {"kind": "magic", "label": label, "item_type": item_type,
                 "count": _integer(raw.get("count", 1), f"Treasure {number} count", 1, 10000),
                 "plus": _integer(raw.get("plus", 0), f"Treasure {number} plus", 0, 10),
                 "spell_levels": _integer(raw.get("spell_levels", 0), f"Treasure {number} spell levels", 0, 100)}
        try:
            xp_awards.magic_item_xp(item_type, plus=entry["plus"], count=entry["count"],
                                    spell_levels=entry["spell_levels"])
        except xp_awards.XpError as error:
            raise CampaignError(400, f"Treasure {number}: {error}") from None
        return entry
    if kind == "monsters":
        return _monster_entry(raw, number, label)
    raise CampaignError(400, f"Treasure {number}: choose coins, a valuable or a magic item.")


def _monster_entry(raw, number, label) -> dict:
    """A monster haul's entry: the priced foes (as ``xp_awards.encounter_xp``
    prices them) and the partial award; its XP is recomputed from them."""
    lines = raw.get("monsters")
    if not isinstance(lines, list) or not 1 <= len(lines) <= MAX_MONSTERS:
        raise CampaignError(400, f"Treasure {number}: list from 1 to {MAX_MONSTERS} defeated monsters.")
    clean, subtotal = [], 0
    for index, line in enumerate(lines, 1):
        if not isinstance(line, dict):
            raise CampaignError(400, f"Treasure {number}: monster {index} must be an object.")
        count = _integer(line.get("count", 1), f"Treasure {number} monster {index} count", 1, 10000)
        each = _integer(line.get("each", 0), f"Treasure {number} monster {index} XP",
                        0, xp_awards.MAX_TYPED_XP)
        clean.append({"name": _text(line.get("name", ""), f"Treasure {number} monster {index} name", 120),
                      "hd": _text(str(line.get("hd") or ""), f"Treasure {number} monster {index} Hit Dice", 40),
                      "count": count, "peril": line.get("peril") is True,
                      "row": _text(str(line.get("row") or ""), f"Treasure {number} monster {index} row", 40),
                      "each": each, "xp": each * count})
        subtotal += each * count
    partial_pct = _integer(raw.get("partial_pct", 100), f"Treasure {number} partial award", 1, 100)
    return {"kind": "monsters", "label": label or "Monsters defeated", "monsters": clean,
            "partial_pct": partial_pct, "subtotal": subtotal, "xp": subtotal * partial_pct // 100}


def monster_entry(encounter: dict, label: str = "") -> dict:
    """A monster haul's entry from a priced encounter (``encounter_xp``)."""
    return _monster_entry({"monsters": encounter["monsters"], "partial_pct": encounter["partial_pct"]},
                          1, label)


def haul_xp(entries: list[dict], magic_item_xp: bool) -> dict:
    """Price a haul: 1 XP per gp of coins (pooled, rounded down) and valuables;
    magic items only under the optional rule; defeated monsters (a monster
    haul) at their priced XP.  Each entry gains its ``xp``."""
    priced, cp, monsters = [], 0, 0
    for entry in entries:
        line = dict(entry)
        if entry["kind"] == "monsters":
            line["xp"] = entry["subtotal"] * entry["partial_pct"] // 100
            monsters += line["xp"]
        elif entry["kind"] == "coins":
            purse = entry["coins"]
            cp += xp_awards.coins_gp({d: n * 100 for d, n in purse.items()})  # exact cp
            line["xp"] = xp_awards.coins_gp(purse)
        elif entry["kind"] == "valuable":
            cp += entry["gp"] * 100
            line["xp"] = entry["gp"]
        else:
            value = xp_awards.magic_item_xp(entry["item_type"], plus=entry["plus"], count=entry["count"],
                                            spell_levels=entry["spell_levels"])
            line["table_xp"] = value
            line["xp"] = value if magic_item_xp else 0
        priced.append(line)
    treasure = cp // 100
    magic = sum(line["xp"] for line in priced if line["kind"] == "magic")
    return {"entries": priced, "treasure_xp": treasure, "magic_xp": magic, "monster_xp": monsters,
            "total": treasure + magic + monsters, "magic_item_xp": magic_item_xp}


def magic_type(entry: dict, data) -> tuple[str, int, int] | None:
    """The XP for magic items row of an award receipt's item entry, as
    ``(type, plus, spell levels)``; None when it is not a magic item (mundane
    gear) or the table has no row for it (a spell book)."""
    kind = entry.get("kind")
    if kind == "enchanted":
        ench = data.enchantments.get(entry.get("enchantment_id") or "")
        base = data.items.get(entry.get("catalog_id") or "")
        if ench is None:
            return None
        plus = max(1, ench.magic_bonus)
        if ench.kind == "ammunition":
            return "ammunition", plus, 0
        if ench.kind == "shield":
            return "shield", plus, 0
        if ench.kind == "armor":
            base_id = (getattr(base, "base_armor", None) or getattr(base, "id", "")) if base else ""
            if getattr(base, "movement_impact", "metal") == "leather" or "leather" in base_id:
                return "leather_armour", plus, 0
            return ("plate_mail" if "plate" in base_id else "chain_mail"), plus, 0
        return ("sword" if base is not None and "sword" in base.id else "weapon"), plus, 0
    if kind == "spell_source":
        if not entry.get("spell_ids") or entry.get("source_kind") == "spellbook":
            return None
        levels = sum(data.spells[s].level for s in entry["spell_ids"] if s in data.spells)
        return ("spell_scroll", 0, levels) if levels else None
    if kind not in ("item", "magic_item"):
        return None
    item = data.items.get(entry.get("catalog_id") or "")
    if item is None or getattr(item, "item_type", None) != "magic":
        return None
    category, item_id = item.category, item.id
    if category == "magic_potions":
        return "potion", 0, 0
    if category == "magic_rings":
        return "ring", 0, 0
    if category == "scrolls":
        return "protection_scroll", 0, 0
    for prefix, row in (("rod", "rod"), ("staff", "staff"), ("wand", "wand")):
        if item_id.startswith(prefix):
            return row, 0, 0
    return "misc", 0, 0


def treasure_from_details(details_list: list[dict], data) -> list[dict]:
    """A haul's entries from what an award actually gave (each recipient's and
    the party stash's receipt details): its coins pooled, each gem or
    jewellery piece at its value, and each magic item on the table.  Mundane
    gear and free-text possessions carry no XP (add a valuable by hand), nor
    does a magic item in a game without XP for magic items (Dolmenwood)."""
    magic_offered = data.game.xp_awards.magic_item_xp
    coins: dict[str, int] = {}
    entries = []
    for details in details_list:
        held = [details.get("coins") or {}, *((r.get("coins") or {}) for r in details.get("retainers") or [])]
        for denom, amount in (pair for c in held for pair in c.items()):  # retainers' shares too
            if amount > 0:
                coins[denom] = coins.get(denom, 0) + amount
        for item in details.get("items") or []:
            gained = item.get("delta", 0)
            if gained <= 0:
                continue
            name = (item.get("name") or "")[:200]
            if item.get("kind") in ("gem", "jewellery"):
                entries.append({"kind": "valuable", "label": name if gained == 1 else f"{name} × {gained}",
                                "gp": (item.get("value") or 0) * gained})
                continue
            row = magic_type(item, data) if magic_offered else None
            if row is not None:
                item_type, plus, levels = row
                entries.append({"kind": "magic", "label": name, "item_type": item_type, "count": gained,
                                "plus": plus, "spell_levels": levels})
    if coins:
        entries.insert(0, {"kind": "coins", "label": "Coins", "coins": coins})
    return entries


MARKS = ("back", "died")


def insert_haul(conn, campaign_id, *, name, note="", participants=(), entries=(), encounter_id=None,
                marks=None, found_operation_id=None) -> str:
    """Insert a pending haul; one made while a session is open joins its adventure."""
    now, haul_id = int(time.time()), uuid.uuid4().hex
    conn.execute("INSERT INTO treasure_hauls(id,campaign_id,name,note,participants,entries,status,"
                 "found_operation_id,revision,created_at,updated_at,adventure_id,encounter_id,marks) "
                 "VALUES (?,?,?,?,?,?,'pending',?,1,?,?,?,?,?)",
                 (haul_id, campaign_id, name, note, _json(list(participants)), _json(list(entries)),
                  found_operation_id, now, now, open_adventure_id(conn, campaign_id), encounter_id,
                  _json(marks or {})))
    return haul_id


DIVISION_RULES = {"book": "By the book: survivors share everything",
                  "per_fight": "Per fight: each fight's XP is shared by the survivors who were in it"}


def _clip(text, maximum=2000):
    return text if len(text) <= maximum else text[:maximum - 1] + "…"


def town_reason(divided, division, people, *, monster=0, treasure=0, magic=0, other_xp=0,
                other_reason="") -> str:
    """The Back in town receipt line: what was brought back, the rule used
    and how it divided."""
    parts = []
    if monster:
        parts.append(f"{monster:,} for monsters")
    if treasure:
        parts.append(f"{treasure:,} for treasure")
    if magic:
        parts.append(f"{magic:,} for magic items")
    if other_xp:
        parts.append(f"{other_xp:,} other XP" + (f" ({other_reason})" if other_reason else ""))
    made = f" ({' + '.join(parts)})" if parts else ""
    shares = sorted(set(divided["shares"].values()))
    who = people_phrase(people)
    if len(shares) == 1:
        split = f"{shares[0]:,} each" if len(people) > 1 else f"{shares[0]:,}"
        split = f"between {who}: {split}" if len(people) > 1 else f"to {who}"
    else:
        names = ", ".join(f"{p['name']} {divided['shares'][p['key']]:,}" for p in people)
        split = f"between {who}: {names}"
    text = (f"Back in town. {DIVISION_RULES[division]}. {divided['total']:,} XP{made}, {split}")
    extras = []
    if divided["lost"]:
        extras.append(f"{divided['lost']:,} lost with no survivor")
    rest = divided["leftover"] - divided["lost"]
    if rest:
        extras.append(f"{rest:,} left over")
    return text + (f" ({'; '.join(extras)})" if extras else "") + "."


class XpService:
    def __init__(self, database, data):
        self.database = database
        self.data = data
        ensure_schema(database)

    @staticmethod
    def _referee(conn, campaign_id, uid):
        return require_active(require_campaign(conn, campaign_id, uid, referee=True))

    def participants(self, campaign_id, uid):
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            rules = self.data.game.xp_awards
            return {"magic_item_xp": bool(campaign["magic_item_xp"]),
                    "participants": roster(conn, campaign_id, self.data),
                    "monster_table": rules.monster_table,
                    "magic_item_xp_offered": rules.magic_item_xp}

    # ── monsters: priced and split at once ──────────────────────────────────

    def encounter_preview(self, campaign_id, uid, *, participants, monsters, partial_pct=100,
                          session_label="", note="", encounter_id=None, outcome=None):
        """Price the defeated monsters, split the XP and make an award preview.
        With ``encounter_id`` (one of the referee's fights, not yet ended and
        with no XP recorded) confirming the award ends that fight, with
        ``outcome`` as its End fight record."""
        keys = _keys(participants)
        table = self.data.game.xp_awards.monster_table
        monsters = _monsters(monsters, table)
        partial_pct = _integer(partial_pct, "Partial award", 1, 100)
        note = _text(note, "Note", 500)
        try:
            encounter = xp_awards.encounter_xp(monsters, partial_pct, table=table)
        except xp_awards.XpError as error:
            raise CampaignError(400, str(error)) from None
        if encounter_id is not None:
            encounter_id = _text(encounter_id, "Encounter", 200, True)
        with read_snapshot(self.database) as conn:
            self._referee(conn, campaign_id, uid)
            if encounter_id is not None:
                claim_encounter(conn, campaign_id, encounter_id, status=404)
            split = split_allocations(roster(conn, campaign_id, self.data), keys, encounter["total"])
        reason = encounter_reason(encounter, split)
        if note:
            reason = f"{note} — {reason}"[:2000]
        source = {"kind": "monsters", **encounter, "shares": split["shares"], "each": split["each"],
                  "leftover": split["leftover"], "participants": split["names"]}
        if encounter_id is not None:
            source["encounter_id"] = encounter_id
            source["outcome"] = outcome or {
                "outcome": "defeated" if partial_pct == 100 else "partial", "partial_pct": partial_pct,
                "participants": keys, "timing": "immediate", "ended_at": int(time.time())}
        return AwardsService(self.database, self.data).preview(
            campaign_id, uid, split["allocations"], session_label, reason, source=source)

    # ── treasure hauls: pending until returned to base ──────────────────────

    @staticmethod
    def _row(conn, campaign_id, haul_id):
        row = conn.execute("SELECT * FROM treasure_hauls WHERE id=? AND campaign_id=?",
                           (haul_id, campaign_id)).fetchone()
        if row is None:
            raise CampaignError(404, "Treasure not found.")
        return row

    def _public(self, row, people, magic_on):
        by_key = {p["key"]: p for p in people}
        keys = json.loads(row["participants"])
        participants = [{**by_key[k], "present": True} if k in by_key
                        else {"key": k, "name": "Left the campaign", "present": False, "alive": False,
                              "kind": "gone"} for k in keys]
        return {"id": row["id"], "name": row["name"], "note": row["note"], "status": row["status"],
                "participants": participants, **haul_xp(json.loads(row["entries"]), magic_on),
                "awarded_operation_id": row["awarded_operation_id"],
                "found_operation_id": row["found_operation_id"], "revision": row["revision"],
                "adventure_id": row["adventure_id"], "encounter_id": row["encounter_id"],
                "marks": json.loads(row["marks"] or "{}"),
                "divided_operation_id": row["divided_operation_id"],
                "created_at": row["created_at"], "updated_at": row["updated_at"]}

    def _fields(self, conn, campaign_id, name, note, participants, entries):
        name = _text(name, "Name", NAME_MAX, True)
        note = _text(note, "Note", NOTE_MAX)
        keys = _keys(participants)
        people = {p["key"]: p for p in roster(conn, campaign_id, self.data)}
        if not set(keys) <= set(people):
            raise CampaignError(409, "A character taking part has left the campaign; reload the page.")
        refuse_non_earners(people, keys)
        if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
            raise CampaignError(400, f"Record at most {MAX_ENTRIES} treasures.")
        denoms = {d.id for d in self.data.game.currency}
        clean = [_entry(raw, number, denoms) for number, raw in enumerate(entries, 1)]
        return name, note, keys, clean

    def list(self, campaign_id, uid):
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            people = roster(conn, campaign_id, self.data)
            magic_on = bool(campaign["magic_item_xp"])
            result = {"pending": [], "awarded": []}
            for row in conn.execute("SELECT * FROM treasure_hauls WHERE campaign_id=? "
                                    "ORDER BY updated_at DESC,created_at DESC,id", (campaign_id,)):
                result[row["status"]].append(self._public(row, people, magic_on))
            return result

    def get(self, campaign_id, uid, haul_id):
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            return self._public(self._row(conn, campaign_id, haul_id),
                                roster(conn, campaign_id, self.data), bool(campaign["magic_item_xp"]))

    def create(self, campaign_id, uid, *, name, note="", participants=(), entries=()):
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            name, note, keys, clean = self._fields(conn, campaign_id, name, note, list(participants),
                                                   list(entries))
            haul_id = insert_haul(conn, campaign_id, name=name, note=note, participants=keys,
                                  entries=clean)
            return self._public(self._row(conn, campaign_id, haul_id),
                                roster(conn, campaign_id, self.data), bool(campaign["magic_item_xp"]))

    def update(self, campaign_id, uid, haul_id, revision, *, name, note, participants, entries):
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, haul_id)
            if row["revision"] != revision:
                raise CampaignError(409, "This treasure changed; reload before saving.")
            if row["status"] != "pending":
                raise CampaignError(409, "This treasure's XP has already been awarded.")
            name, note, keys, clean = self._fields(conn, campaign_id, name, note, participants, entries)
            conn.execute("UPDATE treasure_hauls SET name=?,note=?,participants=?,entries=?,"
                         "revision=revision+1,updated_at=? WHERE id=?",
                         (name, note, _json(keys), _json(clean), int(time.time()), haul_id))
            return self._public(self._row(conn, campaign_id, haul_id),
                                roster(conn, campaign_id, self.data), bool(campaign["magic_item_xp"]))

    def delete(self, campaign_id, uid, haul_id):
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            self._row(conn, campaign_id, haul_id)
            conn.execute("DELETE FROM treasure_hauls WHERE id=?", (haul_id,))

    # ── monster hauls: held with the treasure until back in town ────────────

    def price_monsters(self, monsters, partial_pct=100):
        """The posted foes priced (``encounter_xp``), refusals as 400s."""
        table = self.data.game.xp_awards.monster_table
        monsters = _monsters(monsters, table)
        partial_pct = _integer(partial_pct, "Partial award", 1, 100)
        try:
            return xp_awards.encounter_xp(monsters, partial_pct, table=table)
        except xp_awards.XpError as error:
            raise CampaignError(400, str(error)) from None

    def record_monster_haul(self, campaign_id, uid, *, participants, monsters, partial_pct=100,
                            name="", note="", encounter_id=None, marks=None, conn=None):
        """Hold the defeated monsters' XP as a pending monster haul (Monster XP
        in ``town`` timing, End fight). ``marks`` (``{key: 'back'|'died'}``)
        records who was held back or died in the fight. Returns the haul."""
        keys = _keys(participants)
        if not keys:
            raise CampaignError(400, "Choose at least one character who took part.")
        encounter = self.price_monsters(monsters, partial_pct)
        note = _text(note, "Note", NOTE_MAX)
        name = _text(name, "Name", NAME_MAX) or "Monsters defeated"
        entry = monster_entry(encounter, label=name)
        if conn is not None:
            return self._record_monster_haul(conn, campaign_id, uid, keys, entry, name, note,
                                             encounter_id, marks)
        with self.database.transaction() as conn:
            return self._record_monster_haul(conn, campaign_id, uid, keys, entry, name, note,
                                             encounter_id, marks)

    def _record_monster_haul(self, conn, campaign_id, uid, keys, entry, name, note, encounter_id, marks):
        campaign = self._referee(conn, campaign_id, uid)
        people = roster(conn, campaign_id, self.data)
        by_key = {p["key"]: p for p in people}
        if not set(keys) <= set(by_key):
            raise CampaignError(409, "A character taking part has left the campaign; reload the page.")
        refuse_non_earners(by_key, keys)
        if encounter_id is not None:
            # One fight's XP is held once; holding it ends the fight (End fight
            # then records its own outcome over this one).
            encounter_id = _text(encounter_id, "Encounter", 200, True)
            claim_encounter(conn, campaign_id, encounter_id, status=404)
        marks = {k: v for k, v in (marks or {}).items() if v in MARKS and k in by_key}
        haul_id = insert_haul(conn, campaign_id, name=name, note=note, participants=keys,
                              entries=[entry], encounter_id=encounter_id, marks=marks)
        if encounter_id is not None:
            pct = entry.get("partial_pct", 100)
            set_ended(conn, campaign_id, encounter_id, {
                "outcome": "defeated" if pct == 100 else "partial", "partial_pct": pct,
                "participants": keys, "timing": "town", "ended_at": int(time.time()), "haul_id": haul_id})
        return self._public(self._row(conn, campaign_id, haul_id), people, bool(campaign["magic_item_xp"]))

    # ── back in town: one award over every haul ─────────────────────────────

    def default_survivors(self, conn, campaign_id, haul_rows, adventure_id=None) -> list[str]:
        """Who Back in town ticks: everyone on the adventure (present or PC
        along in any of its sessions, plus every participant of the chosen
        hauls) who is alive now (a PC raised before getting home is paid) and
        earns XP. In roster order."""
        on_adventure = set()
        for row in haul_rows:
            on_adventure.update(json.loads(row["participants"]))
        if adventure_id:
            for session in conn.execute("SELECT attendance FROM play_sessions WHERE campaign_id=? "
                                        "AND adventure_id=?", (campaign_id, adventure_id)):
                on_adventure.update(k for k, v in json.loads(session["attendance"]).items()
                                    if v in ("present", "pc_along"))
        return [p["key"] for p in roster(conn, campaign_id, self.data)
                if p["key"] in on_adventure and p["alive"] and p["earns_xp"]]

    def town_preview(self, campaign_id, uid, *, haul_ids, survivors, division=None, other_xp=0,
                     other_reason="", session_label="", close_adventure=True, note=""):
        """Back in town: price every chosen pending haul (plus ``other_xp``),
        divide the sum once between ``survivors`` (``xp_awards.divide_party_xp``)
        and make one award preview. ``division`` defaults to the campaign's."""
        if not isinstance(haul_ids, list) or len(haul_ids) > MAX_ENTRIES:
            raise CampaignError(400, "Choose the treasure and monsters brought back.")
        haul_ids = list(dict.fromkeys(_text(h, "Treasure", 200, True) for h in haul_ids))
        keys = _keys(survivors)
        if not keys:
            raise CampaignError(400, "Choose at least one survivor to share the XP.")
        other_xp = _integer(other_xp, "Other XP", 0, xp_awards.MAX_TYPED_XP)
        other_reason = _text(other_reason, "Other XP reason", 200)
        note = _text(note, "Note", 500)
        if not haul_ids and not other_xp:
            raise CampaignError(400, "Choose the treasure and monsters brought back.")
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            division = division or campaign["xp_division"]
            if division not in xp_awards.DIVISIONS:
                raise CampaignError(400, "Choose how the XP is divided: by the book or per fight.")
            magic_on = bool(campaign["magic_item_xp"])
            rows = [self._row(conn, campaign_id, h) for h in haul_ids]
            if any(row["status"] != "pending" for row in rows):
                raise CampaignError(409, "A treasure's XP has already been awarded; reload the page.")
            people = roster(conn, campaign_id, self.data)
            by_key = {p["key"]: p for p in people}
            if not set(keys) <= set(by_key):
                raise CampaignError(409, "A character sharing the XP has left the campaign; reload the page.")
            refuse_non_earners(by_key, keys)
            adventure_id = open_adventure_id(conn, campaign_id)
            if adventure_id is None:
                open_row = conn.execute("SELECT id FROM adventures WHERE campaign_id=? AND status='open'",
                                        (campaign_id,)).fetchone()
                adventure_id = open_row["id"] if open_row else None
        priced = [(row, haul_xp(json.loads(row["entries"]), magic_on)) for row in rows]
        hauls = [{"total": p["total"], "participants": json.loads(row["participants"])} for row, p in priced]
        if other_xp:
            hauls.append({"total": other_xp, "participants": keys})
        try:
            divided = xp_awards.divide_party_xp(hauls, keys, division)
        except xp_awards.XpError as error:
            raise CampaignError(400, str(error)) from None
        monster = sum(p["monster_xp"] for _, p in priced)
        treasure = sum(p["treasure_xp"] for _, p in priced)
        magic = sum(p["magic_xp"] for _, p in priced)
        reason = town_reason(divided, division, [by_key[k] for k in keys], monster=monster,
                             treasure=treasure, magic=magic, other_xp=other_xp, other_reason=other_reason)
        if note:
            reason = f"{note} — {reason}"
        each = sorted(set(n for n in divided["shares"].values() if n > 0))
        player_reason = _clip(f"Back in town: {divided['total']:,} XP for the party, "
                              f"{DIVISION_RULES[division][0].lower()}{DIVISION_RULES[division][1:]}.")
        if not each:
            raise CampaignError(400, "Nobody gains XP from this: bring back more, or choose fewer survivors.")
        source = {"kind": "town", "haul_ids": haul_ids, "division": division,
                  "haul_revisions": {row["id"]: row["revision"] for row in rows},
                  "player_reason": player_reason,
                  "adventure_id": adventure_id, "close_adventure": bool(close_adventure and adventure_id),
                  "total": divided["total"], "monster_xp": monster, "treasure_xp": treasure,
                  "magic_xp": magic, "other_xp": other_xp, "other_reason": other_reason,
                  "shares": divided["shares"], "leftover": divided["leftover"], "lost": divided["lost"],
                  "hauls": [{"id": row["id"], "name": row["name"], "total": p["total"]} for row, p in priced],
                  "participants": [by_key[k]["name"] for k in keys]}
        return AwardsService(self.database, self.data).preview(
            campaign_id, uid, share_allocations(people, divided["shares"]), session_label,
            _clip(reason), source=source)

    def return_preview(self, campaign_id, uid, haul_id, *, survivors, session_label=""):
        """The haul is back at base: split its XP evenly between ``survivors``
        (participants who made it back) as an award preview."""
        keys = _keys(survivors)
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, haul_id)
            if row["status"] != "pending":
                raise CampaignError(409, "This treasure's XP has already been awarded.")
            if not set(keys) <= set(json.loads(row["participants"])):
                raise CampaignError(400, "Only characters who helped find the treasure share its XP.")
            priced = haul_xp(json.loads(row["entries"]), bool(campaign["magic_item_xp"]))
            split = split_allocations(roster(conn, campaign_id, self.data), keys, priced["total"])
        magic = f" + {priced['magic_xp']:,} for magic items" if priced["magic_xp"] else ""
        monsters = f" + {priced['monster_xp']:,} for monsters" if priced["monster_xp"] else ""
        reason = (f"Treasure XP: {row['name']} returned to safety. {priced['treasure_xp']:,} XP for "
                  f"treasure{magic}{monsters} = {priced['total']:,} XP, {_ways(split)}" + (f" ({split['leftover']} left over)." if split["leftover"] else "."))
        source = {"kind": "treasure", "haul_id": row["id"], "name": row["name"],
                  "haul_revisions": {row["id"]: row["revision"]},
                  "player_reason": f"Treasure XP: treasure returned to safety, {_ways(split)}.",
                  "treasure_xp": priced["treasure_xp"], "magic_xp": priced["magic_xp"],
                  "total": priced["total"], "shares": split["shares"], "each": split["each"],
                  "leftover": split["leftover"], "participants": split["names"]}
        return AwardsService(self.database, self.data).preview(
            campaign_id, uid, split["allocations"], session_label, reason[:2000], source=source)
