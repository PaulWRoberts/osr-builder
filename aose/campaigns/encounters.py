"""The referee's encounters: monsters picked from the game's catalogue
(``GameData.bestiary``) or typed by name and Hit Dice, each with its own hit
points, and the referee's rolls for them (attacks, damage, saves, morale).

An encounter is the referee's alone: players never see it. Its monsters are
kept as instances (``Goblin 1``, ``Goblin 2``…), each with ``hp`` and
``hp_max``; a catalogue monster keeps its id (and size, for one whose Hit Dice
vary) and reads its numbers from the catalogue each time, so a corrected stat
block reaches encounters already built. Every roll and hit point change goes
to the encounter's log (newest first, the last ``LOG_MAX`` kept).

The party joins as references (``party``: a campaign character, one of its
retainers or one of its animals), never copies: name, hit points, AC, THAC0,
saves and attacks are read from the character on every view, and a hit point
change goes through the referee's HP action (``AwardsService.health_in``), so
it lands on the sheet with a receipt and the player hears of it. ``combat``
holds the round, whose turn it is and each combatant's initiative (monster
``mid`` and party ``pid`` share one namespace).

When the fight is over, the defeated monsters go to the Monster XP page
(``xp_prefill``), which prices and splits their XP as before.
"""
from __future__ import annotations

import json
import time
import uuid

from aose.campaigns.awards import _json, _text
from aose.campaigns.repository import ensure_schema, read_snapshot
from aose.campaigns.service import CampaignError, require_active, require_campaign
from aose.data.games import load_pinned
from aose.engine import checks, death, dice, monster_stats
from aose.engine import encounters as rules
from aose.engine import morale as morale_rules
from aose.engine.items import catalog_item
from aose.models.item import Animal, AnimalArmor
from aose.models.ruleset import RuleSet

VISIBILITIES = ("self", "referee", "public")

NAME_MAX = 120
NOTE_MAX = 2000
MAX_MONSTERS = 100
MAX_ADD = 50
LOG_MAX = 60
MAX_HP = 100_000
MAX_PARTY = 60
MAX_INITIATIVE = 99
PARTY_KINDS = ("character", "retainer", "animal")
SIDES = ("party", "monsters")


def _group_name(monsters):
    """A group checking together: "Goblin ×3", or its labels when mixed."""
    bases = {m.get("base") or m["label"] for m in monsters}
    if len(bases) == 1:
        return f"{bases.pop()} ×{len(monsters)}"
    return ", ".join(m["label"] for m in monsters)


def _sv_label(data, key):
    for save in data.game.saves:
        if save.key == key:
            return save.label
    return key


