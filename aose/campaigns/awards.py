"""Atomic referee play actions, persisted previews, and private receipts.

Only this service translates campaign authority into character mutations. The
engine remains unaware of accounts and persistence. Full character snapshots
are private database records used for optimistic concurrency and exact undo;
they are never returned by the public methods.
"""
from __future__ import annotations

import json
import time
import uuid
from types import SimpleNamespace

from aose.engine.items import catalog_item, effective_item
from aose.campaigns.content import validate_campaign_acquisitions
from aose.campaigns.party_stash import load_stash, log_stash, save_stash
from aose.campaigns.repository import ensure_schema, open_adventure_id, read_snapshot
from aose.campaigns.service import CampaignError, require_active, require_campaign
from aose.data.games import load_pinned
from pydantic import ValidationError

from aose.engine import acquire, death, encumbrance, hp, leveling, retainers, storage
from aose.engine import identify as _identify
from aose.engine.currency import DENOMINATIONS, RATES
from aose.engine.party_stash import TOP, stash_from_world, stash_world
from aose.models import CharacterSpec, ItemInstance, PartyStash, RuleSet
from aose.models.acquisition import AcquisitionLine
from aose.models.storage import StorageLocation


PREVIEW_SECONDS = 30 * 60
MAX_AMOUNT = 2**31 - 1
MAX_RECIPIENTS = 1000
MAX_GRANTS = 100
CARRIED = StorageLocation(kind="carried")


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _integer(value, label, minimum=0, maximum=MAX_AMOUNT):
    if type(value) is not int or not minimum <= value <= maximum:
        raise CampaignError(400, f"{label} must be an integer from {minimum} to {maximum}.")
    return value


def _text(value, label, maximum=2000, required=False):
    if not isinstance(value, str) or len(value) > maximum:
        raise CampaignError(400, f"{label} must be text of at most {maximum} characters.")
    value = value.strip()
    if required and not value:
        raise CampaignError(400, f"{label} is required.")
    return value



# The referee's HP actions on a campaign character (aose/engine/death.py).
# Undo death is the referee's even in Strict Mode, where owners can't.
_HEALTH_ACTIONS = {
    "damage": death.take_damage,
    "heal": death.heal,
    "heal_magic": lambda spec, data, amount: death.heal(spec, data, amount, magical=True),
    "set": death.set_hp,
    "damage_subdual": death.take_subdual,
    "clear_subdual": lambda spec, data, amount: death.clear_subdual(spec),
    "undo_death": lambda spec, data, amount: death.undo_death(spec, data),
}

