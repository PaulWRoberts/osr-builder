"""Retainers for hire: NPCs a campaign's referee makes ahead of play and
offers to the party.

An offered NPC is an ordinary character owned by the referee (made under
the campaign's rules, never trained), so the referee keeps it on its own full
sheet — gear, spells, XP and level-ups — until someone hires it. One
``campaign_retainers`` row per offer links that character
(``character_id``; deleting the character withdraws the offer) and holds the
terms. The referee makes one at random (``generate``) or builds one in the
wizard (``add_built``, called from the wizard's finalize in its transaction),
sets its terms or withdraws it. The terms are the pay the referee
determines (OSE Advanced, *Wages and Upkeep*): a fee a day (stored in
copper, ``wage_cp``) and a share of treasure (``share``), which the retainer
keeps once hired, plus a free-text note. In a game with wage offers
(Dolmenwood, DPB p135) the referee picks an offer instead, read by the NPC's
kind (``retainer_pay.offer_terms``). Any member may hire an offer into one of
their own characters assigned to the campaign (``hire``): the NPC is checked
out into that character's ``retainers`` (loyalty from its CHA, its
employer's rules) and the referee's character is locked while it serves
(``employment``, spec 2026-12-11-hireable-characters); the row turns
``hired``, atomically, so two players cannot both hire the same retainer.
Dismissing it (or its employer leaving the campaign) writes the working copy
back and puts the offer up again (``return_offer``). Rows hired before then
lost their character and keep only a snapshot (``spec``); ``legacy_return``
brings such a retainer back to the referee on dismissal. A referee handover
hands the offered and hired-out characters over too. An offer is hired only
into a character of the campaign's game (``hire_refusal``, ruling A91).

Players see what is on offer (name, race and class, level, alignment, terms);
only the referee sees the numbers.
"""
from __future__ import annotations

import random
import sqlite3
import time
import uuid

from aose.engine import retainer_pay
from aose.engine import retainers as engine
from aose.engine.ability_mods import max_retainers
from aose.engine import alignment as alignments
from aose.engine.alignment import allowed_alignments
from aose.engine.detail import gp_value
from aose.engine.items import effective_item
from aose.engine.sources import (
    class_allowed_for_race, class_available, class_level_cap, content_available)
from aose.models import Ability, CharacterSpec, RuleSet
from aose.models.ruleset import fixed_race_method

from .repository import ensure_schema, read_snapshot
from .service import CampaignError, require_active, require_campaign

NAME_MAX = 80
NOTE_MAX = 500
MAX_LEVEL = 14
RACE_METHODS = ("race_and_class", "demihuman_class")


def _text(value, label, maximum, required=False):
    value = (value or "").strip() if isinstance(value, str) else ""
    if required and not value:
        raise CampaignError(400, f"{label} is required.")
    if len(value) > maximum:
        raise CampaignError(400, f"{label} must be at most {maximum} characters.")
    return value


def offer_rules(campaign_ruleset: RuleSet) -> RuleSet:
    """The rules an offered NPC is made under: the campaign's, without
    Training (a player-character rule). Hiring re-copies the employer's."""
    return campaign_ruleset.model_copy(deep=True, update={"training": False})


def descriptor(spec: CharacterSpec, data) -> str:
    """"Elf 2", "Dwarf Fighter 1", "Normal Human" — what the retainer is."""
    if spec.monster is not None:
        monster = data.monsters.get(spec.monster.monster_id)
        return monster.name if monster else spec.monster.monster_id
    entry = spec.classes[0]
    cls = data.classes.get(entry.class_id)
    race = data.races.get(spec.race_id)
    if cls is None:
        return entry.class_id
    if cls.race_locked is not None or spec.race_method != "race_and_class" or race is None:
        return f"{cls.name} {entry.level}"
    return f"{race.name} {cls.name} {entry.level}"