class EncounterService:
    def __init__(self, database, data):
        self.database = database
        self.data = data
        ensure_schema(database)

    # ── reading ────────────────────────────────────────────────────────────

    @staticmethod
    def _referee(conn, campaign_id, uid):
        return require_active(require_campaign(conn, campaign_id, uid, referee=True))

    @staticmethod
    def _ascending(campaign) -> bool:
        """Does the campaign read AC ascending (Dolmenwood; OSE's option)? Its
        referee then types ACs ascending and reads attack results that way;
        monsters keep their AC descending, as the catalogue prints it."""
        return RuleSet.model_validate_json(campaign["ruleset"]).ac_system == "ascending"

    @staticmethod
    def _row(conn, campaign_id, encounter_id):
        row = conn.execute("SELECT * FROM encounters WHERE id=? AND campaign_id=?",
                           (encounter_id, campaign_id)).fetchone()
        if row is None:
            raise CampaignError(404, "Encounter not found.")
        return row

    def stats(self, monster: dict) -> dict:
        """The numbers of one monster instance, from the catalogue or its Hit
        Dice. A catalogue monster no longer in the pack falls back to its Hit
        Dice, so an old encounter still opens."""
        entry = self.data.bestiary.get(monster.get("monster_id") or "")
        if entry is not None:
            stats = rules.catalogue_stats(entry, monster.get("variant"), self.data)
            if stats.get("morale") is None and monster.get("morale") is not None:
                stats["morale"] = monster["morale"]     # the referee's score for a block printing none
            return {**stats, "entry": entry}
        return {**self._typed(monster), "entry": None}

    def _typed(self, monster):
        """A typed monster: THAC0 and saves from the monster tables, when the
        game has them; its own AC, attack bonus and damage as given."""
        hd = monster.get("hd") or "1"
        base = {"hd": hd, "hp_roll": rules.hit_dice(hd), "ac": monster.get("ac"),
                "thac0": None, "attack_bonus": None, "saves": None, "morale": monster.get("morale")}
        if self.data.monster_attack_matrix:
            attack = rules.table_stats(hd, self.data) if self.data.monster_saves else None
            if attack:
                base.update(thac0=attack["thac0"], attack_bonus=attack["attack_bonus"],
                            saves=attack["saves"])
        if monster.get("attack_bonus") is not None:
            base.update(attack_bonus=monster["attack_bonus"], thac0=19 - monster["attack_bonus"])
        return base

    def _attacks(self, monster, stats):
        """Routines of attacks the referee can roll: the block's, or a typed
        monster's one attack (its damage, when given)."""
        entry = stats["entry"]
        if entry is not None:
            routines = stats.get("routines") or entry.attacks
            return [[a.model_dump(exclude_none=True) for a in routine] for routine in routines]
        return [[{"name": "attack", "count": 1,
                  **({"damage": monster["damage"]} if monster.get("damage") else {})}]]

    def _monster_view(self, monster):
        stats = self.stats(monster)
        entry = stats.pop("entry")
        return {**monster, **{k: v for k, v in stats.items() if k not in ("hp_roll", "routines")},
                "hp_dice": stats.get("hp_roll"), "aac": rules.ascending(stats.get("ac")),
                "attacks": self._attacks(monster, {**stats, "entry": entry}),
                "defeated": monster["hp"] <= 0,
                "morale_passes": monster.get("morale_passes", 0),
                "morale_broken": bool(monster.get("morale_broken")),
                "fights_to_death": morale_rules.never(stats["morale"], monster.get("morale_passes", 0)) is not None
                if stats.get("morale") is not None and stats["morale"] > 2 else False}

    def _block(self, entry):
        """A catalogue stat block as the encounter page shows it."""
        return {"id": entry.id, "name": entry.name, "page": entry.page, "source": entry.source,
                "source_name": self._source_name(entry.source), "description": entry.description,
                "ac_text": entry.ac_text, "hd_text": entry.hd_text, "attacks_text": entry.attacks_text,
                "movement": entry.movement, "saves_text": entry.saves_text, "save_as": entry.save_as,
                "morale": entry.morale, "morale_text": entry.morale_text, "alignment": entry.alignment,
                "xp": entry.xp, "xp_text": entry.xp_text,
                "number_appearing": entry.number_appearing, "treasure_type": entry.treasure_type,
                "abilities": [a.model_dump() for a in entry.abilities]}

    def _source_name(self, source_id):
        source = self.data.sources.get(source_id)
        return source.name if source else source_id

    def _public(self, row, conn=None):
        monsters = json.loads(row["monsters"])
        views = [self._monster_view(m) for m in monsters]
        blocks = {m["monster_id"]: self._block(self.data.bestiary[m["monster_id"]])
                  for m in monsters if m.get("monster_id") in self.data.bestiary}
        party = ([self._party_view(conn, row["campaign_id"], p) for p in _party(row)]
                 if conn is not None else [])
        combat = _combat(row)
        order = [{**c, "from_sheet": c["id"] in combat["from_sheet"]}
                 for c in rules.turn_order(_combatants(views, party), combat["initiative"])]
        return {"id": row["id"], "name": row["name"], "note": row["note"],
                "monsters": views, "blocks": blocks, "log": json.loads(row["log"]),
                "party": party, "order": order, "round": combat["round"], "turn": combat["turn"],
                # Defeated for XP is "slain, outsmarted, captured, scared away,
                # etc." (RB p10, DPB p25): a monster that fled or surrendered
                # on a failed morale check counts.
                "standing": sum(1 for m in views if not _beaten(m)),
                "defeated": sum(1 for m in views if _beaten(m)),
                **_status(row),
                "revision": row["revision"], "created_at": row["created_at"],
                "updated_at": row["updated_at"]}

    def list(self, campaign_id, uid):
        with read_snapshot(self.database) as conn:
            self._referee(conn, campaign_id, uid)
            rows = conn.execute("SELECT * FROM encounters WHERE campaign_id=? "
                                "ORDER BY updated_at DESC,created_at DESC,id", (campaign_id,)).fetchall()
            result = []
            for row in rows:
                monsters = json.loads(row["monsters"])
                result.append({"id": row["id"], "name": row["name"], "note": row["note"],
                               "monsters": len(monsters),
                               "standing": sum(1 for m in monsters if m["hp"] > 0),
                               **_status(row), "updated_at": row["updated_at"]})
            return result

    def get(self, campaign_id, uid, encounter_id):
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            return {**self._public(self._row(conn, campaign_id, encounter_id), conn),
                    "ascending": self._ascending(campaign),
                    "party_options": self._party_options(conn, campaign_id),
                    "individual_initiative": RuleSet.model_validate_json(
                        campaign["ruleset"]).individual_initiative}

    def catalogue(self) -> list[dict]:
        """The catalogue, grouped by source book in the pack's source order,
        each monster with the numbers the picker shows."""
        order = list(self.data.sources)
        groups: dict[str, list] = {}
        for entry in sorted(self.data.bestiary.values(), key=lambda e: e.name.lower()):
            groups.setdefault(entry.source, []).append({
                "id": entry.id, "name": entry.name, "page": entry.page, "family": entry.family,
                "hd": entry.hd_text or entry.hd, "ac": entry.ac, "ac_text": entry.ac_text,
                "aac": rules.ascending(entry.ac), "hp": entry.hp, "xp": entry.xp,
                "attacks": entry.attacks_text, "number_appearing": entry.number_appearing,
                "variants": [{"hd": v.hd, "hp": v.hp, "xp": v.xp} for v in entry.variants]})
        ordered = sorted(groups, key=lambda s: order.index(s) if s in order else len(order))
        return [{"source": s, "name": self._source_name(s), "monsters": groups[s]} for s in ordered]

    # ── writing ────────────────────────────────────────────────────────────

    def _save(self, conn, row, monsters=None, log=None, party=None, combat=None, **fields):
        sets = {"updated_at": int(time.time()), **fields}
        if monsters is not None:
            sets["monsters"] = _json(monsters)
        if party is not None:
            sets["party"] = _json(party)
        if combat is not None:
            sets["combat"] = _json(combat)
        if log is not None:
            sets["log"] = _json(log[:LOG_MAX])
        assignments = ",".join(f"{k}=?" for k in sets)
        conn.execute(f"UPDATE encounters SET {assignments},revision=revision+1 WHERE id=?",
                     (*sets.values(), row["id"]))

    @staticmethod
    def _log(row, text):
        return [{"at": int(time.time()), "text": text[:500]}, *json.loads(row["log"])]

    def create(self, campaign_id, uid, *, name, note=""):
        name = _text(name, "Name", NAME_MAX, True)
        note = _text(note, "Note", NOTE_MAX)
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            now, encounter_id = int(time.time()), uuid.uuid4().hex
            conn.execute("INSERT INTO encounters(id,campaign_id,name,note,monsters,log,revision,"
                         "created_at,updated_at) VALUES (?,?,?,?,'[]','[]',1,?,?)",
                         (encounter_id, campaign_id, name, note, now, now))
            return encounter_id

    def update(self, campaign_id, uid, encounter_id, *, name, note=""):
        name = _text(name, "Name", NAME_MAX, True)
        note = _text(note, "Note", NOTE_MAX)
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            self._save(conn, self._row(conn, campaign_id, encounter_id), name=name, note=note)

    def delete(self, campaign_id, uid, encounter_id):
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            self._row(conn, campaign_id, encounter_id)
            conn.execute("DELETE FROM encounters WHERE id=?", (encounter_id,))

    def _new_monster(self, raw, ascending=False) -> tuple[dict, str, str, int]:
        """One posted monster → ``(instance template, hit point dice, name,
        average hit points)``. A typed AC is read in the campaign's system
        (``ascending``) and kept descending."""
        if raw.get("monster_id"):
            entry = self.data.bestiary.get(str(raw["monster_id"]))
            if entry is None:
                raise CampaignError(400, "That monster is not in the catalogue.")
            variant = None
            if entry.variants:
                variant = _whole(raw.get("variant") or 0, "Size", 0, len(entry.variants) - 1)
            stats = rules.catalogue_stats(entry, variant, self.data)
            template = {"monster_id": entry.id, "variant": variant, "hd": stats["hd"]}
            return template, stats["hp_roll"], entry.name, stats["hp_average"]
        name = _text(raw.get("name", ""), "Monster name", NAME_MAX, True)
        hd = _text(raw.get("hd", ""), "Hit Dice", 40, True)
        try:
            rules.parse_rating(hd)
        except rules.EncounterError as error:
            raise CampaignError(400, str(error)) from None
        template = {"monster_id": None, "variant": None, "name": name, "hd": hd}
        if _given(raw, "ac"):
            template["ac"] = (19 - _whole(raw["ac"], "AC", -1, 39) if ascending
                              else _whole(raw["ac"], "AC", -20, 20))
        if _given(raw, "attack_bonus"):
            template["attack_bonus"] = _whole(raw["attack_bonus"], "Attack bonus", -10, 30)
        if _given(raw, "damage"):
            try:
                template["damage"] = rules.check_amount(str(raw["damage"]))
            except rules.EncounterError as error:
                raise CampaignError(400, str(error)) from None
        if _given(raw, "morale"):
            template["morale"] = _whole(raw["morale"], "Morale", 2, 12)
        whole, adjust = rules.parse_rating(hd)
        average = max(1, int(whole * 4.5 + adjust) if whole else 2)
        return template, rules.hit_dice(hd), name, average

    def add(self, campaign_id, uid, encounter_id, raw: dict):
        """Add ``count`` of one monster, each with its own hit points: rolled
        (in the request's dice tray), the block's average, or ``fixed`` at
        ``hp`` (a monster typed on a referee's table with its hit points)."""
        count = _whole(raw.get("count") or 1, "Number", 1, MAX_ADD)
        mode = raw.get("hp_mode") or "roll"
        if mode not in ("roll", "average", "fixed"):
            raise CampaignError(400, "Choose rolled or average hit points.")
        fixed = _whole(raw.get("hp"), "Hit points", 1, MAX_HP) if mode == "fixed" else None
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            template, hp_dice, name, average = self._new_monster(raw, self._ascending(campaign))
            row = self._row(conn, campaign_id, encounter_id)
            monsters = json.loads(row["monsters"])
            if len(monsters) + count > MAX_MONSTERS:
                raise CampaignError(400, f"An encounter holds at most {MAX_MONSTERS} monsters.")
            taken = {m["label"] for m in monsters}
            number = sum(1 for m in monsters if m.get("base") == name)
            rolled = []
            for _ in range(count):
                number += 1
                while f"{name} {number}" in taken:
                    number += 1
                label = f"{name} {number}"
                if mode == "roll":
                    with dice.labelled(f"{label} hit points"):
                        hp = rules.roll_hp(hp_dice)
                elif mode == "fixed":
                    hp = fixed
                else:
                    hp = average
                rolled.append(hp)
                monsters.append({**template, "mid": uuid.uuid4().hex[:12], "base": name, "label": label,
                                 "hp": hp, "hp_max": hp})
            how = {"roll": f"rolled {hp_dice}", "fixed": "fixed"}.get(mode, "average")
            text = (f"Added {count} × {name} ({how}): {', '.join(map(str, rolled))} hp" if count > 1
                    else f"Added {name} ({how}): {rolled[0]} hp")
            self._save(conn, row, monsters, self._log(row, text))
            return text

    def _find(self, monsters, mid):
        for monster in monsters:
            if monster["mid"] == mid:
                return monster
        raise CampaignError(409, "That monster has left the encounter; reload the page.")

    def remove(self, campaign_id, uid, encounter_id, mid):
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, encounter_id)
            monsters = json.loads(row["monsters"])
            gone = self._find(monsters, mid)
            monsters = [m for m in monsters if m["mid"] != mid]
            self._save(conn, row, monsters, self._log(row, f"Removed {gone['label']}"),
                       combat=_forget(_combat(row), mid, self._public(row, conn)["order"]))

    def hit_points(self, campaign_id, uid, encounter_id, mid, *, action, amount):
        """``damage`` or ``heal`` by ``amount`` (heal stops at its maximum), or
        ``set`` its current hit points. A monster at 0 or less is defeated."""
        action, amount = _hp_change(action, amount)
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, encounter_id)
            monsters = json.loads(row["monsters"])
            monster = self._find(monsters, mid)
            before = _change_hp(monster, action, amount)
            if action == "damage":
                text = f"{monster['label']} takes {amount} damage: {before} → {monster['hp']} hp"
            elif action == "heal":
                text = f"{monster['label']} heals {monster['hp'] - before}: {before} → {monster['hp']} hp"
            else:
                text = f"{monster['label']} set to {amount} hp"
            if before > 0 >= monster["hp"]:
                text += " — defeated"
            self._save(conn, row, monsters, self._log(row, text))

    def hit_points_many(self, campaign_id, uid, encounter_id, mids, *, action, amount) -> str:
        """The same change (``damage``, ``heal`` or ``set``) on each of the
        ticked monsters (``mids``), in one revision and one log line (a
        fireball on the goblins). Returns the log line."""
        action, amount = _hp_change(action, amount)
        mids = list(dict.fromkeys(str(m) for m in mids if str(m).strip()))
        if not mids:
            raise CampaignError(400, "Tick the monsters to change.")
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, encounter_id)
            monsters = json.loads(row["monsters"])
            parts = []
            for mid in mids:
                monster = self._find(monsters, mid)
                before = _change_hp(monster, action, amount)
                part = f"{monster['label']} {before} → {monster['hp']}"
                if before > 0 >= monster["hp"]:
                    part += " defeated"
                parts.append(part)
            verb = {"damage": f"{amount} damage to", "heal": f"Heal {amount}:",
                    "set": f"Set to {amount} hp:"}[action]
            text = f"{verb} {', '.join(parts)}"
            self._save(conn, row, monsters, self._log(row, text))
            return text

    def roll(self, campaign_id, uid, encounter_id, mid, *, kind, routine=0, attack=0,
             save="", target_ac=None, visibility="referee", modifier=0, score="") -> str:
        """Roll for one monster: ``attack``/``damage`` (one attack of a
        routine), ``save``, ``morale`` or ``hp`` (re-roll its hit points).
        The roll goes on the encounter's log and, unless ``visibility`` is
        ``self``, on the campaign's roll log (``referee``: for the referee's
        eyes; ``public``: shown to the whole table). A monster's hit points
        are never shown to the table: an ``hp`` re-roll made for everyone is
        kept for the referee alone. Returns the log line."""
        if visibility not in VISIBILITIES:
            raise CampaignError(400, "Choose who sees the roll.")
        if kind == "hp" and visibility == "public":
            visibility = "referee"
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, encounter_id)
            monsters = json.loads(row["monsters"])
            monster = self._find(monsters, mid)
            stats = self.stats(monster)
            label = monster["label"]
            if kind in ("attack", "damage"):
                routines = self._attacks(monster, stats)
                try:
                    hit = routines[int(routine)][int(attack)]
                except (IndexError, ValueError, TypeError):
                    raise CampaignError(409, "That attack is not on the stat block; reload the page.") from None
                result = self._attack_or_damage(kind, label, hit, stats, target_ac,
                                                self._ascending(campaign))
            elif kind == "save":
                saves = stats.get("saves")
                if not saves or save not in saves:
                    raise CampaignError(400, "Choose a saving throw.")
                name = f"{label}: save vs {_sv_label(self.data, save)}"
                with dice.labelled(name):
                    result = {"label": name, **rules.save_roll(saves[save])}
            elif kind == "morale":
                text, result = self._morale(conn, row, monsters, [monster], modifier, score)
                if result is None:
                    return text
            elif kind == "hp":
                name = f"{label}: hit points"
                with dice.labelled(name):
                    result = {"label": name, **rules.throw(stats["hp_roll"])}
                monster["hp"] = monster["hp_max"] = max(1, result["total"])
            else:
                raise CampaignError(400, "Choose what to roll.")
            if kind != "morale":
                text = dice.describe([result])
                self._save(conn, row, monsters, self._log(row, text))
        if visibility != "self":
            from aose.campaigns.rolls import RollLogService
            RollLogService(self.database).record_referee(
                campaign_id, uid, label, visibility, result)
        return text

    def encounter_roll(self, campaign_id, uid, encounter_id, *, kind, party_on="",
                       monsters_on="", modifier="0", visibility="referee") -> dict:
        """The rolls that open an encounter, side against side: ``surprise``
        (each side's die against its chance, the game's by default; a block's
        "4-in-6" is typed in), ``initiative`` (a die per side, ``modifier`` on
        the monsters' — or, when the campaign plays individual initiative, a
        die for each standing group of monsters, the players rolling their own
        from their sheets) and ``reaction`` (``modifier``: the speaker's CHA).
        Each goes on the encounter's log and, unless ``visibility`` is
        ``self``, on the campaign's roll log, one entry per die. Initiative
        totals also set the combat tracker's values: each side's total on
        everyone on that side (group), or each group's total on its monsters
        (individual; the party's own stay as they are). Returns the totals (``{"party": n, "monsters": n}``, or
        ``{"groups": {group name: n}}`` under individual initiative, or
        ``{"reaction": n}``) with ``summary``."""
        if visibility not in VISIBILITIES:
            raise CampaignError(400, "Choose who sees the roll.")
        game = self.data.game.encounter_rolls
        if game is None:
            raise CampaignError(400, "This game has no encounter rolls.")
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, encounter_id)
            monsters = json.loads(row["monsters"])
            if kind == "surprise":
                party_chance = _whole(party_on or game.surprised_on, "Party chance", 0, game.surprise_die)
                monster_chance = _whole(monsters_on or game.surprised_on, "Monster chance", 0,
                                        game.surprise_die)
                result = rules.surprise_both(game, party_chance, monster_chance)
                logged = [result["party"], result["monsters"]]
                totals = {"party": result["party"]["total"], "monsters": result["monsters"]["total"]}
                text = (f"Surprise: party {result['party']['total']} (on {party_chance}-in-"
                        f"{game.surprise_die}), monsters {result['monsters']['total']} (on "
                        f"{monster_chance}-in-{game.surprise_die}): {result['summary']}")
            elif kind == "initiative":
                bonus = _whole(modifier or 0, "Monster modifier", -10, 10)
                ruleset = RuleSet.model_validate_json(campaign["ruleset"])
                if ruleset.individual_initiative:
                    groups = list(dict.fromkeys(m["base"] for m in monsters
                                               if m["hp"] > 0 and not m.get("morale_broken")))
                    if not groups:
                        raise CampaignError(400, "No monster is standing to roll initiative for.")
                    result = rules.initiative_groups(game, groups, bonus)
                    logged = result["groups"]
                    totals = {"groups": {g["label"].removesuffix(" initiative"): g["total"]
                                         for g in logged}}
                    text = f"Initiative (individual): {result['summary']}"
                else:
                    result = rules.initiative_both(game, bonus)
                    logged = [result["party"], result["monsters"]]
                    totals = {"party": result["party"]["total"], "monsters": result["monsters"]["total"]}
                    text = (f"Initiative: party {totals['party']}, monsters {totals['monsters']}: "
                            f"{result['summary']}")
            elif kind == "reaction":
                bonus = _whole(modifier or 0, "Reaction modifier", -10, 10)
                result = rules.reaction(game, bonus)
                logged = [result]
                totals = {"reaction": result["total"]}
                text = f"Reaction: {result['total']} ({result['notation']}): {result['outcome']}"
            else:
                raise CampaignError(400, "Choose what to roll.")
            combat = None
            if kind == "initiative":
                # The rolled totals go straight into the combat tracker's turn order.
                combat = self._apply_initiative(conn, row, _initiative_values(
                    monsters, _party(row), totals))
            self._save(conn, row, monsters, self._log(row, text), combat=combat)
        if visibility != "self":
            from aose.campaigns.rolls import RollLogService
            log = RollLogService(self.database)
            for entry in logged:
                log.record_referee(campaign_id, uid, row["name"], visibility, entry)
        return {**totals, "summary": text}
    def morale(self, campaign_id, uid, encounter_id, mids, *, modifier=0, score="",
               visibility="referee") -> str:
        """One morale check for a group of monsters (``mids``): 2d6 against
        the lowest score among those that still check (``morale.py``). Each
        records the result: a pass counts towards fighting to the death, a
        failure breaks it (fled or surrendered). Returns the log line."""
        if visibility not in VISIBILITIES:
            raise CampaignError(400, "Choose who sees the roll.")
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, encounter_id)
            monsters = json.loads(row["monsters"])
            chosen = [self._find(monsters, mid) for mid in dict.fromkeys(mids)]
            text, result = self._morale(conn, row, monsters, chosen, modifier, score)
        if result is not None and visibility != "self":
            from aose.campaigns.rolls import RollLogService
            subject = result["label"].removesuffix(": morale")
            RollLogService(self.database).record_referee(
                campaign_id, uid, subject, visibility, result)
        return text

    def rally(self, campaign_id, uid, encounter_id, mid) -> str:
        """A broken monster rejoins the fight (the referee's call): no longer
        fled, its passed checks back to none."""
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, encounter_id)
            monsters = json.loads(row["monsters"])
            monster = self._find(monsters, mid)
            if not monster.get("morale_broken"):
                raise CampaignError(400, f"{monster['label']} has not fled.")
            monster.pop("morale_broken", None)
            monster.pop("morale_passes", None)
            text = f"{monster['label']} rallies"
            self._save(conn, row, monsters, self._log(row, text))
        return text

    def _morale(self, conn, row, monsters, chosen, modifier, score):
        """Check morale for ``chosen`` (one or a group) and save the result
        on each. ``score`` (2–12) is given to any that has none (a typed
        monster added without one, or a block that prints none). Returns the
        log line and the roll (None when no dice were rolled)."""
        modifier = _whole(modifier or 0, "Modifier", -morale_rules.MAX_MODIFIER,
                          morale_rules.MAX_MODIFIER)
        standing = [m for m in chosen if m["hp"] > 0 and not m.get("morale_broken")]
        if not standing:
            raise CampaignError(400, "Choose a monster that is still standing and fighting.")
        scores = {}
        for m in standing:
            value = self.stats(m).get("morale")
            if value is None:
                if not str(score or "").strip():
                    raise CampaignError(400, f"{m['label']} has no morale score: give one.")
                value = m["morale"] = _whole(score, "Morale", 2, 12)
            scores[m["mid"]] = value
        name = standing[0]["label"] if len(standing) == 1 else _group_name(standing)
        lines = []
        rollers = []
        for m in standing:
            why = morale_rules.never(scores[m["mid"]], m.get("morale_passes", 0))
            if why == "never fights":
                m["morale_broken"] = True
                lines.append(f"{m['label']} {why}")
            elif why is not None:
                lines.append(f"{m['label']} {why}")
            else:
                rollers.append(m)
        result = None
        if rollers:
            group = morale_rules.group_score([scores[m["mid"]] for m in rollers])
            title = f"{_group_name(rollers) if len(rollers) > 1 else rollers[0]['label']}: morale"
            with dice.labelled(title):
                check = morale_rules.morale_check(group, modifier, label=title)
            outcome = f"{'holds' if check.success else 'flees or surrenders'} (ML {group})"
            result = {"label": title, "notation": check.notation, "dice": check.dice,
                      "total": check.total, "outcome": outcome, "morale": group,
                      "holds": check.success}
            for m in rollers:
                if check.success:
                    m["morale_passes"] = morale_rules.after_check(m.get("morale_passes", 0), True)
                    if morale_rules.never(scores[m["mid"]], m["morale_passes"]):
                        outcome_note = f"{m['label']} will fight to the death"
                        if len(rollers) == 1:
                            result["outcome"] += "; now fights to the death"
                        else:
                            lines.append(outcome_note)
                else:
                    m["morale_broken"] = True
            lines.insert(0, dice.describe([result]))
        text = "; ".join(lines) if lines else f"{name}: morale"
        self._save(conn, row, monsters, self._log(row, text))
        if result is None:
            dice.notice(text)
        return text, result

    @staticmethod
    def _attack_or_damage(kind, label, hit, stats, target_ac, ascending=False):
        name = hit["name"]
        if kind == "damage":
            if not hit.get("damage"):
                raise CampaignError(400, f"{label}'s {name} has no damage dice to roll.")
            title = f"{label}: {name} damage"
            effect = hit.get("effect")
            with dice.labelled(title):
                # at least 1 on a hit (PB p239)
                # an effect is something more ("+ poison"), the other use of
                # the attack ("or snare") or a part of the damage ("of which
                # 1d10 is heat")
                words = (effect if effect.startswith(("or ", "of ")) else f"+ {effect}") if effect else ""
                return {"label": title, **rules.throw(
                    hit["damage"], minimum=1, outcome=(lambda total: words) if words else None)}
        if stats.get("thac0") is None:
            raise CampaignError(400, f"{label} has no THAC0 or attack bonus to roll with.")
        if str(target_ac or "").strip():
            target_ac = (_whole(target_ac, "Target AC", -1, 39) if ascending
                         else _whole(target_ac, "Target AC", -20, 20))
        else:
            target_ac = None
        title = f"{label}: {name} attack"
        with dice.labelled(title):
            return {"label": title, **rules.attack_roll(stats["thac0"], target_ac=target_ac,
                                                        ascending=ascending)}

    # ── the party ──────────────────────────────────────────────────────────

    @staticmethod
    def _assignments(conn, campaign_id, assignment_id=None):
        """The campaign's characters whose owners are still members."""
        sql = ("SELECT a.id AS assignment_id,c.id AS character_id,c.spec,c.revision FROM assignments a "
               "JOIN characters c ON c.id=a.character_id "
               "JOIN members m ON m.campaign_id=a.campaign_id AND m.uid=c.owner_uid "
               "WHERE a.campaign_id=?")
        if assignment_id is not None:
            return conn.execute(sql + " AND a.id=?", (campaign_id, assignment_id)).fetchone()
        return conn.execute(sql + " ORDER BY a.rowid", (campaign_id,)).fetchall()

    def _animal_stats(self, animal):
        """An animal's (or bonded companion's) stat block, or None when its
        catalogue entry is gone or isn't an animal."""
        catalog = catalog_item(animal, self.data)
        return catalog if isinstance(catalog, Animal) else None

    def _party_options(self, conn, campaign_id) -> list[dict]:
        """Who the referee can bring in: each character, its retainers and
        its animals, with whether they're down (dead or dying)."""
        options = []
        for row in self._assignments(conn, campaign_id):
            spec = load_pinned(row["spec"], self.data)
            aid = row["assignment_id"]
            options.append({
                "key": f"character:{aid}", "name": spec.name, "down": death.is_down(spec, self.data),
                "retainers": [{"key": f"retainer:{aid}:{r.id}", "name": r.spec.name,
                               "down": death.is_down(r.spec, self.data)} for r in spec.retainers],
                "animals": [{"key": f"animal:{aid}:{a.instance_id}",
                             "name": a.name or stats.name, "bonded": a.bond is not None,
                             "down": stats.hp - a.hp_damage <= 0}
                            for a in spec.animals if (stats := self._animal_stats(a)) is not None]})
        return options

    def _party_view(self, conn, campaign_id, entry) -> dict:
        """One party combatant as the tracker shows it, read from the
        character now; ``gone`` when it has left the campaign."""
        base = {"pid": entry["pid"], "kind": entry["kind"], "assignment_id": entry["assignment_id"],
                "ref": entry.get("ref"), "name": entry.get("name", ""), "gone": True, "down": True,
                "operation_id": uuid.uuid4().hex}
        row = self._assignments(conn, campaign_id, entry["assignment_id"])
        if row is None:
            return base
        spec = load_pinned(row["spec"], self.data)
        found = self._party_subject(spec, entry)
        if found is None:
            return base
        owner = spec.name
        if entry["kind"] == "animal":
            if self._animal_stats(found) is None:
                return base
            return {**base, **self._animal_view(spec, found), "owner": owner, "gone": False}
        from aose.sheet.view import build_sheet
        sheet = build_sheet(found, self.data, retainer=entry["kind"] == "retainer", reveal=True)
        view = {**base, "gone": False, "name": sheet.name, "hp": sheet.current_hp, "hp_max": sheet.max_hp,
                "death_state": sheet.death_state, "down": death.is_down(found, self.data),
                "ac": sheet.ac_descending, "aac": sheet.ac_ascending, "thac0": sheet.thac0,
                "saves": [{"key": s.name, "label": s.label, "value": s.modified} for s in sheet.saves],
                "attacks": [{"key": str(i), "weapon": a.weapon_id, "name": a.name, "damage": a.damage,
                             "thac0": a.to_hit_thac0, "bonus": a.to_hit_ascending}
                            for i, a in enumerate(sheet.attacks)]}
        if entry["kind"] == "retainer":
            retainer = next(r for r in spec.retainers if r.id == entry["ref"])
            view.update(owner=owner, loyalty=retainer.loyalty)
        return view

    def _animal_view(self, spec, animal) -> dict:
        stats = self._animal_stats(animal)
        ac = stats.ac
        if animal.armor_id and isinstance(self.data.items.get(animal.armor_id), AnimalArmor):
            ac = self.data.items[animal.armor_id].ac_for(stats.ac)
        attack = self._animal_attack(stats)
        saves = (dict(stats.saves) if stats.saves is not None
                 else monster_stats.saves_for_hd(stats.save_as_hd, self.data))
        hp = max(0, stats.hp - animal.hp_damage)
        return {"name": animal.name or stats.name, "species": stats.name, "hp": hp, "hp_max": stats.hp,
                "down": hp <= 0, "death_state": "alive" if hp > 0 else "dead",
                "ac": ac, "aac": rules.ascending(ac), "thac0": attack.thac0, "morale": stats.morale,
                "saves": [{"key": sv.key, "label": sv.label, "value": saves[sv.key]}
                          for sv in self.data.game.saves if sv.key in saves],
                "attacks": [{"key": str(i), "name": a.name, "damage": a.damage, "count": a.count,
                             "thac0": attack.thac0, "bonus": attack.attack_bonus}
                            for i, a in enumerate(stats.attacks)]}

    def _animal_attack(self, stats):
        if stats.attack_bonus is not None:
            return monster_stats.AttackStats(thac0=19 - stats.attack_bonus, attack_bonus=stats.attack_bonus)
        return monster_stats.attack_for_hd(stats.hd, self.data)

    @staticmethod
    def _party_subject(spec, entry):
        """The character, retainer spec or animal instance an entry names."""
        if entry["kind"] == "character":
            return spec
        if entry["kind"] == "retainer":
            return next((r.spec for r in spec.retainers if r.id == entry.get("ref")), None)
        return next((a for a in spec.animals if a.instance_id == entry.get("ref")), None)

    def add_party(self, campaign_id, uid, encounter_id, members: list[str], whole=False):
        """Bring party members in by key (``character:<aid>``,
        ``retainer:<aid>:<id>``, ``animal:<aid>:<id>``); ``whole`` brings every
        character, retainer and bonded companion that isn't down. Anyone
        already in is skipped."""
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, encounter_id)
            options = self._party_options(conn, campaign_id)
            names = {}
            for o in options:
                names[o["key"]] = o
                for sub in (*o["retainers"], *o["animals"]):
                    names[sub["key"]] = sub
            keys = list(dict.fromkeys(str(m) for m in members if str(m).strip()))
            if whole:
                keys += [k for o in options if not o["down"] for k in (
                    o["key"], *(r["key"] for r in o["retainers"] if not r["down"]),
                    *(a["key"] for a in o["animals"] if a["bonded"] and not a["down"]))]
            party = _party(row)
            present = {_key(p) for p in party}
            added = []
            for key in dict.fromkeys(keys):
                if key not in names:
                    raise CampaignError(409, "That character is no longer in the campaign; reload the page.")
                if key in present:
                    continue
                kind, aid, *ref = key.split(":")
                party.append({"pid": uuid.uuid4().hex[:12], "kind": kind, "assignment_id": aid,
                              "ref": ref[0] if ref else None, "name": names[key]["name"]})
                present.add(key)
                added.append(names[key]["name"])
            if len(party) > MAX_PARTY:
                raise CampaignError(400, f"An encounter holds at most {MAX_PARTY} party members.")
            if not added:
                raise CampaignError(400, "Everyone chosen is already in the encounter."
                                    if keys else "Choose who joins the encounter.")
            self._save(conn, row, party=party, log=self._log(row, "Joined: " + ", ".join(added)))

    def _find_party(self, row, pid):
        for entry in _party(row):
            if entry["pid"] == pid:
                return entry
        raise CampaignError(409, "That party member has left the encounter; reload the page.")

    def remove_party(self, campaign_id, uid, encounter_id, pid):
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, encounter_id)
            gone = self._find_party(row, pid)
            party = [p for p in _party(row) if p["pid"] != pid]
            self._save(conn, row, party=party, combat=_forget(_combat(row), pid, self._public(row, conn)["order"]),
                       log=self._log(row, f"Left: {gone.get('name') or 'party member'}"))

    def _live(self, conn, campaign_id, entry):
        """``(assignment row, character spec, subject)`` for an entry, or 409."""
        row = self._assignments(conn, campaign_id, entry["assignment_id"])
        spec = load_pinned(row["spec"], self.data) if row is not None else None
        subject = self._party_subject(spec, entry) if spec is not None else None
        if entry["kind"] == "animal" and subject is not None and self._animal_stats(subject) is None:
            subject = None
        if subject is None:
            raise CampaignError(409, f"{entry.get('name') or 'That party member'} is no longer "
                                "in the campaign; remove them from the encounter.")
        return row, spec, subject

    def party_hit_points(self, campaign_id, uid, encounter_id, pid, *, action, amount, operation_id=""):
        """Damage, heal or set a party member's hit points on their sheet,
        through the referee's HP action (a receipt; the player is told).
        ``operation_id`` comes with the page, so a double submit lands once."""
        action, amount = _hp_change(action, amount, minimum_set=0)
        from aose.campaigns.awards import AwardsService
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, encounter_id)
            entry = self._find_party(row, pid)
            self._live(conn, campaign_id, entry)
            operation_id = str(operation_id or "").strip() or uuid.uuid4().hex
            if conn.execute("SELECT 1 FROM operations WHERE id=?", (operation_id,)).fetchone():
                return                      # already applied (a double submit)
            before = self._party_view(conn, campaign_id, entry)
            target = None if entry["kind"] == "character" else (entry["kind"], entry["ref"])
            AwardsService(self.database, self.data).health_in(
                conn, campaign_id, uid, entry["assignment_id"], action, amount,
                operation_id, target=target)
            after = self._party_view(conn, campaign_id, entry)
            name = after["name"]
            verb = {"damage": f"takes {amount} damage", "heal": "heals",
                    "set": f"set to {after['hp']} hp"}[action]
            if action == "heal":
                verb = f"heals {after['hp'] - before['hp']}"
            text = f"{name} {verb}: {before['hp']} → {after['hp']} hp"
            if after["down"] and not before["down"]:
                text += f" — {after['death_state']}"
            self._save(conn, row, log=self._log(row, text))

    def party_roll(self, campaign_id, uid, encounter_id, pid, *, kind, key="", weapon="",
                   target_ac=None, visibility="referee") -> str:
        """Roll for a party member: ``attack``/``damage`` with an attack row
        (the sheet's, every modifier counted; an animal's from its stat block)
        or ``save``. Logged like a monster roll. The dead roll nothing, and
        the down (unconscious) only saves."""
        if visibility not in VISIBILITIES:
            raise CampaignError(400, "Choose who sees the roll.")
        if kind not in ("attack", "damage", "save"):
            raise CampaignError(400, "Choose what to roll.")
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            ascending = self._ascending(campaign)
            row = self._row(conn, campaign_id, encounter_id)
            entry = self._find_party(row, pid)
            _, spec, subject = self._live(conn, campaign_id, entry)
            if entry["kind"] == "animal":
                stats = self._animal_stats(subject)
                dead = down = stats.hp - subject.hp_damage <= 0
            else:
                dead, down = death.is_dead(subject, self.data), death.is_down(subject, self.data)
            if dead or (down and kind != "save"):
                raise CampaignError(400, f"{subject.name or 'That party member'} is "
                                    f"{'dead' if dead else 'down'}.")
            if entry["kind"] == "animal":
                result = self._animal_roll(subject, kind, key, target_ac, ascending)
                name = subject.name or self._animal_stats(subject).name
            else:
                name = subject.name
                result = self._character_roll(subject, entry["kind"] == "retainer", kind, key,
                                              weapon, target_ac, ascending)
            text = dice.describe([result])
            self._save(conn, row, log=self._log(row, text))
        if visibility != "self":
            from aose.campaigns.rolls import RollLogService
            RollLogService(self.database).record_referee(campaign_id, uid, name, visibility, result)
        return text

    def _character_roll(self, subject, retainer, kind, key, weapon, target_ac, ascending):
        from aose.sheet.rolls import sheet_roll
        from aose.sheet.view import build_sheet
        sheet = build_sheet(subject, self.data, retainer=retainer, reveal=True)
        if kind == "save":
            if not any(s.name == key for s in sheet.saves):
                raise CampaignError(400, "Choose a saving throw.")
        try:
            check = sheet_roll(kind, key, sheet, self.data, 0, "", weapon)
        except checks.CheckError as error:
            raise CampaignError(400, str(error)) from None
        result = {"label": f"{subject.name}: {check.label}", "notation": check.notation,
                  "dice": list(check.dice), "total": check.total, "outcome": check.outcome}
        if kind == "attack" and check.success is None:
            result["outcome"] = _against(check.outcome, check.extra.get("hit_ac"),
                                         _target(target_ac, ascending), ascending)
        return result

    def _animal_roll(self, animal, kind, key, target_ac, ascending):
        stats = self._animal_stats(animal)
        label = animal.name or stats.name
        if kind == "save":
            saves = (dict(stats.saves) if stats.saves is not None
                     else monster_stats.saves_for_hd(stats.save_as_hd, self.data))
            if key not in saves:
                raise CampaignError(400, "Choose a saving throw.")
            title = f"{label}: save vs {_sv_label(self.data, key)}"
            with dice.labelled(title):
                return {"label": title, **rules.save_roll(saves[key])}
        try:
            hit = stats.attacks[int(key)]
        except (IndexError, ValueError, TypeError):
            raise CampaignError(409, "That attack is not on the stat block; reload the page.") from None
        stats_view = {"thac0": self._animal_attack(stats).thac0}
        return self._attack_or_damage(kind, label, {"name": hit.name, "damage": hit.damage},
                                      stats_view, target_ac, ascending)

    # ── turn order ─────────────────────────────────────────────────────────

    def set_initiative(self, campaign_id, uid, encounter_id, values: dict, text: str = "",
                       revision=None):
        """Set (an int) or clear (None) the initiative of combatants by id
        (monster ``mid``, party ``pid``); unknown ids are refused. ``text``
        goes on the log. The plug for initiative rolls. ``revision`` (the
        page's): 409 when the encounter has changed since."""
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, encounter_id)
            _fresh(row, revision)
            combat = self._apply_initiative(conn, row, values)
            self._save(conn, row, combat=combat, log=self._log(row, text) if text else None)

    def _apply_initiative(self, conn, row, values: dict, from_sheet=False) -> dict:
        """The encounter's ``combat`` with ``values`` (id: int or None) set,
        not yet saved; see :meth:`set_initiative`. ``from_sheet``: the values
        are players' own rolls (marked, until the referee sets them)."""
        ids = {m["mid"] for m in json.loads(row["monsters"])} | {p["pid"] for p in _party(row)}
        combat = _combat(row)
        for cid, value in values.items():
            if cid not in ids:
                raise CampaignError(409, "A combatant has left the encounter; reload the page.")
            if value is None:
                combat["initiative"].pop(cid, None)
            else:
                combat["initiative"][cid] = _whole(value, "Initiative", -MAX_INITIATIVE, MAX_INITIATIVE)
        if not from_sheet:
            # the referee's own values stand over a player's sheet roll
            combat["from_sheet"] = [c for c in combat["from_sheet"] if c not in values]
        else:
            combat["from_sheet"] = list(dict.fromkeys([*combat["from_sheet"], *values]))
        if combat["round"] and not combat["acted"]:
            # Nobody has acted this round yet: the turn goes to whoever
            # now comes first.
            view = self._public(row, conn)
            order = rules.turn_order(_combatants(view["monsters"], view["party"]), combat["initiative"])
            combat["turn"] = rules.next_turn(order, None)[0]
        return combat

    def sheet_initiative(self, campaign_id, character_id, total, *, side=False, name=""):
        """A player's initiative, rolled on their own sheet, reaches the
        running encounter they are in (the latest one with a round under way
        or initiative being set): their own value under individual
        initiative, or the party side's under group initiative (``side``; one
        player rolls for the party, DPB p164). Marked ``from_sheet`` until the
        referee sets it. The caller has checked the roller owns the character
        in this campaign. Returns the encounter id, or None when none applies."""
        with self.database.transaction() as conn:
            aids = {r["id"] for r in conn.execute(
                "SELECT id FROM assignments WHERE campaign_id=? AND character_id=?",
                (campaign_id, character_id)).fetchall()}
            if not aids:
                return None
            rows = conn.execute("SELECT * FROM encounters WHERE campaign_id=? "
                                "ORDER BY updated_at DESC,created_at DESC,id", (campaign_id,)).fetchall()
            from aose.campaigns.sessions import encounter_status  # sessions reads encounters
            for row in rows:
                if encounter_status(row) == "ended":  # a finished fight takes no more rolls
                    continue
                party, combat = _party(row), _combat(row)
                mine = [p for p in party if p["kind"] == "character" and p["assignment_id"] in aids]
                if not mine or not (combat["round"] or combat["initiative"]):
                    continue
                ids = [p["pid"] for p in party] if side else [p["pid"] for p in mine]
                total = _whole(total, "Initiative", -MAX_INITIATIVE, MAX_INITIATIVE)
                combat = self._apply_initiative(conn, row, dict.fromkeys(ids, total), from_sheet=True)
                who = name or mine[0].get("name") or "A player"
                text = (f"Party initiative {total} (rolled on {who}'s sheet)" if side
                        else f"{who} rolled initiative {total} on the sheet")
                self._save(conn, row, combat=combat, log=self._log(row, text))
                return row["id"]
        return None

    @staticmethod
    def side_ids(encounter: dict, side: str) -> list[str]:
        """The combatant ids of a side (``party`` or ``monsters``) of an
        encounter as :meth:`get` returns it."""
        if side not in SIDES:
            raise CampaignError(400, "Choose the party or the monsters.")
        return [c["id"] for c in encounter["order"] if c["side"] == side]

    def initiative_form(self, campaign_id, uid, encounter_id, form: dict, revision=None):
        """The tracker's initiative form: ``side_party`` / ``side_monsters``
        set a whole side (group initiative); otherwise ``init_<id>`` sets one
        combatant (blank clears)."""
        encounter = self.get(campaign_id, uid, encounter_id)
        values, words = {}, []
        for side in SIDES:
            side_value = str(form.get(f"side_{side}", "")).strip()
            for cid in self.side_ids(encounter, side):
                own = str(form.get(f"init_{cid}", "")).strip()
                current = next((c["initiative"] for c in encounter["order"] if c["id"] == cid), None)
                if side_value:
                    values[cid] = side_value
                elif f"init_{cid}" in form and own != ("" if current is None else str(current)):
                    # a row left as it stood keeps its value (and a sheet roll its mark)
                    values[cid] = own or None
            if side_value:
                words.append(f"{'Party' if side == 'party' else 'Monsters'} {side_value}")
        self.set_initiative(campaign_id, uid, encounter_id, values,
                            "Initiative: " + ", ".join(words) if words else "Initiative set",
                            revision=revision)

    def turn(self, campaign_id, uid, encounter_id, action, revision=None):
        """``start`` (round 1, first in order), ``next`` (the next combatant
        not down; past the last a new round begins), ``round`` (a new round:
        each side rolls initiative at the start of each round, PB p238, so
        values clear) or ``end``. ``revision`` (the page's): 409 when the
        encounter has changed since, so a double-clicked Next turn moves once."""
        if action not in ("start", "next", "round", "end"):
            raise CampaignError(400, "Choose start, next, new round or end.")
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._row(conn, campaign_id, encounter_id)
            _fresh(row, revision)
            view = self._public(row, conn)
            combat = _combat(row)
            order = view["order"]
            if action == "end":
                combat = {"round": 0, "turn": None, "initiative": {}, "acted": False}
                self._save(conn, row, combat=combat, log=self._log(row, "Combat ended"))
                return
            if action == "round" or (action == "next" and combat["round"]
                                     and rules.next_turn(order, combat["turn"])[1]):
                self._new_round(conn, row, combat, view)
                return
            if action == "start" or not combat["round"]:
                from aose.campaigns.sessions import mark_running  # sessions reads encounters
                mark_running(conn, campaign_id, encounter_id)
                combat.update(round=1, turn=rules.next_turn(order, None)[0], acted=False)
                prefix = "Round 1: "
            else:
                combat.update(turn=rules.next_turn(order, combat["turn"])[0], acted=True)
                prefix = ""
            name = _name_of(view, combat["turn"])
            text = f"{prefix}{name}'s turn" if name else prefix.rstrip(": ") or None
            self._save(conn, row, combat=combat, log=self._log(row, text) if text else None)

    def _new_round(self, conn, row, combat, view):
        """Initiative is rolled again each round: the values clear and the
        turn goes to the first combatant standing, in list order."""
        order = rules.turn_order(_combatants(view["monsters"], view["party"]), {})
        combat = {"round": combat["round"] + 1, "turn": rules.next_turn(order, None)[0],
                  "initiative": {}, "acted": False}
        self._save(conn, row, combat=combat,
                   log=self._log(row, f"Round {combat['round']}: initiative cleared, roll again"))

    # ── XP ─────────────────────────────────────────────────────────────────

    def xp_prefill(self, campaign_id, uid, encounter_id) -> dict:
        """The Monster XP page's rows for this encounter: its defeated
        monsters, slain or fled/surrendered on morale (all of them, if none
        is beaten yet; RB p10, DPB p25), counted by name and Hit Dice, with a
        catalogue monster's printed XP."""
        encounter = self.get(campaign_id, uid, encounter_id)
        monsters = [m for m in encounter["monsters"] if _beaten(m)] or encounter["monsters"]
        rows: dict[tuple, dict] = {}
        by_hd = self.data.game.xp_awards.monster_table
        for m in monsters:
            name = m["base"]
            key = (name, m["hd"])
            row = rows.setdefault(key, {"name": name, "hd": m["hd"], "count": 0})
            row["count"] += 1
            if not by_hd and m.get("monster_id") and m.get("xp") is not None:
                # The block's printed XP, for a game whose referee types each
                # foe's XP (Dolmenwood) rather than pricing it by Hit Dice.
                row["xp"] = m["xp"]
        return {"id": encounter["id"], "name": encounter["name"], "monsters": list(rows.values()),
                "participants": self._xp_participants(campaign_id, encounter["party"])}

    def _xp_participants(self, campaign_id, party) -> list[str]:
        """The Monster XP keys of the encounter's party still standing:
        characters ``a:<assignment>``, retainers ``r:<assignment>:<id>``
        (those who earn XP); animals never share XP."""
        from aose.campaigns.treasure_xp import _earns_xp
        keys = []
        with read_snapshot(self.database) as conn:
            for p in party:
                if p["gone"] or p["down"] or p["kind"] == "animal":
                    continue
                if p["kind"] == "character":
                    keys.append(f"a:{p['assignment_id']}")
                    continue
                row = self._assignments(conn, campaign_id, p["assignment_id"])
                spec = load_pinned(row["spec"], self.data) if row is not None else None
                retainer = next((r for r in spec.retainers if r.id == p["ref"]), None) if spec else None
                if retainer is not None and _earns_xp(retainer.spec, self.data):
                    keys.append(f"r:{p['assignment_id']}:{p['ref']}")
        return keys