class AwardsService:
    def __init__(self, database, data):
        self.database = database
        self.data = data
        if database is not None:  # the pure grant helpers need no persistence
            ensure_schema(database)

    @property
    def _denoms(self) -> set[str]:
        """The campaign's game's coins (Dolmenwood has no electrum)."""
        return {d.id for d in self.data.game.currency}

    def _referee(self, conn, campaign_id, uid):
        campaign = require_campaign(conn, campaign_id, uid, referee=True)
        require_active(campaign)
        return campaign

    def _assignment(self, conn, campaign_id, assignment_id, status=404):
        row = conn.execute(
            """SELECT a.id AS assignment_id,a.grandfathered_items,c.* FROM assignments a
               JOIN characters c ON c.id=a.character_id
               JOIN members m ON m.campaign_id=a.campaign_id AND m.uid=c.owner_uid
               WHERE a.id=? AND a.campaign_id=?""", (assignment_id, campaign_id),
        ).fetchone()
        if row is None:
            raise CampaignError(status, "Character assignment is no longer available.")
        return row

    def _existing(self, conn, operation_id, campaign_id, uid, kind):
        existing = conn.execute("SELECT * FROM operations WHERE id=?", (operation_id,)).fetchone()
        if existing is None:
            return None
        if (existing["campaign_id"], existing["actor_uid"], existing["kind"]) != (campaign_id, uid, kind):
            raise CampaignError(409, "This operation ID has already been used.")
        return self._receipt(conn, existing, uid)

    def _recipient(self, row, before, after, allocation):
        return {
            "assignment_id": row["assignment_id"], "character_id": row["id"],
            "owner_uid": row["owner_uid"], "name": before.name,
            "revision": row["revision"], "before_spec": before.model_dump(mode="json"),
            "after_spec": after.model_dump(mode="json"),
            "allocation": allocation,
            "details": self._details(before, after, allocation),
        }

    @staticmethod
    def _stronghold_details(before, after):
        """Strongholds a referee operation added, removed or changed:
        name, then status and engineers-waived before and after (None when
        absent). Notes never appear."""
        def brief(st):
            c = st.construction
            return {"status": st.status, "engineers_waived": st.engineers_waived,
                    **({"delivery_done": c.delivery_done, "delivery_months": c.delivery_months,
                        "days_done": c.days_done, "days_total": c.days_total,
                        "wages_paid_gp": c.wages_paid_gp} if c else {})}
        old = {s.instance_id: s for s in before.strongholds}
        new = {s.instance_id: s for s in after.strongholds}
        out = []
        for sid in list(old) + [k for k in new if k not in old]:
            a, b = old.get(sid), new.get(sid)
            if a is not None and b is not None and brief(a) == brief(b):
                continue
            out.append({"instance_id": sid, "name": (b or a).name,
                        "before": brief(a) if a else None, "after": brief(b) if b else None})
        return out

    def _specialist_details(self, before, after):
        """Hires a referee operation added, removed or changed: label, then
        count and negotiated wage (None = the book's) before and after.
        Notes never appear."""
        from aose.engine.specialists import label_of

        def brief(h):
            return {"count": h.count, "wage_gp": h.wage_gp}
        old = {h.instance_id: h for h in before.specialists}
        new = {h.instance_id: h for h in after.specialists}
        out = []
        for iid in list(old) + [k for k in new if k not in old]:
            a, b = old.get(iid), new.get(iid)
            if a is not None and b is not None and brief(a) == brief(b):
                continue
            out.append({"instance_id": iid, "name": label_of(b or a, self.data),
                        "before": brief(a) if a else None, "after": brief(b) if b else None})
        return out

    def _research_details(self, before, after):
        """Players' own spells a referee ruling changed: name, the ruling,
        level and failure chance. The referee's note never appears here."""
        from aose.sheet.research_view import failure_text
        old = {c.id: c for c in before.custom_spells}
        die = self.data.game.research.failure.die
        out = []
        for cs in after.custom_spells:
            prior = old.get(cs.id)
            ruling = (cs.status, cs.level, cs.fail_at_or_below, cs.approved_by)
            if prior is not None and ruling == (prior.status, prior.level,
                                                prior.fail_at_or_below, prior.approved_by):
                continue
            if cs.status not in ("approved", "declined"):
                continue
            minimum = self.data.game.research.failure.fail_at_or_below
            out.append({"spell": cs.name,
                        "action": "approve" if cs.status == "approved" else "decline",
                        "level": cs.level,
                        "failure": (failure_text(die, cs.fail_at_or_below or minimum)
                                    if cs.status == "approved" else "")})
        return out

    def _details(self, before, after, allocation=None):
        allocation = allocation or {}
        xp = self._xp_lines(before, after)
        coins_before = {d: sum(c.count for c in before.coins if c.denom == d and c.location == CARRIED)
                        for d in DENOMINATIONS}
        coins_after = {d: sum(c.count for c in after.coins if c.denom == d and c.location == CARRIED)
                       for d in DENOMINATIONS}
        items = self._holder_items(before, after)
        weight_before = encumbrance.carried_weight_cn(before, self.data)
        weight_after = encumbrance.carried_weight_cn(after, self.data)
        hp_before, hp_after = hp.current_hp(before, self.data), hp.current_hp(after, self.data)
        subdual = ({"subdual": {"before": before.subdual_taken, "after": after.subdual_taken}}
                   if before.subdual_taken != after.subdual_taken else {})
        shares = allocation.get("retainer_xp") or {}
        coin_shares = allocation.get("retainer_coins") or {}
        retainer_xp = ({"retainers": self._retainer_details(before, after, shares, coin_shares)}
                       if shares or coin_shares else {})
        terms = self._retainer_terms_details(before, after)
        training = [{"class_id": old.class_id, "name": self.data.classes[old.class_id].name,
                     "before": old.training.model_dump(mode="json") if old.training else None,
                     "after": new.training.model_dump(mode="json") if new.training else None}
                    for old, new in zip(before.classes, after.classes) if old.training != new.training]
        strongholds = self._stronghold_details(before, after)
        specialists = self._specialist_details(before, after)
        research = self._research_details(before, after)
        return {**subdual, **retainer_xp, **({"training": training} if training else {}),
            **({"research": research} if research else {}),
            **({"strongholds": strongholds} if strongholds else {}),
            **({"specialists": specialists} if specialists else {}),
            **({"retainer_terms": terms} if terms else {}),
            "base_xp": allocation.get("xp", 0), "xp": xp,
            "coins": {d: coins_after[d] - coins_before[d] for d in DENOMINATIONS
                      if coins_after[d] != coins_before[d]},
            "coin_values": {d: {"before": coins_before[d], "after": coins_after[d]}
                            for d in DENOMINATIONS if coins_after[d] != coins_before[d]},
            "items": items, "grants": self._grant_summaries(allocation.get("grants", [])),
            "hp": {"before": hp_before, "after": hp_after, "delta": hp_after - hp_before},
            "encumbrance": {"before": weight_before, "after": weight_after,
                            "delta": weight_after - weight_before,
                            "movement_before": encumbrance.effective_movement(before, self.data),
                            "movement_after": encumbrance.effective_movement(after, self.data)},
        }

    def _xp_lines(self, before, after):
        """Per class XP before/after (or a monster NPC's own XP)."""
        if before.monster is not None and after.monster is not None:
            return [{"class_id": "", "name": "Experience", "before": before.monster.xp,
                     "after": after.monster.xp, "delta": after.monster.xp - before.monster.xp}]
        # ``level``: the class's level now (levelling up stays manual);
        # ``reaches``: the level the XP after the award qualifies for.
        return [{"class_id": old.class_id, "name": self.data.classes[old.class_id].name,
                 "before": old.xp, "after": new.xp, "delta": new.xp - old.xp, "level": new.level,
                 "reaches": max(new.level, leveling.xp_level(after, self.data, new, new.xp))}
                for old, new in zip(before.classes, after.classes)]

    def _retainer_details(self, before, after, shares, coin_shares=None):
        """Each retainer sharing the award: the base XP given and what landed
        after the retainer's -50% and its own class division/bonuses (``xp``
        empty when it shared no XP), and the coins of its share of the
        treasure (``coins``, as a character's: carried, by denomination)."""
        coin_shares = coin_shares or {}
        old = {r.id: r for r in before.retainers}
        new = {r.id: r for r in after.retainers}
        out = []
        for rid in [*shares, *(r for r in coin_shares if r not in shares)]:
            if rid not in old or rid not in new:
                continue
            entry = {"id": rid, "name": new[rid].spec.name or "Retainer",
                     "base_xp": shares.get(rid, 0),
                     "xp": self._xp_lines(old[rid].spec, new[rid].spec) if rid in shares else []}
            if rid in coin_shares:
                entry["share"] = new[rid].share
                entry.update(self._coin_changes(old[rid].spec, new[rid].spec))
            out.append(entry)
        return out

    @staticmethod
    def _coin_changes(before, after):
        """Carried coins that changed, as ``coins`` (deltas) and ``coin_values``."""
        b = {d: sum(c.count for c in before.coins if c.denom == d and c.location == CARRIED)
             for d in DENOMINATIONS}
        a = {d: sum(c.count for c in after.coins if c.denom == d and c.location == CARRIED)
             for d in DENOMINATIONS}
        return {"coins": {d: a[d] - b[d] for d in DENOMINATIONS if a[d] != b[d]},
                "coin_values": {d: {"before": b[d], "after": a[d]} for d in DENOMINATIONS if a[d] != b[d]}}

    @staticmethod
    def _retainer_terms_details(before, after):
        """Retainers whose pay terms a referee operation changed: fee (gp a
        day, to the cp) and share before and after."""
        from aose.engine.detail import gp_value
        old = {r.id: r for r in before.retainers}
        out = []
        for r in after.retainers:
            o = old.get(r.id)
            if o is not None and (o.wage_cp, o.share) != (r.wage_cp, r.share):
                out.append({"id": r.id, "name": r.spec.name or "Retainer",
                            "before": {"wage_gp": gp_value(o.wage_cp), "share": o.share},
                            "after": {"wage_gp": gp_value(r.wage_cp), "share": r.share}})
        return out

    def _holder_items(self, before, after):
        """What changed among a holder's owned things (a character or the party
        stash): one entry per changed instance, plus possessions by count."""
        items = []
        for collection in ("items", "containers", "magic_items", "spell_sources", "gems", "jewellery"):
            old = {i.instance_id: i for i in getattr(before, collection)}
            new = {i.instance_id: i for i in getattr(after, collection)}
            for instance_id in dict.fromkeys([*old, *new]):
                a, b = old.get(instance_id), new.get(instance_id)
                if a == b:
                    continue
                item = b if b is not None else a
                old_count, new_count = (getattr(a, "count", 1) if a else 0), (getattr(b, "count", 1) if b else 0)
                catalog_id = getattr(item, "catalog_id", None)
                catalog = self.data.items.get(catalog_id)
                kind = {"items": "item", "containers": "container", "magic_items": "magic_item",
                        "spell_sources": "spell_source", "gems": "gem", "jewellery": "jewellery"}[collection]
                name = catalog.name if catalog else getattr(item, "name", "")
                if collection == "items":
                    # through the front door: "Silver Dagger", "Sword +1"
                    resolved = effective_item(item, self.data)
                    if item.enchantment_id:
                        kind = "enchanted"
                        name = resolved.name if resolved else catalog_id
                    elif resolved is not None:
                        name = resolved.name
                elif collection == "spell_sources":
                    name = item.name or ("Spell book" if item.kind == "spellbook" else "Scroll")
                elif collection in ("gems", "jewellery"):
                    name = item.label or ("Gem" if collection == "gems" else "Jewellery")
                entry = {"kind": kind, "name": name, "instance_id": instance_id,
                         "before_count": old_count, "after_count": new_count,
                         "delta": new_count - old_count}
                for key in ("catalog_id", "enchantment_id", "charges_max", "charges_remaining", "value", "damaged"):
                    if hasattr(item, key):
                        entry[key] = getattr(item, key)
                if hasattr(item, "extra_modifiers"):
                    entry["extra_modifiers"] = [m.model_dump(mode="json") for m in item.extra_modifiers]
                if collection == "spell_sources":
                    entry["spell_ids"] = [e.spell_id for e in item.entries]
                    entry["source_kind"] = item.kind
                if _identify.is_unidentified(item):
                    entry["unidentified"] = True
                    entry["disguise"] = _identify.disguised_name(item, self.data)
                items.append(entry)
        if before.other_possessions != after.other_possessions:
            # Preserve repeated possessions; these strings have no object IDs.
            from collections import Counter
            old, new = Counter(before.other_possessions), Counter(after.other_possessions)
            for name in dict.fromkeys([*old, *new]):
                if old[name] != new[name]:
                    items.append({"kind": "possession", "name": name, "instance_id": "",
                                  "before_count": old[name], "after_count": new[name],
                                  "delta": new[name] - old[name]})
        return items

    @staticmethod
    def _stash_coins(stash):
        return {d: sum(c.count for c in stash.coins if c.denom == d and c.location == TOP)
                for d in DENOMINATIONS}

    def _stash_details(self, before, after, allocation):
        """The stash's side of an award: coins at its top level, changed
        things (with disguise fields) and the grant summaries."""
        coins_before, coins_after = self._stash_coins(before), self._stash_coins(after)
        changed = [d for d in DENOMINATIONS if coins_after[d] != coins_before[d]]
        return {
            "coins": {d: coins_after[d] - coins_before[d] for d in changed},
            "coin_values": {d: {"before": coins_before[d], "after": coins_after[d]} for d in changed},
            "items": self._holder_items(before, after),
            "grants": self._grant_summaries(allocation.get("grants", [])),
        }

    def _grant_summaries(self, grants):
        """Per line: kind, count and a name safe for a player to read."""
        result = []
        for grant in grants:
            line = AcquisitionLine.model_validate(grant)
            name, disguise = self._line_name(line)
            entry = {"kind": line.kind, "name": name, "count": line.count}
            if disguise:
                entry["unidentified"], entry["disguise"] = True, disguise
            result.append(entry)
        return result

    def _grant_name(self, grant):
        """The true name of what ``grant`` would add, for a referee's refusal."""
        try:
            return self._line_name(AcquisitionLine.model_validate(grant))[0] or "Item"
        except (ValueError, KeyError, TypeError, AttributeError):
            return "Item"

    def _line_name(self, line):
        """(true name, disguised name or None) of what a line grants."""
        if line.kind in ("catalog", "enchanted"):
            base = catalog_item(line, self.data)
            if base is not None:
                # the material names the base ("Silver Dagger")
                base = effective_item(ItemInstance(
                    instance_id="", catalog_id=line.catalog_id,
                    material_id=line.material_id or None), self.data) or base
            name = base.name if base else line.catalog_id
            hidden = not line.identified
            if line.kind == "enchanted":
                ench = self.data.enchantments.get(line.enchantment_id)
                if ench is not None and base is not None:
                    name = ench.name_template.format(base=base.name)
            else:
                hidden = hidden and base is not None and _identify.is_identifiable_catalog(base)
            if not hidden:
                return name, None
            ghost = SimpleNamespace(appearance=line.appearance, catalog_id=line.catalog_id,
                                    enchantment_id=line.enchantment_id or None,
                                    material_id=line.material_id or None)
            return name, _identify.disguised_name(ghost, self.data)
        if line.kind == "spell_source":
            return line.name or ("Spell book" if line.source_kind == "spellbook" else "Scroll"), None
        if line.kind in ("gem", "jewellery"):
            return line.label or ("Gem" if line.kind == "gem" else "Jewellery"), None
        return line.text.strip(), None

    @staticmethod
    def _parse_line(grant):
        try:
            return AcquisitionLine.model_validate(grant)
        except ValidationError as error:
            first = error.errors()[0]
            where = ".".join(str(p) for p in first["loc"])
            raise CampaignError(400, f"Invalid grant{' ' + where if where else ''}: {first['msg']}.") from None

    def _validate_grant(self, spec, grant, canonical_rules=None):
        """Parse ``grant`` and check it against the campaign policy (when given)
        and the recipient's own content rules; return the parsed line."""
        line = self._parse_line(grant)
        contexts = [acquire.award_context(spec.ruleset, self.data)]
        if canonical_rules is not None:
            contexts.insert(0, acquire.award_context(canonical_rules, self.data))
        try:
            for context in contexts:
                acquire.validate(line, self.data, context, "add")
        except acquire.AcquisitionError as error:
            raise CampaignError(400, str(error)) from error
        return line

    def _apply_grant(self, spec, grant, rng=None, canonical_rules=None):
        line = self._validate_grant(spec, grant, canonical_rules)
        try:
            acquire.apply(spec, line, self.data, rng=rng)
        except acquire.AcquisitionError as error:
            raise CampaignError(400, str(error)) from error

    def _validate_allocation(self, allocation):
        if not isinstance(allocation, dict):
            raise CampaignError(400, "Each recipient allocation must be an object.")
        assignment_id = _text(allocation.get("assignment_id", ""), "Recipient", 200, True)
        xp = _integer(allocation.get("xp", 0), "Base XP")
        result = {"assignment_id": assignment_id, "xp": xp, **self._validate_lot(allocation)}
        shares = allocation.get("retainer_xp") or {}
        if not isinstance(shares, dict) or len(shares) > MAX_RECIPIENTS:
            raise CampaignError(400, "Retainer XP must map retainers to amounts.")
        if shares:  # a retainer's share of a party award (engine.retainers: -50%)
            result["retainer_xp"] = {_text(rid, "Retainer", 200, True): _integer(n, "Retainer XP")
                                     for rid, n in shares.items()}
        coin_shares = allocation.get("retainer_coins") or {}
        if not isinstance(coin_shares, dict) or len(coin_shares) > MAX_RECIPIENTS:
            raise CampaignError(400, "Retainer coins must map retainers to coins.")
        if coin_shares:  # a retainer's share of the treasure (OSE Advanced, Shares of Treasure)
            parsed = {}
            for rid, coins in coin_shares.items():
                if not isinstance(coins, dict) or any(d not in self._denoms for d in coins):
                    raise CampaignError(400, "Choose valid coin denominations.")
                coins = {d: _integer(n, d.upper()) for d, n in coins.items() if n}
                if coins:
                    parsed[_text(rid, "Retainer", 200, True)] = coins
            if parsed:
                result["retainer_coins"] = parsed
        return result

    def _validate_lot(self, allocation):
        """The coins and grant lines of one recipient (a character or the stash)."""
        coins = allocation.get("coins", {})
        if not isinstance(coins, dict) or any(d not in self._denoms for d in coins):
            raise CampaignError(400, "Choose valid coin denominations.")
        coins = {d: _integer(n, d.upper()) for d, n in coins.items()}
        grants = allocation.get("grants", [])
        if not isinstance(grants, list) or len(grants) > MAX_GRANTS:
            raise CampaignError(400, f"Choose at most {MAX_GRANTS} grants per recipient.")
        # Copy caller-owned data: modifying it after preview cannot change its
        # resolved payload, and only JSON-shaped inputs reach persistence.
        try:
            grants = json.loads(_json(grants))
        except (TypeError, ValueError):
            raise CampaignError(400, "Grants must contain valid JSON values.") from None
        if not all(isinstance(grant, dict) for grant in grants):
            raise CampaignError(400, "Each grant must be an object.")
        grants = [self._parse_line(grant).model_dump(mode="json", exclude_defaults=True) for grant in grants]
        return {"coins": coins, "grants": grants}

    def _validate_stash(self, stash):
        if not isinstance(stash, dict):
            raise CampaignError(400, "Party stash: the allocation must be an object.")
        try:
            return self._validate_lot(stash)
        except CampaignError as error:
            raise CampaignError(400, "Party stash: " + error.message) from error

    def _stash_award(self, before, allocation, canonical_rules):
        """Apply a stash allocation to a copy of ``before``: coins at the top
        level, then each line checked against the campaign policy only (the
        stash has no class or personal rules of its own)."""
        context = acquire.award_context(canonical_rules, self.data)
        try:
            world = stash_world(before, ruleset=canonical_rules)
            for denom, amount in allocation["coins"].items():
                if amount:
                    storage.add_coins(world, denom, amount, TOP)
            after = stash_from_world(world)
        except (ValueError, KeyError, TypeError) as error:  # StorageError too
            raise CampaignError(400, f"Party stash: {error}") from error
        for grant in allocation["grants"]:
            try:  # each refusal names its line (the referee's own page)
                line = self._parse_line(grant)
                acquire.validate(line, self.data, context, "add")
                acquire.apply(after, line, self.data)
            except (ValueError, KeyError, TypeError) as error:  # CampaignError, AcquisitionError too
                raise CampaignError(400, f"Party stash: {self._grant_name(grant)}: {error}") from error
        return after

    def preview(self, campaign_id, uid, allocations, session_label="", reason="", stash=None,
                package_id=None, source=None, pending_treasure=None, divide_haul=None):
        """``source`` (optional) records where XP came from — a priced monster
        encounter (``{"kind": "monsters", ...}``), a treasure haul returned to
        base (``{"kind": "treasure", "haul_id": ..., ...}``) or a Back in town
        award over many hauls (``{"kind": "town", "haul_ids": [...], ...}``); a
        confirmed treasure or town award marks its hauls awarded.
        ``pending_treasure`` (``{"name", "participants"}``) records what this
        award gives as found treasure: on confirm it becomes a pending treasure
        haul whose XP the participants earn when it is returned to base.
        ``divide_haul`` names a haul recorded by hand whose loot this award
        hands out: no second haul is made, and confirming links the haul
        (``divided_operation_id``)."""
        if divide_haul is not None and pending_treasure is not None:
            raise CampaignError(400, "This treasure is already recorded: don't record it again as found treasure.")
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            divided = None
            if divide_haul is not None:
                divided = self._divisible_haul(conn, campaign_id, _text(divide_haul, "Treasure", 200, True))
            canonical_rules = RuleSet.model_validate_json(campaign["ruleset"])
            session_label = _text(session_label, "Session label", 200)
            reason = _text(reason, "Reason")
            minimum = 0 if stash is not None else 1
            if not isinstance(allocations, list) or not minimum <= len(allocations) <= MAX_RECIPIENTS:
                raise CampaignError(400, "Choose at least one recipient.")
            allocations = [self._validate_allocation(a) for a in allocations]
            ids = [a["assignment_id"] for a in allocations]
            if len(ids) != len(set(ids)):
                raise CampaignError(400, "A recipient may appear only once.")
            recipients = []
            for allocation in allocations:
                row = self._assignment(conn, campaign_id, allocation["assignment_id"])
                before = load_pinned(row["spec"], self.data)
                after = before.model_copy(deep=True)
                try:
                    leveling.grant_xp(after, self.data, allocation["xp"])
                    training_lost = self._training_lost(before, after, allocation["xp"])
                    for rid, amount in allocation.get("retainer_xp", {}).items():
                        retainer = next((r for r in after.retainers if r.id == rid), None)
                        if retainer is None:
                            raise CampaignError(400, "a retainer sharing this award is no longer hired.")
                        retainers.grant_retainer_xp(retainer, self.data, amount)
                    for rid, coins in allocation.get("retainer_coins", {}).items():
                        retainer = next((r for r in after.retainers if r.id == rid), None)
                        if retainer is None:
                            raise CampaignError(400, "a retainer sharing this award is no longer hired.")
                        for denom, amount in coins.items():
                            storage.add_coins(retainer.spec, denom, amount, CARRIED)
                        retainer.shares_paid_cp += sum(n * RATES[d] for d, n in coins.items())
                    for denom, amount in allocation["coins"].items():
                        if amount:
                            storage.add_coins(after, denom, amount, CARRIED)
                    for grant in allocation["grants"]:
                        try:
                            self._apply_grant(after, grant, canonical_rules=canonical_rules)
                        except CampaignError as error:  # name the line (a referee-only page)
                            raise CampaignError(400, f"{self._grant_name(grant)}: {error.message}") from error
                    validate_campaign_acquisitions(
                        before, after, before.ruleset, self.data,
                        canonical_rules=canonical_rules,
                        grandfathered_items=json.loads(row["grandfathered_items"]))
                    lost = self._cap_session(conn, campaign_id, session_label, row["id"],
                                             before, after, allocation)
                    recipient = self._recipient(row, before, after, allocation)
                    if lost["character"]:
                        recipient["details"]["xp_lost"] = lost["character"]
                    if training_lost:
                        recipient["details"]["xp_lost_training"] = training_lost
                    for entry in recipient["details"].get("retainers", []):
                        if lost["retainers"].get(entry["id"]):
                            entry["xp_lost"] = lost["retainers"][entry["id"]]
                    recipients.append(recipient)
                except (CampaignError, ValueError, KeyError, TypeError) as error:
                    message = error.message if isinstance(error, CampaignError) else str(error)
                    raise CampaignError(400, f"{before.name}: {message}") from error
            stash_entry = stash_allocation = None
            if stash is not None:
                stash_allocation = self._validate_stash(stash)
                if _empty_lot(stash_allocation):  # a ticked but empty stash is no recipient
                    stash_allocation = None
                    if not allocations:
                        raise CampaignError(400, "Choose at least one recipient.")
            if stash_allocation is not None:
                before, revision = load_stash(conn, campaign_id)
                after = self._stash_award(before, stash_allocation, canonical_rules)
                stash_entry = {"revision": revision, "before": before.model_dump(mode="json"),
                               "after": after.model_dump(mode="json"), "allocation": stash_allocation,
                               "details": self._stash_details(before, after, stash_allocation)}
            package = None
            if package_id is not None:
                package = self._package_entry(conn, campaign_id, package_id, allocations, stash_allocation)
            treasure = None
            if pending_treasure is not None:
                treasure = self._pending_treasure(
                    conn, campaign, pending_treasure, recipients, stash_entry,
                    default_name=(package or {}).get("name") or session_label or "Treasure")
            operation_id = uuid.uuid4().hex
            expires_at = int(time.time()) + PREVIEW_SECONDS
            actor = conn.execute("SELECT display_name FROM members WHERE campaign_id=? AND uid=?", (campaign_id, uid)).fetchone()
            payload = {"session_label": session_label, "reason": reason, "actor": actor["display_name"],
                       "recipients": recipients, "stash": stash_entry, "package": package,
                       "source": source, "pending_treasure": treasure,
                       **({"divide_haul": divided} if divided else {})}
            conn.execute("""INSERT INTO award_previews(id,campaign_id,actor_uid,campaign_revision,expires_at,payload)
                            VALUES (?,?,?,?,?,?)""", (operation_id, campaign_id, uid, campaign["revision"], expires_at, _json(payload)))
            return self._public_preview(operation_id, campaign_id, expires_at, payload)

    @staticmethod
    def _divisible_haul(conn, campaign_id, haul_id, status=400):
        """A haul recorded by hand (not found by an award) whose loot no award
        has divided yet."""
        row = conn.execute("SELECT id,name,status,entries,found_operation_id,divided_operation_id "
                           "FROM treasure_hauls WHERE id=? AND campaign_id=?", (haul_id, campaign_id)).fetchone()
        if row is None:
            raise CampaignError(409 if status == 409 else 404, "This treasure was deleted; reload the page.")
        if any(e.get("kind") == "monsters" for e in json.loads(row["entries"])):
            raise CampaignError(status, "Monster XP has no loot to divide.")
        if row["status"] != "pending":
            raise CampaignError(409, "This treasure's XP has already been awarded.")
        if row["found_operation_id"]:
            raise CampaignError(status, "This treasure was handed out by an award already.")
        if row["divided_operation_id"]:
            raise CampaignError(409, "This treasure has already been divided.")
        return {"id": row["id"], "name": row["name"]}

    def _pending_treasure(self, conn, campaign, request, recipients, stash_entry, default_name):
        """Price what the award gives as found treasure (from its resolved
        details, so rolled jewellery values count) for a pending haul."""
        from aose.campaigns.treasure_xp import (NAME_MAX, _keys, haul_xp, refuse_non_earners, roster,
                                                treasure_from_details)
        if not isinstance(request, dict):
            raise CampaignError(400, "Treasure XP: choose who helped recover the treasure.")
        name = _text(request.get("name", ""), "Treasure name", NAME_MAX) or default_name[:NAME_MAX]
        keys = _keys(request.get("participants", []))
        if not keys:
            raise CampaignError(400, "Treasure XP: choose who helped recover the treasure.")
        people = {p["key"]: p for p in roster(conn, campaign["id"], self.data)}
        if not set(keys) <= set(people):
            raise CampaignError(409, "A character taking part has left the campaign; reload the page.")
        refuse_non_earners(people, keys)
        details = [r["details"] for r in recipients] + ([stash_entry["details"]] if stash_entry else [])
        entries = treasure_from_details(details, self.data)
        if not entries:
            return None  # nothing of value: no haul
        priced = haul_xp(entries, bool(campaign["magic_item_xp"]))
        return {"name": name, "participants": keys, "names": [people[k]["name"] for k in keys],
                "entries": entries, "treasure_xp": priced["treasure_xp"], "magic_xp": priced["magic_xp"],
                "total": priced["total"]}

    def _training_lost(self, before, after, amount):
        """XP the Training rule withheld from this award (PB p91): what the
        character would have gained without it, less what it gained."""
        if amount <= 0 or not leveling.training_applies(before):
            return 0
        free = before.model_copy(deep=True)
        free.ruleset = free.ruleset.model_copy(update={"training": False})
        leveling.grant_xp(free, self.data, amount)
        gained = sum(n.xp - o.xp for o, n in zip(before.classes, after.classes))
        return max(0, sum(n.xp - o.xp for o, n in zip(before.classes, free.classes)) - gained)

    def _session_start(self, conn, campaign_id, session_label, character_id):
        """The character as this session began: before the first unreversed
        award to it under the same session label (None: this is the first)."""
        if not session_label:
            return None
        row = conn.execute(
            """SELECT r.before_spec FROM operation_recipients r JOIN operations o ON o.id=r.operation_id
               WHERE o.campaign_id=? AND o.kind='award' AND o.session_label=? AND r.character_id=?
                 AND NOT EXISTS(SELECT 1 FROM operations v WHERE v.reverses_id=o.id)
               ORDER BY o.created_at,o.rowid LIMIT 1""",
            (campaign_id, session_label, character_id)).fetchone()
        return load_pinned(row["before_spec"], self.data) if row else None

    def _cap_session(self, conn, campaign_id, session_label, character_id, before, after, allocation):
        """Maximum XP in one session (Player's Book p91) for the character and
        each retainer sharing the award; returns the XP each lost."""
        start = self._session_start(conn, campaign_id, session_label, character_id) or before
        lost = {"character": leveling.cap_session_xp(after, self.data, start), "retainers": {}}
        for rid in allocation.get("retainer_xp", {}):
            retainer = next((r for r in after.retainers if r.id == rid), None)
            began = (next((r for r in start.retainers if r.id == rid), None)
                     or next((r for r in before.retainers if r.id == rid), None))
            if retainer is not None and began is not None:
                lost["retainers"][rid] = leveling.cap_session_xp(retainer.spec, self.data, began.spec)
        return lost

    @staticmethod
    def _package_entry(conn, campaign_id, package_id, allocations, stash_allocation):
        """The package an award is made from, as it is now, with what this
        award leaves of it.  Stored in the preview so a later edit of the
        package changes neither the award nor its leftovers."""
        from aose.campaigns.packages import package_leftovers
        package_id = _text(package_id, "Package", 200, True)
        row = conn.execute("SELECT * FROM treasure_packages WHERE id=? AND campaign_id=?",
                           (package_id, campaign_id)).fetchone()
        if row is None:  # deleted since the allocation page: award without the link
            return None
        contents = {"xp": row["xp"], "coins": json.loads(row["coins"]), "lines": json.loads(row["lines"])}
        return {"id": row["id"], "name": row["name"], "keep": bool(row["keep"]), "note": row["note"],
                "leftovers": package_leftovers(contents, allocations, stash_allocation)}

    @staticmethod
    def _public_recipient(recipient):
        return {k: recipient[k] for k in ("assignment_id", "character_id", "name", "revision", "details") if k in recipient}

    def _public_preview(self, operation_id, campaign_id, expires_at, payload):
        return {"id": operation_id, "operation_id": operation_id, "campaign_id": campaign_id,
                "expires_at": expires_at, "session_label": payload["session_label"], "reason": payload["reason"],
                "actor": payload["actor"], "recipients": [self._public_recipient(r) for r in payload["recipients"]],
                "stash": {"details": payload["stash"]["details"]} if payload.get("stash") else None,
                "package": ({k: payload["package"][k] for k in ("id", "name", "keep", "leftovers")}
                            if payload.get("package") else None),
                "source": payload.get("source"),
                "pending_treasure": payload.get("pending_treasure"),
                "divide_haul": payload.get("divide_haul")}

    def _preview_row(self, conn, campaign, uid, operation_id):
        row = conn.execute("SELECT * FROM award_previews WHERE id=? AND campaign_id=? AND actor_uid=?",
                           (operation_id, campaign["id"], uid)).fetchone()
        if row is None:
            raise CampaignError(409, "This preview is no longer available; prepare a new award.")
        if row["expires_at"] <= time.time() or row["campaign_revision"] != campaign["revision"]:
            raise CampaignError(409, "This preview has expired or campaign membership changed; prepare a new award.")
        return row

    def get_preview(self, campaign_id, uid, operation_id):
        with read_snapshot(self.database) as conn:
            campaign = self._referee(conn, campaign_id, uid)
            row = self._preview_row(conn, campaign, uid, operation_id)
            return self._public_preview(row["id"], campaign_id, row["expires_at"], json.loads(row["payload"]))

    def _announce(self, conn, campaign_id, uid, kind, payload, texts=None):
        """After commit: tell each recipient's owner what happened (disguised
        names — this is a player's view), and echo to the referee's tabs.  An
        award (or its reversal) that reached the party stash tells every member,
        once each: a recipient's owner hears their characters' sentences with
        the stash's sentence after them, everyone else the stash sentence alone."""
        from aose.web import live
        hub = getattr(self.database, "live_hub", None)
        deliveries, everyone, lines = [], [], []
        for recipient in payload["recipients"]:
            character_id = recipient["character_id"]
            everyone.append(character_id)
            text = (texts or {}).get(character_id) or operation_text(kind, payload, recipient)
            lines.append((recipient["owner_uid"], character_id, text))
        stash = payload.get("stash")
        if stash is None:
            for owner_uid, character_id, text in lines:
                deliveries.append((owner_uid, live.event(
                    text, campaign=campaign_id, characters=[character_id], mine=owner_uid == uid)))
            deliveries.append((uid, live.event("", campaign=campaign_id, characters=everyone, mine=True)))
        else:
            stash_line = stash_text(stash["details"], kind)
            for (member,) in conn.execute("SELECT uid FROM members WHERE campaign_id=? ORDER BY rowid",
                                          (campaign_id,)).fetchall():
                if member == uid:
                    continue
                owned = [(c, t) for owner_uid, c, t in lines if owner_uid == member]
                text = " ".join([*(t for _, t in owned), stash_line])
                deliveries.append((member, live.event(
                    text, campaign=campaign_id, characters=[c for c, _ in owned], kind="stash")))
            deliveries.append((uid, live.event("", campaign=campaign_id, characters=everyone,
                                               mine=True, kind="stash")))
        live.publish_after_commit(self.database, hub, deliveries)

    def _write_operation(self, conn, operation_id, campaign_id, uid, kind, payload, reverses_id=None,
                         texts=None):
        conn.execute("""INSERT INTO operations(id,campaign_id,actor_uid,kind,created_at,session_label,reason,payload,reverses_id)
                        VALUES (?,?,?,?,?,?,?,?,?)""", (operation_id, campaign_id, uid, kind, int(time.time()),
                        payload.get("session_label", ""), payload.get("reason", ""), _json(payload), reverses_id))
        for recipient in payload["recipients"]:
            before = CharacterSpec.model_validate(recipient["before_spec"])
            after = CharacterSpec.model_validate(recipient["after_spec"])
            changed = conn.execute("UPDATE characters SET spec=?,revision=revision+1 WHERE id=? AND revision=?",
                                   (after.model_dump_json(), recipient["character_id"], recipient["revision"]))
            if changed.rowcount != 1:
                raise CampaignError(409, "A recipient changed; prepare a new action.")
            conn.execute("""INSERT INTO operation_recipients(operation_id,character_id,owner_uid,name,before_spec,after_spec,post_revision,details)
                            VALUES (?,?,?,?,?,?,?,?)""", (operation_id, recipient["character_id"], recipient["owner_uid"], recipient["name"],
                            before.model_dump_json(), after.model_dump_json(), recipient["revision"] + 1, _json(recipient["details"])))
        stash = payload.get("stash")
        if stash is not None:
            before = PartyStash.model_validate(stash["before"])
            after = PartyStash.model_validate(stash["after"])
            save_stash(conn, campaign_id, after, stash["revision"])
            conn.execute("""INSERT INTO operation_stash(operation_id,campaign_id,before_contents,after_contents,post_revision,details)
                            VALUES (?,?,?,?,?,?)""", (operation_id, campaign_id, before.model_dump_json(),
                            after.model_dump_json(), stash["revision"] + 1, _json(stash["details"])))
            if kind == "reversal":
                summary = "reversed an award to the party stash"
            else:  # disguised names: players read the log
                summary = "awarded " + (", ".join(_award_pieces(stash["details"])) or "nothing")
            log_stash(conn, campaign_id, "The referee", summary)
        self._announce(conn, campaign_id, uid, kind, payload, texts)
        return self._receipt(conn, conn.execute("SELECT * FROM operations WHERE id=?", (operation_id,)).fetchone(), uid)

    def confirm(self, campaign_id, uid, operation_id, save_leftovers=False):
        with self.database.transaction() as conn:
            campaign = self._referee(conn, campaign_id, uid)
            existing = self._existing(conn, operation_id, campaign_id, uid, "award")
            if existing is not None:
                return existing
            row = self._preview_row(conn, campaign, uid, operation_id)
            payload = json.loads(row["payload"])
            canonical_rules = RuleSet.model_validate_json(campaign["ruleset"])
            for recipient in payload["recipients"]:
                current = self._assignment(conn, campaign_id, recipient["assignment_id"], status=409)
                if current["id"] != recipient["character_id"] or current["revision"] != recipient["revision"]:
                    raise CampaignError(409, "A recipient changed; prepare a new award.")
                spec = load_pinned(current["spec"], self.data)
                if spec.model_dump(mode="json") != recipient["before_spec"]:
                    raise CampaignError(409, "A recipient changed; prepare a new award.")
                try:
                    for grant in recipient["allocation"]["grants"]:
                        try:
                            AcquisitionLine.model_validate(grant)
                        except ValidationError:
                            raise CampaignError(409, "This preview is out of date; prepare a new award.") from None
                        self._validate_grant(spec, grant, canonical_rules)
                    validate_campaign_acquisitions(
                        spec, CharacterSpec.model_validate(recipient["after_spec"]), spec.ruleset, self.data,
                        canonical_rules=canonical_rules,
                        grandfathered_items=json.loads(current["grandfathered_items"]))
                except CampaignError as error:
                    if error.status == 409:
                        raise
                    raise CampaignError(409, "Recipient content eligibility changed; prepare a new award.") from error
                except (ValueError, KeyError, TypeError) as error:
                    raise CampaignError(409, "Recipient content eligibility changed; prepare a new award.") from error
            stash = payload.get("stash")
            if stash is not None and _empty_lot(stash["allocation"]):
                # A preview stored before empty stash parts were dropped.
                if not payload["recipients"]:
                    raise CampaignError(409, "This preview is out of date; prepare a new award.")
                payload["stash"] = stash = None
            if stash is not None:
                current, revision = load_stash(conn, campaign_id)
                if revision != stash["revision"] or current.model_dump(mode="json") != stash["before"]:
                    raise CampaignError(409, "The party stash changed; prepare a new award.")
                context = acquire.award_context(canonical_rules, self.data)
                for grant in stash["allocation"]["grants"]:
                    try:
                        line = AcquisitionLine.model_validate(grant)
                    except ValidationError:
                        raise CampaignError(409, "This preview is out of date; prepare a new award.") from None
                    try:
                        acquire.validate(line, self.data, context, "add")
                    except (ValueError, KeyError, TypeError) as error:  # AcquisitionError too
                        raise CampaignError(409, "Party stash content eligibility changed; prepare a new award.") from error
            package = payload.get("package")
            current_package = None
            if package is not None:  # a deleted package needs nothing marked
                current_package = conn.execute(
                    "SELECT keep,status FROM treasure_packages WHERE id=? AND campaign_id=?",
                    (package["id"], campaign_id)).fetchone()
                if current_package is not None and not current_package["keep"] \
                        and current_package["status"] == "awarded":
                    raise CampaignError(409, "This package has already been awarded.")
            source = payload.get("source") or {}
            haul_ids = (source.get("haul_ids") or [] if source.get("kind") == "town"
                        else [source["haul_id"]] if source.get("kind") == "treasure" else [])
            revisions = source.get("haul_revisions") or {}
            for haul_id in haul_ids:
                haul = conn.execute("SELECT status,revision FROM treasure_hauls WHERE id=? AND campaign_id=?",
                                    (haul_id, campaign_id)).fetchone()
                if haul is None:
                    raise CampaignError(409, "This treasure was deleted; prepare a new award.")
                if haul["status"] != "pending":
                    raise CampaignError(409, "This treasure's XP has already been awarded.")
                if haul_id in revisions and revisions[haul_id] != haul["revision"]:
                    # Edited (or a timeline cell changed) since it was priced.
                    raise CampaignError(409, "This treasure changed; prepare a new award.")
            divided = payload.get("divide_haul")
            if divided:
                self._divisible_haul(conn, campaign_id, divided["id"], status=409)
            fight = source.get("encounter_id") if source.get("kind") == "monsters" else None
            if fight:  # immediate Monster XP for one fight: it ends now
                from aose.campaigns.sessions import claim_encounter
                claim_encounter(conn, campaign_id, fight)
            closing = (source.get("kind") == "town" and source.get("close_adventure")
                       and source.get("adventure_id"))
            if closing:
                # Back in town ends the adventure's open session too (reversal reopens it).
                source["ended_sessions"] = [r["id"] for r in conn.execute(
                    "SELECT id FROM play_sessions WHERE campaign_id=? AND adventure_id=? AND status='open'",
                    (campaign_id, source["adventure_id"]))]
                payload["source"] = source
            result = self._write_operation(conn, operation_id, campaign_id, uid, "award", payload)
            conn.execute("DELETE FROM award_previews WHERE id=?", (operation_id,))
            now = int(time.time())
            for haul_id in haul_ids:
                conn.execute("UPDATE treasure_hauls SET status='awarded',awarded_operation_id=?,"
                             "revision=revision+1,updated_at=? WHERE id=?", (operation_id, now, haul_id))
            if closing:
                conn.execute("UPDATE adventures SET status='closed',closed_operation_id=?,"
                             "revision=revision+1,updated_at=? WHERE id=? AND campaign_id=? AND status='open'",
                             (operation_id, now, source["adventure_id"], campaign_id))
                for session_id in source["ended_sessions"]:
                    conn.execute("UPDATE play_sessions SET status='ended',ended_at=?,revision=revision+1 "
                                 "WHERE id=? AND campaign_id=? AND status='open'", (now, session_id, campaign_id))
            if fight:
                from aose.campaigns.sessions import set_ended
                set_ended(conn, campaign_id, fight, {**(source.get("outcome") or {}), "operation_id": operation_id})
            if divided:
                conn.execute("UPDATE treasure_hauls SET divided_operation_id=?,revision=revision+1,"
                             "updated_at=? WHERE id=?", (operation_id, now, divided["id"]))
            treasure = payload.get("pending_treasure")
            if treasure:  # the loot lands now; its XP waits for the return to base
                conn.execute("INSERT INTO treasure_hauls(id,campaign_id,name,note,participants,entries,status,"
                             "found_operation_id,revision,created_at,updated_at,adventure_id) "
                             "VALUES (?,?,?,'',?,?,'pending',?,1,?,?,?)",
                             (uuid.uuid4().hex, campaign_id, treasure["name"], _json(treasure["participants"]),
                              _json(treasure["entries"]), operation_id, now, now,
                              open_adventure_id(conn, campaign_id)))
            if current_package is not None and not current_package["keep"]:
                conn.execute("UPDATE treasure_packages SET status='awarded',awarded_operation_id=?,"
                             "revision=revision+1,updated_at=? WHERE id=?",
                             (operation_id, int(time.time()), package["id"]))
            if (package is not None and save_leftovers and not package["keep"]
                    and (current_package is None or not current_package["keep"])):
                # One-off at preview and still one-off now (or deleted): the
                # leftovers and name were fixed at preview (the offer the
                # referee saw); a later edit or deletion does not change them.
                left = package["leftovers"]
                if left["xp"] or left.get("coins") or left.get("lines"):
                    from aose.campaigns.packages import insert_package
                    insert_package(conn, campaign_id, name="Rest of " + package["name"],
                                   note=package.get("note", ""), xp=left["xp"],
                                   coins=left.get("coins", {}), lines=left.get("lines", []), keep=False)
            return result

    def health(self, campaign_id, uid, assignment_id, action, amount, revision, operation_id, reason=""):
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            return self.health_in(conn, campaign_id, uid, assignment_id, action, amount,
                                  operation_id, reason=reason, revision=revision)

    def health_in(self, conn, campaign_id, uid, assignment_id, action, amount, operation_id,
                  reason="", revision=None, target=None):
        """A referee's HP change inside the caller's transaction (who has
        checked the referee). ``revision`` None takes the character as it is
        now (the encounter tracker, which shows live HP). ``target`` is None
        for the character itself, ``("retainer", id)`` for one of its
        retainers (the same death rules on the retainer's spec) or
        ``("animal", instance_id)`` for one of its animals (damage, heal and
        set only, between 0 and the animal's hit points); the receipt then
        names the target and its hit points under ``details.target``."""
        operation_id = _text(operation_id, "Operation ID", 200, True)
        existing = self._existing(conn, operation_id, campaign_id, uid, "health")
        if existing is not None:
            return existing
        if conn.execute("SELECT 1 FROM award_previews WHERE id=?", (operation_id,)).fetchone():
            raise CampaignError(409, "This operation ID is already used by an award preview.")
        _integer(amount, "Health amount")
        reason = _text(reason, "Reason")
        if action not in _HEALTH_ACTIONS:
            raise CampaignError(400, "Choose damage, subdual damage, heal, magical heal, set HP, clear subdual, or undo death.")
        row = self._assignment(conn, campaign_id, assignment_id)
        if revision is not None:
            _integer(revision, "Character revision", 1)
            if row["revision"] != revision:
                raise CampaignError(409, "This character changed; refresh before changing HP.")
        before = load_pinned(row["spec"], self.data)
        after = before.model_copy(deep=True)
        target_details = None
        if target is None:
            subject = after
        elif target[0] == "retainer":
            subject = next((r.spec for r in after.retainers if r.id == target[1]), None)
            if subject is None:
                raise CampaignError(409, "That retainer is no longer with the character; reload the page.")
            target_details = {"kind": "retainer", "id": target[1], "name": subject.name,
                              "hp": {"before": hp.current_hp(subject, self.data)}}
        elif target[0] == "animal":
            if action not in ("damage", "heal", "set"):
                raise CampaignError(400, "An animal's hit points can only be damaged, healed or set.")
            index = next((i for i, a in enumerate(after.animals) if a.instance_id == target[1]), None)
            if index is None:
                raise CampaignError(409, "That animal is no longer with the character; reload the page.")
            animal = after.animals[index]
            catalog = catalog_item(animal, self.data)
            top = getattr(catalog, "hp", 0) or 0
            if top <= 0:
                raise CampaignError(409, "That animal has no stat block to track; see the sheet.")
            hp_before = max(0, top - animal.hp_damage)
            damage = {"damage": min(top, animal.hp_damage + amount),
                      "heal": max(0, animal.hp_damage - amount),
                      "set": top - max(0, min(top, amount))}[action]
            after.animals[index] = animal.model_copy(update={"hp_damage": damage})
            target_details = {"kind": "animal", "id": target[1],
                              "name": animal.name or getattr(catalog, "name", "animal"),
                              "hp": {"before": hp_before, "after": max(0, top - damage)}}
            subject = None
        else:
            raise CampaignError(400, "Unknown target.")
        if subject is not None:
            try:
                _HEALTH_ACTIONS[action](subject, self.data, amount)
            except death.DeathError as e:
                raise CampaignError(400, str(e))
            if target_details is not None:
                target_details["hp"]["after"] = hp.current_hp(subject, self.data)
        actor = conn.execute("SELECT display_name FROM members WHERE campaign_id=? AND uid=?", (campaign_id, uid)).fetchone()
        recipient = self._recipient(row, before, after, {})
        if target_details is not None:
            recipient["details"]["target"] = target_details
        payload = {"actor": actor["display_name"], "reason": reason, "session_label": "", "action": action,
                   "amount": amount, "recipients": [recipient]}
        return self._write_operation(conn, operation_id, campaign_id, uid, "health", payload)

    def training(self, campaign_id, uid, assignment_id, class_id, action, revision, operation_id,
                 weeks=None, mentor=True, mentor_name="", reason=""):
        """Referee-only training actions (Training rule, PB p91): ``start``
        (with the referee's weeks, or a 1d4 roll when ``weeks`` is None),
        ``set_weeks`` (the referee's call on the base time) and ``abandon``."""
        from aose.engine import training as _training
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            operation_id = _text(operation_id, "Operation ID", 200, True)
            existing = self._existing(conn, operation_id, campaign_id, uid, "training")
            if existing is not None:
                return existing
            if conn.execute("SELECT 1 FROM award_previews WHERE id=?", (operation_id,)).fetchone():
                raise CampaignError(409, "This operation ID is already used by an award preview.")
            _integer(revision, "Character revision", 1)
            if weeks is not None:
                _integer(weeks, "Weeks", 1, _training.MAX_WEEKS)
            reason = _text(reason, "Reason")
            row = self._assignment(conn, campaign_id, assignment_id)
            if row["revision"] != revision:
                raise CampaignError(409, "This character changed; refresh before changing training.")
            before = load_pinned(row["spec"], self.data)
            after = before.model_copy(deep=True)
            try:
                if action == "start":
                    _training.start_training(after, self.data, class_id, mentor=mentor,
                                             mentor_name=mentor_name, weeks=weeks)
                elif action == "set_weeks":
                    if weeks is None:
                        raise CampaignError(400, "Give the number of weeks.")
                    _training.set_weeks(after, self.data, class_id, weeks)
                elif action == "abandon":
                    _training.abandon_training(after, self.data, class_id)
                else:
                    raise CampaignError(400, "Choose start, set weeks or abandon.")
            except _training.TrainingError as e:
                raise CampaignError(400, str(e))
            actor = conn.execute("SELECT display_name FROM members WHERE campaign_id=? AND uid=?", (campaign_id, uid)).fetchone()
            payload = {"actor": actor["display_name"], "reason": reason, "session_label": "", "action": action,
                       "class_id": class_id, "recipients": [self._recipient(row, before, after, {})]}
            return self._write_operation(conn, operation_id, campaign_id, uid, "training", payload)

    def stronghold(self, campaign_id, uid, assignment_id, stronghold_id, action, revision,
                   operation_id, waived=None, reason="", delivery_months=None, buy=False):
        """Referee-only stronghold actions (PB p123-127): ``record`` a plan as
        built (no payment), ``remove`` a stronghold's record, ``waive``
        (``waived`` True/False) the engineers, ``approve`` a plan (with
        ``waived`` and ``delivery_months``, or ``buy`` to buy it outright), ``withdraw`` an approval,
        ``advance`` a month of building (paying the engineers from the
        character's coins), re-time the ``delivery``, or ``abandon`` it."""
        from aose.engine import strongholds as _strongholds
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            operation_id = _text(operation_id, "Operation ID", 200, True)
            existing = self._existing(conn, operation_id, campaign_id, uid, "stronghold")
            if existing is not None:
                return existing
            if conn.execute("SELECT 1 FROM award_previews WHERE id=?", (operation_id,)).fetchone():
                raise CampaignError(409, "This operation ID is already used by an award preview.")
            _integer(revision, "Character revision", 1)
            reason = _text(reason, "Reason")
            row = self._assignment(conn, campaign_id, assignment_id)
            if row["revision"] != revision:
                raise CampaignError(409, "This character changed; refresh before changing a stronghold.")
            before = CharacterSpec.model_validate_json(row["spec"])
            after = before.model_copy(deep=True)
            extra = {}
            try:
                st = _strongholds.get(after, stronghold_id)
                name = st.name
                if action == "record":
                    _strongholds.record_built(after, stronghold_id)
                elif action == "remove":
                    _strongholds.remove_stronghold(after, stronghold_id)
                elif action == "waive":
                    if waived is None:
                        raise CampaignError(400, "Say whether the engineers are waived.")
                    _strongholds.set_waiver(after, stronghold_id, waived, self.data)
                elif action == "approve":
                    if delivery_months is not None:
                        _integer(delivery_months, "Delivery months", 0, 60)
                    actor_row = conn.execute("SELECT display_name FROM members WHERE campaign_id=? AND uid=?",
                                             (campaign_id, uid)).fetchone()
                    extra["buy"] = bool(buy)
                    _strongholds.approve(after, stronghold_id, self.data, by=actor_row["display_name"],
                                         engineers_waived=bool(waived), delivery_months=delivery_months or 0,
                                         buy=bool(buy))
                elif action == "withdraw":
                    _strongholds.withdraw_approval(after, stronghold_id)
                elif action == "advance":
                    month = _strongholds.advance_month(after, stronghold_id, self.data)
                    extra["wages_gp"] = month.wages_gp
                elif action == "delivery":
                    if delivery_months is None:
                        raise CampaignError(400, "Say how many months delivery takes.")
                    _integer(delivery_months, "Delivery months", 0, 60)
                    _strongholds.set_delivery(after, stronghold_id, delivery_months)
                    extra["delivery_months"] = delivery_months
                elif action == "abandon":
                    _strongholds.abandon(after, stronghold_id, self.data)
                else:
                    raise CampaignError(400, "Choose a stronghold action.")
            except _strongholds.StrongholdError as e:
                raise CampaignError(400, str(e))
            actor = conn.execute("SELECT display_name FROM members WHERE campaign_id=? AND uid=?", (campaign_id, uid)).fetchone()
            payload = {"actor": actor["display_name"], "reason": reason, "session_label": "", "action": action,
                       "stronghold_id": stronghold_id, "stronghold": name, **extra,
                       "recipients": [self._recipient(row, before, after, {})]}
            return self._write_operation(conn, operation_id, campaign_id, uid, "stronghold", payload)

    def research(self, campaign_id, uid, assignment_id, custom_id, action, revision, operation_id,
                 level=None, fail_at_or_below=None, note="", reason=""):
        """Referee-only (PB p134, DPB p78): ``approve`` a player's new spell,
        setting its level and failure chance (at least the game's minimum)
        with a note, or ``decline`` it with a note. The approval names this
        referee, so it holds only in this campaign's records."""
        from aose.engine import custom_spells as _custom
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            operation_id = _text(operation_id, "Operation ID", 200, True)
            existing = self._existing(conn, operation_id, campaign_id, uid, "research")
            if existing is not None:
                return existing
            if conn.execute("SELECT 1 FROM award_previews WHERE id=?", (operation_id,)).fetchone():
                raise CampaignError(409, "This operation ID is already used by an award preview.")
            _integer(revision, "Character revision", 1)
            if level is not None:
                _integer(level, "Level", 1, 9)
            if fail_at_or_below is not None:
                _integer(fail_at_or_below, "Failure", 1, 1000)
            note = _text(note, "Note")
            reason = _text(reason, "Reason")
            row = self._assignment(conn, campaign_id, assignment_id)
            if row["revision"] != revision:
                raise CampaignError(409, "This character changed; refresh before ruling on a spell.")
            before = CharacterSpec.model_validate_json(row["spec"])
            after = before.model_copy(deep=True)
            actor = conn.execute("SELECT display_name FROM members WHERE campaign_id=? AND uid=?",
                                 (campaign_id, uid)).fetchone()
            try:
                if action == "approve":
                    cs = _custom.approve(after, self.data, custom_id, by=actor["display_name"],
                                         level=level, fail_at_or_below=fail_at_or_below, note=note)
                elif action == "decline":
                    cs = _custom.decline(after, custom_id, by=actor["display_name"], note=note)
                else:
                    raise CampaignError(400, "Choose approve or decline.")
            except _custom.CustomSpellError as e:
                raise CampaignError(400, str(e))
            payload = {"actor": actor["display_name"], "reason": reason, "session_label": "",
                       "action": action, "custom_id": custom_id, "spell": cs.name,
                       "level": cs.level, "fail_at_or_below": cs.fail_at_or_below,
                       "spell_level": self.data.game.terms.spell_level,
                       "recipients": [self._recipient(row, before, after, {})]}
            return self._write_operation(conn, operation_id, campaign_id, uid, "research", payload)

    def specialist(self, campaign_id, uid, assignment_id, instance_id, revision, operation_id,
                   wage_gp=None, reason=""):
        """Referee-only (PB p120): set a hire's negotiated wage per unit, or
        clear it back to the book's (``wage_gp`` None)."""
        from aose.engine import specialists as _specialists
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            operation_id = _text(operation_id, "Operation ID", 200, True)
            existing = self._existing(conn, operation_id, campaign_id, uid, "specialist")
            if existing is not None:
                return existing
            if conn.execute("SELECT 1 FROM award_previews WHERE id=?", (operation_id,)).fetchone():
                raise CampaignError(409, "This operation ID is already used by an award preview.")
            _integer(revision, "Character revision", 1)
            reason = _text(reason, "Reason")
            if wage_gp is not None:
                _integer(wage_gp, "Wage", 0, 10_000_000)
            row = self._assignment(conn, campaign_id, assignment_id)
            if row["revision"] != revision:
                raise CampaignError(409, "This character changed; refresh before changing a wage.")
            before = CharacterSpec.model_validate_json(row["spec"])
            after = before.model_copy(deep=True)
            try:
                if _specialists.get(after, instance_id).wage_gp == wage_gp:
                    raise CampaignError(400, "That is already the wage.")
                hired = _specialists.update(after, self.data, instance_id, wage_gp=wage_gp)
            except _specialists.SpecialistError as e:
                raise CampaignError(400, str(e))
            actor = conn.execute("SELECT display_name FROM members WHERE campaign_id=? AND uid=?", (campaign_id, uid)).fetchone()
            payload = {"actor": actor["display_name"], "reason": reason, "session_label": "",
                       "instance_id": instance_id, "specialist": _specialists.label_of(hired, self.data),
                       "wage_gp": wage_gp,
                       "recipients": [self._recipient(row, before, after, {})]}
            return self._write_operation(conn, operation_id, campaign_id, uid, "specialist", payload)

    def retainer_terms(self, campaign_id, uid, assignment_id, retainer_id, revision, operation_id,
                       wage_gp=None, share=None, reason="", offer=None):
        """Referee-only ("The referee should determine the rate of pay desired
        by potential retainers"): set a retainer's fee in gp a day and its
        share of treasure; in a game with wage offers (DPB p135), its
        ``offer``, read by the retainer's kind (a daily rate or a share)."""
        from aose.engine import retainer_pay
        from aose.engine.detail import gp_value
        terms = self.data.game.retainer_terms
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            operation_id = _text(operation_id, "Operation ID", 200, True)
            existing = self._existing(conn, operation_id, campaign_id, uid, "retainer_terms")
            if existing is not None:
                return existing
            if conn.execute("SELECT 1 FROM award_previews WHERE id=?", (operation_id,)).fetchone():
                raise CampaignError(409, "This operation ID is already used by an award preview.")
            _integer(revision, "Character revision", 1)
            reason = _text(reason, "Reason")
            offered = retainer_pay.offered_shares(self.data)
            chosen = None
            if terms.offers:
                chosen = terms.offer(offer)
                if chosen is None:
                    raise CampaignError(400, "Choose an offer.")
            else:
                wage_cp = _integer(wage_gp, "Fee", 0, 1_000_000) * 100
                if share not in offered:
                    raise CampaignError(400, retainer_pay.choose_share_text(offered))
            row = self._assignment(conn, campaign_id, assignment_id)
            if row["revision"] != revision:
                raise CampaignError(409, "This character changed; refresh before changing a retainer's pay.")
            before = CharacterSpec.model_validate_json(row["spec"])
            after = before.model_copy(deep=True)
            try:
                current = retainer_pay.get(after, retainer_id)
                if chosen is not None:
                    wage_cp, share = retainer_pay.offer_terms(current.spec, chosen)
                if (current.wage_cp, current.share) == (wage_cp, share):
                    raise CampaignError(400, "Those are already the terms.")
                hired = retainer_pay.set_terms(after, retainer_id, wage_cp=wage_cp, share=share,
                                               offered=offered)
            except retainer_pay.RetainerPayError as e:
                raise CampaignError(400, str(e))
            actor = conn.execute("SELECT display_name FROM members WHERE campaign_id=? AND uid=?", (campaign_id, uid)).fetchone()
            payload = {"actor": actor["display_name"], "reason": reason, "session_label": "",
                       "retainer_id": retainer_id, "retainer": retainer_pay.name_of(hired),
                       "wage_gp": gp_value(wage_cp), "share": share,
                       **({"offer": chosen.id} if chosen is not None else {}),
                       "recipients": [self._recipient(row, before, after, {})]}
            return self._write_operation(conn, operation_id, campaign_id, uid, "retainer_terms", payload)

    def retainer_promote(self, campaign_id, uid, assignment_id, retainer_id, revision, operation_id,
                         class_id="", offer=None, wage_gp=None, share=None, reason=""):
        """Referee-only (ruling A97; DPB p135: "The Referee may sometimes
        'promote' a long-serving retainer"): make a retainer whose stat block
        is promoted by the referee (townsfolk) a Level 1 adventurer of
        ``class_id``, and set its new terms in the same act: in a game with
        wage offers its ``offer`` (read as an adventurer's: a share), else a
        fee in gp a day and a share. The receipt shows the pay before and
        after."""
        from aose.engine import retainer_pay
        from aose.engine import retainers as retainers_engine
        from aose.engine.detail import gp_value
        terms = self.data.game.retainer_terms
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            operation_id = _text(operation_id, "Operation ID", 200, True)
            existing = self._existing(conn, operation_id, campaign_id, uid, "retainer_promote")
            if existing is not None:
                return existing
            if conn.execute("SELECT 1 FROM award_previews WHERE id=?", (operation_id,)).fetchone():
                raise CampaignError(409, "This operation ID is already used by an award preview.")
            _integer(revision, "Character revision", 1)
            reason = _text(reason, "Reason")
            offered = retainer_pay.offered_shares(self.data)
            chosen = None
            if terms.offers:
                chosen = terms.offer(offer)
                if chosen is None:
                    raise CampaignError(400, "Choose an offer.")
            else:
                wage_cp = _integer(wage_gp, "Fee", 0, 1_000_000) * 100
                if share not in offered:
                    raise CampaignError(400, retainer_pay.choose_share_text(offered))
            row = self._assignment(conn, campaign_id, assignment_id)
            if row["revision"] != revision:
                raise CampaignError(409, "This character changed; refresh before promoting a retainer.")
            before = CharacterSpec.model_validate_json(row["spec"])
            after = before.model_copy(deep=True)
            try:
                current = retainer_pay.get(after, retainer_id)
            except retainer_pay.RetainerPayError as e:
                raise CampaignError(400, str(e))
            name = retainer_pay.name_of(current)
            if not retainers_engine.referee_promotes(current, self.data):
                raise CampaignError(400, f"{name} is not promoted by the referee.")
            if class_id not in retainers_engine.promotion_class_ids(current, after, self.data):
                raise CampaignError(400, f"{name} cannot become a {class_id!r}.")
            try:
                retainers_engine.promote_to_class(current, class_id, self.data)
                if chosen is not None:
                    wage_cp, share = retainer_pay.offer_terms(current.spec, chosen)
                retainer_pay.set_terms(after, retainer_id, wage_cp=wage_cp, share=share,
                                       offered=offered)
            except (ValueError, retainer_pay.RetainerPayError) as e:
                raise CampaignError(400, str(e))
            actor = conn.execute("SELECT display_name FROM members WHERE campaign_id=? AND uid=?", (campaign_id, uid)).fetchone()
            payload = {"actor": actor["display_name"], "reason": reason, "session_label": "",
                       "retainer_id": retainer_id, "retainer": name,
                       "class_id": class_id, "class": self.data.classes[class_id].name,
                       "wage_gp": gp_value(wage_cp), "share": share,
                       **({"offer": chosen.id} if chosen is not None else {}),
                       "recipients": [self._recipient(row, before, after, {})]}
            return self._write_operation(conn, operation_id, campaign_id, uid, "retainer_promote", payload)

    def _receipt(self, conn, operation, uid, own_only=False):
        campaign = conn.execute("SELECT * FROM campaigns WHERE id=?", (operation["campaign_id"],)).fetchone()
        member = conn.execute("SELECT 1 FROM members WHERE campaign_id=? AND uid=?", (operation["campaign_id"], uid)).fetchone()
        referee = not own_only and member is not None and campaign["referee_uid"] == uid
        query = "SELECT * FROM operation_recipients WHERE operation_id=?"
        parameters = [operation["id"]]
        if not referee:
            query += " AND owner_uid=?"
            parameters.append(uid)
        rows = conn.execute(query + " ORDER BY rowid", parameters).fetchall()
        stash = None
        if not own_only and member is not None:  # the stash goes with campaign access
            row = conn.execute("SELECT details FROM operation_stash WHERE operation_id=?",
                               (operation["id"],)).fetchone()
            if row is not None:
                stash = json.loads(row["details"])
                if not referee:
                    stash = self._disguise_details(stash)
        if not rows and stash is None:  # nothing this reader may see
            raise CampaignError(404, "Receipt not found.")
        payload = json.loads(operation["payload"])
        result = {"id": operation["id"], "operation_id": operation["id"], "campaign_id": operation["campaign_id"],
                  "kind": operation["kind"], "created_at": operation["created_at"], "session_label": operation["session_label"],
                  "reason": operation["reason"], "actor": payload.get("actor", "Referee"), "reverses_id": operation["reverses_id"],
                  "recipients": [], "stash": stash}
        if referee and payload.get("package"):  # package names never reach players
            result["package"] = payload["package"]["name"]
        if payload.get("source"):  # how the XP was priced (monsters, treasure, town)
            result["source"] = (payload["source"] if referee
                                else _player_source(payload["source"], {
                                    r["assignment_id"] for r in payload["recipients"]
                                    if r["character_id"] in {row["character_id"] for row in rows}}))
            if not referee and payload["source"].get("player_reason"):
                result["reason"] = payload["source"]["player_reason"]
        if referee and payload.get("pending_treasure"):  # true item names: referee only
            result["pending_treasure"] = payload["pending_treasure"]
        recipient_metadata = {r["character_id"]: r for r in payload["recipients"]}
        for row in rows:
            metadata = recipient_metadata[row["character_id"]]
            details = json.loads(row["details"])
            if not referee:
                details = self._disguise_details(details)
            result["recipients"].append({"assignment_id": metadata["assignment_id"], "character_id": row["character_id"],
                                         "name": row["name"], "revision": row["post_revision"], "post_revision": row["post_revision"],
                                         "details": details})
        return result

    @staticmethod
    def _disguise_details(details):
        """Players see unidentified items only by their disguised name."""
        for entry in details.get("items", []):
            if entry.get("unidentified"):
                entry["name"] = entry.get("disguise", "Unidentified magic item")
                for key in ("catalog_id", "enchantment_id", "charges_max", "charges_remaining", "extra_modifiers"):
                    entry.pop(key, None)
        # Grant summaries: older receipts carry no names, so tolerate their absence.
        for entry in details.get("grants", []):
            if entry.get("unidentified"):
                entry["name"] = entry.get("disguise", "Unidentified magic item")
        return details

    def unidentified(self, campaign_id, uid, assignment_id):
        """Referee-only: the assignment's unidentified items with true names."""
        with read_snapshot(self.database) as conn:
            self._referee(conn, campaign_id, uid)
            row = self._assignment(conn, campaign_id, assignment_id)
            return _identify.unidentified_entries(load_pinned(row["spec"], self.data), self.data)

    def identify(self, campaign_id, uid, assignment_id, instance_id, revision, operation_id, reason=""):
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            operation_id = _text(operation_id, "Operation ID", 200, True)
            existing = self._existing(conn, operation_id, campaign_id, uid, "identify")
            if existing is not None:
                return existing
            if conn.execute("SELECT 1 FROM award_previews WHERE id=?", (operation_id,)).fetchone():
                raise CampaignError(409, "This operation ID is already used by an award preview.")
            _integer(revision, "Character revision", 1)
            instance_id = _text(instance_id, "Item", 200, True)
            reason = _text(reason, "Reason")
            row = self._assignment(conn, campaign_id, assignment_id)
            if row["revision"] != revision:
                raise CampaignError(409, "This character changed; refresh before identifying.")
            before = load_pinned(row["spec"], self.data)
            after = before.model_copy(deep=True)
            entry = next((e for e in _identify.unidentified_entries(before, self.data)
                          if e["instance_id"] == instance_id), None)
            try:
                _identify.identify(after, instance_id, self.data)
            except ValueError as error:
                raise CampaignError(400, str(error)) from error
            recipient = self._recipient(row, before, after, {})
            items = recipient["details"]["items"]
            if entry is not None and not any(i["instance_id"] == instance_id for i in items):
                # _details diffs only the PC's own collections; a retainer's
                # item still needs its line on the receipt.
                items.append({"kind": "identified", "name": entry["name"], "instance_id": instance_id,
                              "before_count": entry["count"], "after_count": entry["count"], "delta": 0})
            actor = conn.execute("SELECT display_name FROM members WHERE campaign_id=? AND uid=?", (campaign_id, uid)).fetchone()
            payload = {"actor": actor["display_name"], "reason": reason, "session_label": "",
                       "recipients": [recipient]}
            text = (f"The referee identified {recipient['name']}'s {entry['disguise']}: it is {entry['name']}."
                    if entry else f"The referee identified one of {recipient['name']}'s items.")
            return self._write_operation(conn, operation_id, campaign_id, uid, "identify", payload,
                                         texts={recipient["character_id"]: text})

    def receipt(self, operation_id, uid):
        with read_snapshot(self.database) as conn:
            row = conn.execute("SELECT * FROM operations WHERE id=?", (operation_id,)).fetchone()
            if row is None:
                raise CampaignError(404, "Receipt not found.")
            return self._receipt(conn, row, uid)

    def history(self, campaign_id, uid):
        with read_snapshot(self.database) as conn:
            campaign = require_campaign(conn, campaign_id, uid)
            query = "SELECT o.* FROM operations o WHERE o.campaign_id=?"
            parameters = [campaign_id]
            if campaign["referee_uid"] != uid:
                query += """ AND (EXISTS(SELECT 1 FROM operation_recipients r WHERE r.operation_id=o.id AND r.owner_uid=?)
                                  OR EXISTS(SELECT 1 FROM operation_stash s WHERE s.operation_id=o.id))"""
                parameters.append(uid)
            rows = conn.execute(query + " ORDER BY o.created_at DESC,o.rowid DESC", parameters).fetchall()
            return [self._receipt(conn, row, uid) for row in rows]

    def personal_history(self, uid):
        with read_snapshot(self.database) as conn:
            rows = conn.execute("""SELECT o.* FROM operations o WHERE EXISTS(
                SELECT 1 FROM operation_recipients r WHERE r.operation_id=o.id AND r.owner_uid=?)
                ORDER BY o.created_at DESC,o.rowid DESC""", (uid,)).fetchall()
            return [self._receipt(conn, row, uid, own_only=True) for row in rows]

    def reverse(self, campaign_id, uid, operation_id, reversal_id):
        with self.database.transaction() as conn:
            self._referee(conn, campaign_id, uid)
            reversal_id = _text(reversal_id, "Reversal ID", 200, True)
            existing = self._existing(conn, reversal_id, campaign_id, uid, "reversal")
            if existing is not None:
                if existing["reverses_id"] != operation_id:
                    raise CampaignError(409, "This reversal ID has already been used.")
                return existing
            if conn.execute("SELECT 1 FROM award_previews WHERE id=?", (reversal_id,)).fetchone():
                raise CampaignError(409, "This operation ID is already used by an award preview.")
            operation = conn.execute("SELECT * FROM operations WHERE id=? AND campaign_id=?", (operation_id, campaign_id)).fetchone()
            if operation is None:
                raise CampaignError(404, "Award not found.")
            if operation["kind"] != "award":
                raise CampaignError(409, "Only awards can be reversed.")
            found = conn.execute("SELECT status FROM treasure_hauls WHERE campaign_id=? AND found_operation_id=?",
                                 (campaign_id, operation_id)).fetchall()
            if any(h["status"] == "awarded" for h in found):
                raise CampaignError(409, "This treasure's XP has been awarded; reverse that treasure XP award first.")
            if conn.execute("SELECT 1 FROM operations WHERE reverses_id=?", (operation_id,)).fetchone():
                raise CampaignError(409, "This award has already been reversed.")
            original = json.loads(operation["payload"])
            records = conn.execute("SELECT * FROM operation_recipients WHERE operation_id=? ORDER BY rowid", (operation_id,)).fetchall()
            metadata = {r["character_id"]: r for r in original["recipients"]}
            recipients = []
            for record in records:
                source = metadata[record["character_id"]]
                current = self._assignment(conn, campaign_id, source["assignment_id"], status=409)
                if current["id"] != record["character_id"] or current["revision"] != record["post_revision"]:
                    raise CampaignError(409, "A recipient changed after this award; automatic reversal is unavailable.")
                before = load_pinned(current["spec"], self.data)
                if before != load_pinned(record["after_spec"], self.data):
                    raise CampaignError(409, "A recipient changed after this award; automatic reversal is unavailable.")
                after = load_pinned(record["before_spec"], self.data)
                recipients.append(self._recipient(current, before, after, {}))
            stash = None
            record = conn.execute("SELECT * FROM operation_stash WHERE operation_id=?", (operation_id,)).fetchone()
            if record is not None:
                # Any later deposit or withdrawal leaves the stash at another
                # revision (or other contents): refuse rather than guess.
                before, revision = load_stash(conn, campaign_id)
                if (revision != record["post_revision"]
                        or before != PartyStash.model_validate_json(record["after_contents"])):
                    raise CampaignError(409, "The party stash changed after this award; automatic reversal is unavailable.")
                after = PartyStash.model_validate_json(record["before_contents"])
                allocation = {"coins": {}, "grants": []}
                stash = {"revision": revision, "before": before.model_dump(mode="json"),
                         "after": after.model_dump(mode="json"), "allocation": allocation,
                         "details": self._stash_details(before, after, allocation)}
            actor = conn.execute("SELECT display_name FROM members WHERE campaign_id=? AND uid=?", (campaign_id, uid)).fetchone()
            payload = {"actor": actor["display_name"], "session_label": operation["session_label"],
                       "reason": "Reversal of award " + operation_id, "recipients": recipients,
                       "stash": stash}
            result = self._write_operation(conn, reversal_id, campaign_id, uid, "reversal", payload,
                                           reverses_id=operation_id)
            conn.execute("UPDATE treasure_packages SET status='ready',awarded_operation_id=NULL,"
                         "revision=revision+1,updated_at=? WHERE campaign_id=? AND awarded_operation_id=?",
                         (int(time.time()), campaign_id, operation_id))
            conn.execute("DELETE FROM treasure_hauls WHERE campaign_id=? AND found_operation_id=? "
                         "AND status='pending'", (campaign_id, operation_id))
            conn.execute("UPDATE treasure_hauls SET status='pending',awarded_operation_id=NULL,"
                         "revision=revision+1,updated_at=? WHERE campaign_id=? AND awarded_operation_id=?",
                         (int(time.time()), campaign_id, operation_id))
            # A divided haul stays: only the link to this award goes.
            conn.execute("UPDATE treasure_hauls SET divided_operation_id=NULL,revision=revision+1,"
                         "updated_at=? WHERE campaign_id=? AND divided_operation_id=?",
                         (int(time.time()), campaign_id, operation_id))
            # An adventure this award closed reopens, unless another has opened
            # since (one open adventure at a time): then only the link goes.
            other_open = conn.execute("SELECT 1 FROM adventures WHERE campaign_id=? AND status='open'",
                                      (campaign_id,)).fetchone()
            reopened = conn.execute("UPDATE adventures SET status=?,closed_operation_id=NULL,revision=revision+1,"
                                    "updated_at=? WHERE campaign_id=? AND closed_operation_id=?",
                                    ("closed" if other_open else "open", int(time.time()), campaign_id,
                                     operation_id)).rowcount
            source = original.get("source") or {}
            if reopened and not other_open:
                # The session Back in town ended reopens too, unless another is open.
                for session_id in source.get("ended_sessions") or []:
                    if conn.execute("SELECT 1 FROM play_sessions WHERE campaign_id=? AND status='open'",
                                    (campaign_id,)).fetchone():
                        break
                    conn.execute("UPDATE play_sessions SET status='open',ended_at=NULL,revision=revision+1 "
                                 "WHERE id=? AND campaign_id=?", (session_id, campaign_id))
            if source.get("kind") == "monsters" and source.get("encounter_id"):
                # The fight this award paid runs again (End fight can price it anew).
                conn.execute("UPDATE encounters SET status='running',outcome='{}',updated_at=? "
                             "WHERE id=? AND campaign_id=? AND status='ended' "
                             "AND json_extract(outcome,'$.operation_id')=?",
                             (int(time.time()), source["encounter_id"], campaign_id, operation_id))
            return result