def _terms(wage_gp, share, offer, npc: CharacterSpec, data) -> tuple[int, retainer_pay.ShareId]:
    """An offer's pay ``(wage_cp, share)``. In a game with wage offers (DPB
    p135) the referee picks one (``offer``), read by the NPC's kind; else a
    fee in whole gp a day and one of the game's shares (OSE)."""
    if data.game.retainer_terms.offers:
        picked = data.game.retainer_terms.offer(offer) if offer else None
        if picked is None:
            raise CampaignError(400, "Choose an offer.")
        return retainer_pay.offer_terms(npc, picked)
    if offer:
        raise CampaignError(400, "This game has no wage offers.")
    try:
        wage = int(str(wage_gp if wage_gp is not None else 0).strip() or 0)
    except ValueError:
        raise CampaignError(400, "The fee must be a whole number of gp a day.") from None
    if not 0 <= wage <= 1_000_000:
        raise CampaignError(400, "The fee must be between 0 and 1,000,000gp a day.")
    offered = retainer_pay.offered_shares(data)
    if share not in offered:
        raise CampaignError(400, retainer_pay.choose_share_text(offered))
    return wage * 100, share


def _wage_cp(row) -> int:
    """A row's fee in copper. This build writes both columns
    (``wage_gp = wage_cp // 100``); an older one writes ``wage_gp`` only, so
    when the two disagree ``wage_gp`` is the newer word."""
    if row["wage_cp"] // 100 == row["wage_gp"]:
        return row["wage_cp"]
    return row["wage_gp"] * 100


def _method_text(data) -> str:
    """"Choose race and class, or a demihuman class." in the game's words."""
    terms = data.game.terms
    return f"Choose {terms.race.lower()} and class, or a {terms.race_class.lower()}."


def _random_name(race_id, data, rng) -> str:
    from aose.engine.names import random_name
    return random_name(race_id, data, rng)


def _level(spec: CharacterSpec) -> int:
    return max((e.level for e in spec.classes), default=0)


def generation_options(ruleset: RuleSet, data) -> dict:
    """What the referee's random-retainer form offers under these rules:
    the race method (when the rules leave it open), classes per method, races
    with the classes each may take and their level caps, and hireable
    monsters (the normal human)."""
    fixed = fixed_race_method(ruleset)
    methods = [fixed] if fixed else list(RACE_METHODS)
    classes = {}
    for method in methods:
        classes[method] = [
            {"id": c.id, "name": c.name,
             "alignments": [a for a in alignments.ORDER if a in allowed_alignments([c])]}
            for c in sorted(data.classes.values(), key=lambda c: c.name)
            if class_available(c, ruleset, method)]
    races = []
    if "race_and_class" in methods:
        ids = [c["id"] for c in classes["race_and_class"]]
        for r in sorted(data.races.values(), key=lambda r: r.name):
            if not content_available(r, ruleset):
                continue
            races.append({
                "id": r.id, "name": r.name,
                "allowed": [cid for cid in ids if class_allowed_for_race(cid, r, ruleset)],
                "caps": {cid: cap for cid in ids
                         if (cap := class_level_cap(r, cid, ruleset)) is not None}})
    monsters = [{"id": m.id, "name": m.name}
                for m in sorted(data.monsters.values(), key=lambda m: m.name) if m.retainer]
    return {"methods": methods, "classes": classes, "races": races, "monsters": monsters,
            "max_level": MAX_LEVEL}


def hire_refusal(pc: CharacterSpec, npc: CharacterSpec, data) -> str | None:
    """Why ``pc`` may not take on the offered ``npc`` now, or None: the
    sheet's own check (``retainers.hire_refusal``). An offer is for hire
    whether or not its record (made before the flag existed) says so."""
    if not npc.for_hire:
        npc = npc.model_copy(update={"for_hire": True})
    return engine.hire_refusal(pc, npc, data)