QUICK_HP_HELP = "Type -6 to damage, +3 to heal, =10 to set, or a number for damage."


def quick_hp(change: str) -> tuple[str, str]:
    """The quick hit point field (``"-6"`` damage, ``"+3"`` heal, ``"=10"``
    set, a bare number damage) → ``(action, amount)`` for the damage, heal
    and set handling. Blank or unreadable is refused."""
    text = "".join(str(change or "").split())
    if not text:
        raise CampaignError(400, QUICK_HP_HELP)
    signs = {"-": "damage", "+": "heal", "=": "set"}
    action = signs.get(text[0], "damage")
    amount = text[1:] if text[0] in signs else text
    if not amount.removeprefix("-" if action == "set" else "").isdigit():
        raise CampaignError(400, QUICK_HP_HELP)
    return action, amount


def _hp_change(action, amount, minimum_set=-MAX_HP) -> tuple[str, int]:
    """A checked ``(action, amount)``: damage and heal from 0, set from
    ``minimum_set`` (a monster may be set below 0; a party member not)."""
    if action not in ("damage", "heal", "set"):
        raise CampaignError(400, "Choose damage, heal or set.")
    return action, _whole(amount, "Hit points", minimum_set if action == "set" else 0, MAX_HP)


def _change_hp(monster: dict, action: str, amount: int) -> int:
    """Apply a checked change to a monster instance; returns its hit points
    before. Heal stops at its maximum; set raises the maximum if need be."""
    before = monster["hp"]
    if action == "damage":
        monster["hp"] = before - amount
    elif action == "heal":
        monster["hp"] = min(monster["hp_max"], before + amount)
    else:
        monster["hp"] = amount
        monster["hp_max"] = max(monster["hp_max"], amount)
    return before