_PLAYER_SOURCE_KEYS = ("kind", "division", "total", "each", "leftover", "partial_pct", "subtotal")


def _player_source(source: dict, assignment_ids: set) -> dict:
    """What a player may read of how an award was priced: never haul names,
    per-haul totals or treasure and magic item figures (they reveal gem
    appraisals and unidentified magic items), and only their own shares."""
    public = {k: source[k] for k in _PLAYER_SOURCE_KEYS if k in source}
    if isinstance(source.get("shares"), dict):
        public["shares"] = {k: n for k, n in source["shares"].items()
                            if k.split(":")[1] in assignment_ids}
    elif "shares" in source:
        public["shares"] = source["shares"]
    return public


def _award_pieces(details) -> list[str]:
    """What an award gave, as a player may read it (names already disguised)."""
    pieces = []
    xp = sum(entry.get("delta", 0) for entry in details.get("xp", []))
    if xp:
        pieces.append(f"{xp:,} XP")
    for retainer in details.get("retainers", []):
        gained = sum(entry.get("delta", 0) for entry in retainer.get("xp", []))
        if gained:
            pieces.append(f"{gained:,} XP for {retainer['name']}")
        coins = [f"{n:,} {d}" for d, n in (retainer.get("coins") or {}).items() if n > 0]
        if coins:
            pieces.append(f"{' and '.join(coins)} for {retainer['name']}'s share")
    for denom, amount in details.get("coins", {}).items():
        if amount > 0:
            pieces.append(f"{amount:,} {denom}")
    for entry in details.get("items", []):
        if entry.get("delta", 0) > 0:
            name = (entry.get("disguise", "an unidentified item") if entry.get("unidentified")
                    else entry.get("name") or "an item")
            if entry.get("kind") == "possession" and name.endswith("."):
                name = name[:-1]  # its own full stop would land mid-sentence
            pieces.append(f"{name} ×{entry['delta']}" if entry["delta"] > 1 else name)
    return pieces