class RetainerPoolService:
    """``data`` is the campaign's game's pack (routes pass ``campaign_data``);
    lookups that read no game data (``offered_character_ids``,
    ``offer_for_character``, ``offered_count``) may leave it None."""
    def __init__(self, database, data=None):
        self.database = database
        self.data = data
        ensure_schema(database)

    # -- lookups -----------------------------------------------------------

    @staticmethod
    def _offer(conn, campaign_id: str, offer_id: str):
        row = conn.execute("SELECT * FROM campaign_retainers WHERE id=? AND campaign_id=?",
                           (offer_id, campaign_id)).fetchone()
        if row is None:
            raise CampaignError(404, "That retainer is no longer on offer.")
        return row

    def _referee(self, conn, campaign_id: str, uid: str):
        return require_active(require_campaign(conn, campaign_id, uid, referee=True))

    @staticmethod
    def _rows(conn, campaign_id: str):
        """Every row, with the NPC's spec: its character's while on offer,
        the snapshot once hired."""
        return conn.execute(
            """SELECT r.*, COALESCE(ch.spec, r.spec) AS npc FROM campaign_retainers r
               LEFT JOIN characters ch ON ch.id=r.character_id
               WHERE r.campaign_id=? ORDER BY r.status DESC, r.created_at, r.id""",
            (campaign_id,)).fetchall()

    def _row_view(self, row, *, reveal: bool) -> dict:
        spec = CharacterSpec.model_validate_json(row["npc"])
        wage_cp = _wage_cp(row)
        offer = next((o.id for o in self.data.game.retainer_terms.offers
                      if retainer_pay.offer_terms(spec, o) == (wage_cp, row["share"])), None)
        view = {"id": row["id"], "name": spec.name, "descriptor": descriptor(spec, self.data),
                "alignment": spec.alignment, "note": row["note"], "status": row["status"],
                "wage_gp": gp_value(wage_cp), "share": row["share"], "offer": offer,
                "terms_text": retainer_pay.terms_for(wage_cp, row["share"]),
                "hired_by": row["hired_by"], "revision": row["revision"],
                "level": _level(spec), "monster": spec.monster is not None}
        if reveal:
            view["stats"] = self._stats(spec)
            if row["character_id"]:
                view["character_id"] = row["character_id"]
        return view

    def _stats(self, spec: CharacterSpec) -> dict:
        """The referee's look at an offer: the numbers a sheet would show."""
        from aose.sheet.view import build_sheet
        sheet = build_sheet(spec, self.data, reveal=True)
        gear = []
        for inst in spec.items:
            item = effective_item(inst, self.data)        # the item front door
            name = item.name if item is not None else inst.catalog_id
            gear.append(f"{name} ×{inst.count}" if inst.count > 1 else name)
        spells = sorted({self.data.spells[s].name if s in self.data.spells else s
                         for e in spec.classes for s in e.spellbook})
        return {
            "abilities": [{"ability": a.ability, "score": a.score, "modifier": a.modifier}
                          for a in sheet.abilities],
            "hp": sheet.max_hp, "ac": sheet.ac_descending, "ac_ascending": sheet.ac_ascending,
            "thac0": sheet.thac0,
            "saves": [{"label": s.label, "value": s.modified} for s in sheet.saves],
            "gear": gear, "spells": spells,
        }

    # -- the referee's pool ----------------------------------------------------

    def view(self, campaign_id: str, uid: str, characters=None) -> dict:
        """The page: offers (with numbers for the referee), the referee's
        hired list and generation options, and for a player their campaign
        characters with why each could not hire right now."""
        with read_snapshot(self.database) as conn:
            campaign = require_active(require_campaign(conn, campaign_id, uid))
            referee = campaign["referee_uid"] == uid
            rows = self._rows(conn, campaign_id)
            mine = conn.execute(
                """SELECT ch.id, ch.spec FROM assignments a JOIN characters ch
                   ON ch.id=a.character_id WHERE a.campaign_id=? AND ch.owner_uid=?
                   ORDER BY ch.id""", (campaign_id, uid)).fetchall()
        ruleset = RuleSet.model_validate_json(campaign["ruleset"])
        offered = [self._row_view(r, reveal=referee) for r in rows if r["status"] == "offered"]
        hired = ([self._row_view(r, reveal=False) for r in rows if r["status"] == "hired"]
                 if referee else [])
        employers = []
        for row in mine:
            pc = CharacterSpec.model_validate_json(row["spec"])
            refusals = {}
            for r in rows:
                if r["status"] == "offered":
                    reason = hire_refusal(pc, CharacterSpec.model_validate_json(r["npc"]), self.data)
                    if reason:
                        refusals[r["id"]] = reason
            employers.append({"id": row["id"], "name": pc.name, "refusals": refusals})
        employers.sort(key=lambda e: (e["name"].casefold(), e["id"]))
        result = {"campaign": {"id": campaign["id"], "name": campaign["name"],
                               "is_referee": referee},
                  "offered": offered, "hired": hired, "employers": employers}
        if referee:
            result["options"] = generation_options(offer_rules(ruleset), self.data)
        return result

    def generate(self, campaign_id: str, uid: str, *, name: str = "", class_id: str,
                 race_id: str | None = None, race_method: str | None = None,
                 level: int = 1, alignment: str = engine.RANDOM, note: str = "",
                 wage_gp: int | str = 0, share: str = "half", offer: str | None = None,
                 rng: random.Random | None = None) -> str:
        """Referee only: roll up a retainer and put it on offer. ``class_id``
        (a class, a hireable monster or ``random``), ``race_id`` (race and
        class only), ``race_method`` (when the rules leave it open) and
        ``alignment`` may each be ``random``. The terms are ``wage_gp`` and
        ``share``, or in a game with wage offers the ``offer``."""
        rng = rng or random.Random()
        name = _text(name, "Name", NAME_MAX)
        note = _text(note, "Note", NOTE_MAX)
        if not 1 <= int(level) <= MAX_LEVEL:
            raise CampaignError(400, f"Level must be between 1 and {MAX_LEVEL}.")
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            rules = offer_rules(RuleSet.model_validate_json(campaign["ruleset"]))
            spec = self._roll(rules, name=name, class_id=class_id, race_id=race_id,
                              race_method=race_method, level=int(level),
                              alignment=alignment, rng=rng)
            # The NPC's kind reads an offer (DPB p135), so the terms follow the roll.
            wage_cp, share = _terms(wage_gp, share, offer, spec, self.data)
            spec.for_hire = True
            from aose.characters.database import HostedCharacters
            from aose.characters.storage import new_character_id, save_character
            character_id = save_character(new_character_id(), spec,
                                          HostedCharacters(self.database, uid))
            offer_id = self._insert(conn, campaign_id, character_id, note, wage_cp, share)
            self._announce(conn, campaign_id, uid, f"The referee offers {spec.name} for hire.")
            return offer_id

    def _roll(self, rules: RuleSet, *, name, class_id, race_id, race_method, level,
              alignment, rng) -> CharacterSpec:
        data = self.data
        RANDOM = engine.RANDOM
        fixed = fixed_race_method(rules)
        if fixed:
            race_method = fixed
        elif race_method not in RACE_METHODS:   # the referee picks it; never random
            raise CampaignError(400, _method_text(data))
        monster = data.monsters.get(class_id)
        if monster is not None:
            if not monster.retainer:
                raise CampaignError(400, f"A {monster.name} cannot be hired.")
            if alignment == RANDOM:
                alignment = rng.choice(alignments.ORDER)
            if alignment not in alignments.ORDER:
                raise CampaignError(400, "Choose an alignment.")
            return engine.build_monster_spec(
                name=name or _random_name(monster.race_id, data, rng) or monster.name,
                monster_id=class_id, alignment=alignment,
                ruleset=rules, race_method=race_method, data=data, rng=rng)
        candidates = {c.id for c in data.classes.values()
                      if class_available(c, rules, race_method)}
        if class_id != RANDOM and class_id not in candidates:
            raise CampaignError(400, "That class is not available in this campaign.")
        separate = race_method == "race_and_class"
        race_random = separate and race_id == RANDOM
        try:
            class_id, race_id = engine.random_class_and_race(
                class_id=class_id, race_id=race_id if separate else None,
                candidates=candidates, ruleset=rules, race_method=race_method,
                data=data, rng=rng)
        except (KeyError, ValueError) as error:
            raise CampaignError(400, str(error)) from error
        race = data.races[race_id]
        if separate:
            if not content_available(race, rules):
                raise CampaignError(400, f"{race.name} is not available in this campaign.")
            if not class_allowed_for_race(class_id, race, rules):
                raise CampaignError(400, f"A {race.name.lower()} may not be a "
                                         f"{data.classes[class_id].name.lower()}.")
            cap = class_level_cap(race, class_id, rules)
            if cap is not None and level > cap:
                if not race_random:
                    raise CampaignError(400, f"{race.name} {data.classes[class_id].name} "
                                             f"is capped at level {cap}.")
                level = cap
        if alignment == RANDOM:
            alignment = engine.random_alignment(class_id, data, rng)
        if alignment not in allowed_alignments([data.classes[class_id]]):
            raise CampaignError(400, f"A {data.classes[class_id].name} may not be of "
                                     f"{alignment} alignment.")
        try:
            return engine.build_retainer_spec(
                name=name or _random_name(race_id, data, rng)
                or engine.default_name(class_id, race_id, data, separate),
                class_id=class_id, level=level, race_id=race_id, alignment=alignment,
                ruleset=rules, race_method=race_method, data=data, rng=rng)
        except (KeyError, ValueError) as error:
            raise CampaignError(400, str(error)) from error

    def add_built(self, conn, campaign_id: str, uid: str, character_id: str,
                  expected_rules_revision: int) -> str:
        """The wizard's finalize hook (inside its transaction): put the
        referee's newly built character on offer. Only the referee, only
        under the campaign's current rules (Training off: ``offer_rules``)."""
        if not conn.in_transaction:
            raise RuntimeError("Offering a built retainer requires a transaction.")
        campaign = self._referee(conn, campaign_id, uid)
        if expected_rules_revision != campaign["rules_revision"]:
            raise CampaignError(409, "Campaign rules changed. Build the retainer again.")
        row = conn.execute("SELECT spec FROM characters WHERE id=? AND owner_uid=?",
                           (character_id, uid)).fetchone()
        if row is None:
            raise CampaignError(404, "Character not found.")
        spec = CharacterSpec.model_validate_json(row["spec"])
        if spec.ruleset != offer_rules(RuleSet.model_validate_json(campaign["ruleset"])):
            raise CampaignError(409, "This retainer was not built with the campaign rules.")
        if not spec.for_hire:
            spec.for_hire = True
            conn.execute("UPDATE characters SET spec=? WHERE id=?",
                         (spec.model_dump_json(), character_id))
        # The game's default terms (DPB p135: Standard), as a sheet hire's.
        offer_id = self._insert(conn, campaign_id, character_id, "",
                                *retainer_pay.default_terms(spec, self.data))
        self._announce(conn, campaign_id, uid, f"The referee offers {spec.name} for hire.")
        return offer_id

    def _insert(self, conn, campaign_id: str, character_id: str, note: str,
                wage_cp: int = 0, share: str = "half") -> str:
        offer_id = uuid.uuid4().hex
        now = int(time.time())
        try:
            conn.execute(
                "INSERT INTO campaign_retainers(id, campaign_id, character_id, note, wage_cp, "
                "wage_gp, share, status, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?, 'offered', ?, ?)",
                (offer_id, campaign_id, character_id, note, wage_cp, wage_cp // 100, share,
                 now, now))
        except sqlite3.IntegrityError as error:
            raise CampaignError(409, "That character is already on offer.") from error
        return offer_id

    def edit(self, campaign_id: str, uid: str, offer_id: str, revision: int, *,
             note: str, wage_gp: int | str | None = None, share: str | None = None,
             offer: str | None = None) -> None:
        """Referee only: change an offer's terms — its fee a day and share of
        treasure (or, with wage offers, its ``offer``) and note (its name is
        on its sheet). Terms left out stay as they are."""
        note = _text(note, "Note", NOTE_MAX)
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._offer(conn, campaign_id, offer_id)
            if row["status"] != "offered":
                raise CampaignError(409, "That retainer has already been hired.")
            if row["revision"] != revision:
                raise CampaignError(409, "That retainer changed; showing it as it is now.")
            wage_cp, share_id = _wage_cp(row), row["share"]
            if (wage_gp, share, offer) != (None, None, None):
                npc = conn.execute("SELECT spec FROM characters WHERE id=?",
                                   (row["character_id"],)).fetchone()
                if npc is None:
                    raise CampaignError(404, "That retainer is no longer on offer.")
                wage_cp, share_id = _terms(
                    wage_cp // 100 if wage_gp is None else wage_gp,
                    share_id if share is None else share, offer,
                    CharacterSpec.model_validate_json(npc["spec"]), self.data)
            conn.execute(
                "UPDATE campaign_retainers SET note=?, wage_cp=?, wage_gp=?, share=?, "
                "revision=revision+1, updated_at=? WHERE id=?",
                (note, wage_cp, wage_cp // 100, share_id, int(time.time()), offer_id))

    def withdraw(self, campaign_id: str, uid: str, offer_id: str) -> None:
        """Referee only: take an offer back — its character goes with it — or
        clear a hired one from the list. One out on hire stays until its
        employer dismisses it (it comes back on offer)."""
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            row = self._offer(conn, campaign_id, offer_id)
            if row["status"] == "hired" and row["character_id"]:
                raise CampaignError(409, f"{row['hired_by'] or 'A character'} employs that "
                                         "retainer. It comes back here when dismissed.")
            if row["status"] == "offered":
                npc = conn.execute("SELECT spec FROM characters WHERE id=?",
                                   (row["character_id"],)).fetchone()
                conn.execute("DELETE FROM characters WHERE id=?", (row["character_id"],))
                name = CharacterSpec.model_validate_json(npc["spec"]).name if npc else "A retainer"
                self._announce(conn, campaign_id, uid, f"{name} is no longer for hire.",
                               [row["character_id"]])
            conn.execute("DELETE FROM campaign_retainers WHERE id=?", (offer_id,))

    # -- the sheet --------------------------------------------------------------

    def offer_for_character(self, character_id: str) -> dict | None:
        """``{campaign_id, campaign, offer_id}`` when this character is a
        retainer on offer in an active campaign, else None."""
        with self.database.connect() as conn:
            row = conn.execute(
                """SELECT r.id, c.id AS campaign_id, c.name FROM campaign_retainers r
                   JOIN campaigns c ON c.id=r.campaign_id
                   WHERE r.character_id=? AND r.status='offered'""", (character_id,)).fetchone()
        return ({"offer_id": row["id"], "campaign_id": row["campaign_id"], "campaign": row["name"]}
                if row else None)

    def offers_for(self, campaign_id: str, pc: CharacterSpec) -> list[dict]:
        """The campaign's offers as the sheet's Hire list shows them to
        ``pc``: name, descriptor, terms and why it can't hire each (None
        when it can)."""
        with read_snapshot(self.database) as conn:
            rows = conn.execute(
                """SELECT r.id, r.wage_gp, r.wage_cp, r.share, ch.spec FROM campaign_retainers r
                   JOIN characters ch ON ch.id=r.character_id
                   JOIN campaigns c ON c.id=r.campaign_id
                   WHERE r.campaign_id=? AND r.status='offered' AND c.status='active'
                   ORDER BY r.created_at, r.id""", (campaign_id,)).fetchall()
        out = []
        for row in rows:
            npc = CharacterSpec.model_validate_json(row["spec"])
            out.append({"id": row["id"], "name": npc.name, "descriptor": descriptor(npc, self.data),
                        "alignment": npc.alignment, "source": "campaign",
                        "monster": npc.monster is not None,
                        "campaign_id": campaign_id,
                        "terms_text": retainer_pay.terms_for(_wage_cp(row), row["share"]),
                        "refusal": hire_refusal(pc, npc, self.data)})
        return out

    def offered_character_ids(self, uid: str) -> set[str]:
        """The user's characters that are retainers on offer (kept off their
        character list: they live on the campaign's Retainers for hire)."""
        with self.database.connect() as conn:
            return {row[0] for row in conn.execute(
                """SELECT r.character_id FROM campaign_retainers r JOIN characters ch
                   ON ch.id=r.character_id WHERE ch.owner_uid=?""", (uid,))}

    @staticmethod
    def hand_over(conn, campaign_id: str, new_referee_uid: str) -> None:
        """A referee handover: the offered (and hired-out) characters move to
        the new referee."""
        conn.execute(
            """UPDATE characters SET owner_uid=? WHERE id IN (SELECT character_id
               FROM campaign_retainers WHERE campaign_id=? AND character_id IS NOT NULL)""",
            (new_referee_uid, campaign_id))

    # -- hiring ------------------------------------------------------------------

    def hire(self, characters, campaign_id: str, character_id: str, offer_id: str) -> str:
        """Hire an offer into the caller's own character assigned to this
        campaign. ``characters`` is the owner's ``HostedCharacters``."""
        from aose.characters.storage import load_character, save_character
        uid = characters.uid
        with self.database.transaction() as conn:
            require_active(require_campaign(conn, campaign_id, uid))
            assigned = conn.execute(
                """SELECT 1 FROM assignments a JOIN characters ch ON ch.id=a.character_id
                   WHERE a.campaign_id=? AND a.character_id=? AND ch.owner_uid=?""",
                (campaign_id, character_id, uid)).fetchone()
            if assigned is None:
                raise CampaignError(404, "Choose one of your characters in this campaign.")
            row = self._offer(conn, campaign_id, offer_id)
            if row["status"] != "offered":
                raise CampaignError(409, "Someone has already hired that retainer.")
            npc_row = conn.execute("SELECT spec FROM characters WHERE id=?",
                                   (row["character_id"],)).fetchone()
            if npc_row is None:
                raise CampaignError(404, "That retainer is no longer on offer.")
            pc = load_character(character_id, characters)
            npc = CharacterSpec.model_validate_json(npc_row["spec"])
            reason = hire_refusal(pc, npc, self.data)
            if reason:
                raise CampaignError(400, reason)
            npc.for_hire = True
            retainer = engine.check_out(npc, pc, character_id, self.data,
                                        character_id=row["character_id"], offer_id=offer_id)
            pc.retainers.append(retainer.model_copy(
                update={"wage_cp": _wage_cp(row), "share": row["share"]}))
            save_character(character_id, pc, characters)
            changed = conn.execute(
                "UPDATE campaign_retainers SET status='hired', spec=?, "
                "hired_by=?, hired_character_id=?, revision=revision+1, updated_at=? "
                "WHERE id=? AND status='offered'",
                (npc.model_dump_json(), pc.name, character_id, int(time.time()), offer_id))
            if changed.rowcount != 1:
                raise CampaignError(409, "Someone has already hired that retainer.")
            # The referee's record is locked while it serves (cross-owner write).
            conn.execute("UPDATE characters SET spec=?, revision=revision+1 WHERE id=?",
                         (npc.model_dump_json(), row["character_id"]))
            self._announce(conn, campaign_id, uid, f"{pc.name} hired {npc.name}.",
                           [character_id, row["character_id"]])
            return npc.name

    # -- coming back ---------------------------------------------------------

    def return_offer(self, conn, employer_id: str, retainer, home: CharacterSpec) -> bool:
        """A dismissed campaign retainer goes back on offer: its working copy
        (``home``, already freed) overwrites the referee's record, which must
        still name this employer and retainer, and the row is ``offered``
        again. False when there is no such record (the caller keeps it)."""
        row = conn.execute(
            "SELECT r.id, r.campaign_id, ch.spec FROM campaign_retainers r "
            "JOIN characters ch ON ch.id=r.character_id WHERE r.character_id=?",
            (retainer.character_id,)).fetchone()
        if row is None:
            return False
        stored = CharacterSpec.model_validate_json(row["spec"])
        job = stored.employment
        if job is None or job.employer_id != employer_id or job.retainer_id != retainer.id:
            return False
        conn.execute("UPDATE characters SET spec=?, revision=revision+1 WHERE id=?",
                     (home.model_dump_json(), retainer.character_id))
        conn.execute(
            "UPDATE campaign_retainers SET status='offered', spec='', hired_by='', "
            "hired_character_id=NULL, revision=revision+1, updated_at=? WHERE id=?",
            (int(time.time()), row["id"]))
        self._announce(conn, row["campaign_id"], "", f"{home.name} is for hire again.",
                       [retainer.character_id])
        return True

    def legacy_return(self, conn, employer_id: str, retainer, home: CharacterSpec) -> bool:
        """A retainer hired from the pool before 2026-12-11 (its referee's
        character was deleted) goes back to the referee as a new offered
        character, when its hired row is still there: same employer, same
        name. False when there is none."""
        from aose.characters.storage import new_character_id
        for row in conn.execute(
                "SELECT r.id, r.campaign_id, r.spec, c.referee_uid FROM campaign_retainers r "
                "JOIN campaigns c ON c.id=r.campaign_id WHERE r.status='hired' "
                "AND r.character_id IS NULL AND r.hired_character_id=?",
                (employer_id,)).fetchall():
            try:
                snapshot = CharacterSpec.model_validate_json(row["spec"])
            except ValueError:
                continue
            if snapshot.name != retainer.spec.name:
                continue
            record_id = new_character_id()
            conn.execute("INSERT INTO characters(id, owner_uid, spec, revision) VALUES (?,?,?,1)",
                         (record_id, row["referee_uid"], home.model_dump_json()))
            conn.execute(
                "UPDATE campaign_retainers SET status='offered', character_id=?, spec='', "
                "hired_by='', hired_character_id=NULL, revision=revision+1, updated_at=? "
                "WHERE id=?", (record_id, int(time.time()), row["id"]))
            self._announce(conn, row["campaign_id"], "", f"{home.name} is for hire again.",
                           [record_id])
            return True
        return False

    def release_for(self, conn, campaign_id: str, character_ids) -> None:
        """Characters leaving a campaign give back the retainers they hired
        from its offers (their own roster retainers stay with them)."""
        for character_id in character_ids:
            row = conn.execute("SELECT spec FROM characters WHERE id=?", (character_id,)).fetchone()
            if row is None:
                continue
            pc = CharacterSpec.model_validate_json(row["spec"])
            kept, changed = [], False
            for retainer in pc.retainers:
                home = engine.home_spec(retainer)
                if retainer.character_id is not None:
                    offer = conn.execute(
                        "SELECT 1 FROM campaign_retainers WHERE character_id=? AND campaign_id=?",
                        (retainer.character_id, campaign_id)).fetchone()
                    back = offer is not None and self.return_offer(conn, character_id, retainer, home)
                else:
                    back = self.legacy_return(conn, character_id, retainer, home) \
                        if conn.execute("SELECT 1 FROM campaign_retainers WHERE campaign_id=? "
                                        "AND hired_character_id=? AND character_id IS NULL",
                                        (campaign_id, character_id)).fetchone() else False
                if back:
                    changed = True
                else:
                    kept.append(retainer)
            if changed:
                pc.retainers = kept
                conn.execute("UPDATE characters SET spec=?, revision=revision+1 WHERE id=?",
                             (pc.model_dump_json(), character_id))

    def _announce(self, conn, campaign_id: str, actor_uid: str, text: str,
                  characters: list[str] = ()) -> None:
        from aose.web import live
        members = [row["uid"] for row in conn.execute(
            "SELECT uid FROM members WHERE campaign_id=?", (campaign_id,))]
        live.publish_after_commit(self.database, getattr(self.database, "live_hub", None), [
            (uid, live.event(text, campaign=campaign_id, characters=list(characters),
                             mine=uid == actor_uid, kind="retainers"))
            for uid in members])

    def offered_count(self, campaign_id: str) -> int:
        with self.database.connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM campaign_retainers "
                               "WHERE campaign_id=? AND status='offered'", (campaign_id,)).fetchone()
        return row["n"] if row else 0