def _status(row) -> dict:
    """The encounter's status (planned, running, ended) and how it ended
    (aose/campaigns/sessions.py End fight)."""
    from aose.campaigns.sessions import encounter_status  # sessions reads encounters
    keys = row.keys()
    outcome = json.loads(row["outcome"] or "{}") if "outcome" in keys else {}
    return {"status": encounter_status(row), "outcome": outcome}


def _beaten(view) -> bool:
    """A monster view out of the fight for XP: slain, or fled or surrendered."""
    return view["defeated"] or view.get("morale_broken", False)


def _whole(value, label, minimum, maximum):
    """A whole number from a form field or JSON ("-2", "+3", 4)."""
    text = str(value if value is not None else "").strip()
    try:
        number = int(text.lstrip("+") if text.startswith("+") else text)
    except ValueError:
        raise CampaignError(400, f"{label} must be a whole number.") from None
    if not minimum <= number <= maximum:
        raise CampaignError(400, f"{label} must be from {minimum} to {maximum}.")
    return number


def _given(raw, key):
    return str(raw.get(key) if raw.get(key) is not None else "").strip() != ""


def _party(row) -> list[dict]:
    return json.loads(row["party"] if "party" in row.keys() else "[]")


def _combat(row) -> dict:
    raw = json.loads(row["combat"] if "combat" in row.keys() else "{}") or {}
    return {"round": raw.get("round", 0), "turn": raw.get("turn"),
            "initiative": dict(raw.get("initiative") or {}), "acted": bool(raw.get("acted")),
            # combatants whose initiative came from their own sheet's roll
            "from_sheet": [c for c in raw.get("from_sheet") or [] if c in (raw.get("initiative") or {})]}