def _empty_lot(allocation) -> bool:
    """True when a lot (the stash's part of an award) gives nothing."""
    return not any(allocation.get("coins", {}).values()) and not allocation.get("grants")


def _sentence(text: str) -> str:
    """End ``text`` with a period unless it already ends a sentence (a
    possession's own text may end with "!" or "?")."""
    return text if text.endswith((".", "!", "?")) else text + "."


def stash_text(details, kind: str = "award") -> str:
    """One sentence for a member about an award (or its reversal) to the party stash."""
    if kind == "reversal":
        return "The referee reversed an award to the party stash."
    pieces = _award_pieces(details)
    return (f"The referee put {', '.join(pieces)} in the party stash." if pieces
            else "The referee updated the party stash.")


def operation_text(kind: str, payload: dict, recipient: dict) -> str:
    """One line for a recipient's owner about a referee operation."""
    name, details = recipient["name"], recipient["details"]
    if kind == "award":
        pieces = _award_pieces(details)
        return (_sentence(f"The referee awarded {name} {', '.join(pieces)}") if pieces
                else f"The referee updated {name}.")
    if kind == "health":
        after = details.get("hp", {}).get("after")
        target = details.get("target")
        if target:  # one of the character's retainers or animals
            name, after = f"{target['name']} ({name})", target["hp"]["after"]
        amount = payload.get("amount")
        action = payload.get("action")
        if action == "damage":
            return f"The referee dealt {amount} damage to {name} — now {after} HP."
        if action == "heal":
            return f"The referee healed {name} {amount} HP — now {after} HP."
        if action == "damage_subdual":
            total = details.get("subdual", {}).get("after")
            return f"The referee dealt {amount} subdual damage to {name} — now {total} subdual."
        if action == "clear_subdual":
            return f"The referee cleared {name}'s subdual damage."
        return f"The referee set {name}'s hit points to {after}."
    if kind == "training":
        entry = next(iter(details.get("training", [])), None)
        after = (entry or {}).get("after")
        cls = (entry or {}).get("name", "")
        if after is None:
            return f"The referee ended {name}'s {cls} training."
        total = after["weeks"] if after["mentor"] else after["weeks"] * 2
        return f"The referee set {name}'s {cls} training to {total} weeks."
    if kind == "stronghold":
        where = payload.get("stronghold") or "a stronghold"
        action = payload.get("action")
        if action == "record":
            return f"The referee recorded {name}'s {where} as built."
        if action == "remove":
            return f"The referee removed {name}'s {where}."
        entry = next(iter(details.get("strongholds", [])), None)
        after = (entry or {}).get("after") or {}
        if action == "approve":
            if payload.get("buy"):
                return f"The referee approved buying {name}'s {where} outright."
            return f"The referee approved the plan for {name}'s {where}."
        if action == "withdraw":
            return f"The referee withdrew approval of {name}'s {where}."
        if action == "abandon":
            return f"The referee abandoned building {name}'s {where}; nothing is refunded."
        if action == "delivery":
            months = payload.get("delivery_months", after.get("delivery_months", 0))
            return (f"The referee set delivery for {name}'s {where} to "
                    f"{months} month{'s' if months != 1 else ''}.")
        if action == "advance":
            wages = payload.get("wages_gp") or 0
            paid = f" {wages:,}gp in engineers' wages paid." if wages else ""
            if after.get("status") == "complete":
                return f"{name}'s {where} is complete.{paid}"
            if after.get("days_done"):
                return (f"The referee advanced building {name}'s {where}: day {after['days_done']} "
                        f"of {after.get('days_total')}.{paid}")
            return f"The referee advanced building {name}'s {where}: materials are on their way."
        if action == "waive":
            waived = ((entry or {}).get("after") or {}).get("engineers_waived")
            return (f"The referee waived the engineers for {name}'s {where}." if waived
                    else f"The referee restored the engineers for {name}'s {where}.")
        return f"The referee updated {name}'s {where}."
    if kind == "research":
        spell = payload.get("spell") or "a spell"
        if payload.get("action") == "approve":
            return (f"The referee approved {name}'s new spell {spell} at "
                    f"{payload.get('spell_level', 'level')} {payload.get('level')}.")
        return f"The referee declined {name}'s new spell {spell}."
    if kind == "specialist":
        who = payload.get("specialist") or "a specialist"
        wage = payload.get("wage_gp")
        if wage is None:
            return f"The referee set {name}'s {who} back to the book wage."
        return f"The referee set {name}'s {who} to {wage:,}gp each."
    if kind in ("retainer_terms", "retainer_promote"):
        who = payload.get("retainer") or "a retainer"
        from aose.engine.detail import format_gp
        from aose.engine.retainer_pay import SHARE_LABEL
        wage = payload.get("wage_gp") or 0
        fee = f"{format_gp(wage)}gp a day" if wage else "no fee"
        share_id = payload.get("share")
        share = ("no share" if share_id == "none"
                 else f"a {SHARE_LABEL[share_id]}" if share_id in SHARE_LABEL else "a share")
        if kind == "retainer_promote":
            cls = payload.get("class") or "a class"
            return (f"The referee promoted {name}'s retainer {who} to a {cls}: "
                    f"{fee} and {share} of treasure.")
        return f"The referee set the pay of {name}'s retainer {who}: {fee} and {share} of treasure."
    if kind == "reversal":
        return f"The referee reversed an award to {name}."
    return f"The referee updated {name}."