def _forget(combat: dict, cid: str, order: list[dict]) -> dict:
    """A combatant left: drop its initiative; if it was its turn, the turn
    passes to whoever came next (``order`` from before it left), or, when it
    was the last in the round, a new round begins."""
    combat["initiative"].pop(cid, None)
    combat["from_sheet"] = [c for c in combat.get("from_sheet", []) if c != cid]
    if combat["turn"] == cid:
        rest = [c for c in order if c["id"] != cid]
        following, wrapped = rules.next_turn(order, cid)
        if wrapped and combat["round"]:
            # It was the last to act: a new round begins, as after Next turn
            # (initiative is rolled again each round).
            fresh = rules.turn_order(rest, {})
            combat.update(round=combat["round"] + 1, initiative={}, acted=False, from_sheet=[],
                          turn=rules.next_turn(fresh, None)[0])
        else:
            combat["turn"] = following if following != cid else rules.next_turn(rest, None)[0]
    return combat


def _fresh(row, revision):
    """409 when the page's ``revision`` (None or blank: not given) is stale."""
    if revision is None or str(revision).strip() == "":
        return
    try:
        stale = int(revision) != row["revision"]
    except ValueError:
        raise CampaignError(400, "Revision must be a whole number.") from None
    if stale:
        raise CampaignError(409, "The encounter has changed since you opened it; reload the page.")


def _initiative_values(monsters: list[dict], party: list[dict], totals: dict) -> dict:
    """Tracker initiative from :meth:`EncounterService.encounter_roll`'s totals:
    a side's total on each of its combatants, or (individual initiative,
    ``groups``) each monster group's total on its standing monsters."""
    if "groups" in totals:
        return {m["mid"]: totals["groups"][m["base"]] for m in monsters
                if m["hp"] > 0 and not m.get("morale_broken") and m["base"] in totals["groups"]}
    return ({p["pid"]: totals["party"] for p in party}
            | {m["mid"]: totals["monsters"] for m in monsters})


def _key(entry) -> str:
    return ":".join(x for x in (entry["kind"], entry["assignment_id"], entry.get("ref")) if x)


def _combatants(monsters: list[dict], party: list[dict]) -> list[dict]:
    """Every combatant for the turn order: the party first, then monsters
    (one that fled or surrendered on a failed morale check is down until it
    rallies)."""
    return ([{"id": p["pid"], "side": "party", "name": p["name"], "down": p["down"],
              "hp": p.get("hp"), "hp_max": p.get("hp_max"), "fled": False} for p in party]
            + [{"id": m["mid"], "side": "monsters", "name": m["label"],
                "down": m["defeated"] or m["morale_broken"], "hp": m["hp"], "hp_max": m["hp_max"],
                "fled": m["morale_broken"]}
               for m in monsters])


def _name_of(view, cid):
    for c in view["order"]:
        if c["id"] == cid:
            return c["name"]
    return None


def _target(target_ac, ascending):
    if not str(target_ac or "").strip():
        return None
    return (_whole(target_ac, "Target AC", -1, 39) if ascending
            else _whole(target_ac, "Target AC", -20, 20))


def _against(outcome, hit_ac, target, ascending):
    """A party attack's outcome against the target AC, when one is given."""
    if target is None or hit_ac is None:
        return outcome
    hits = hit_ac >= target if ascending else hit_ac <= target
    return f"{outcome}: {'hits' if hits else 'misses'} AC {target}"
