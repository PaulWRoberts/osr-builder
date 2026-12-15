"""Shop helpers: starting-gold rolls, category-grouped item listings, and the
buy/remove mutations that pair a price change with an inventory change.

The page templates are data-driven: ``shop_categories(data)`` returns whatever
categories are present in ``data.items``, so dropping a new YAML file with a
new ``category`` value (e.g. ``mounts``) makes that group appear in the UI
automatically.
"""
from __future__ import annotations

import random
import uuid
from collections import Counter
from typing import TYPE_CHECKING, Literal, Optional

from pydantic import BaseModel, Field

from aose.engine.items import (
    catalog_item, damage_tip, damage_verb, effective_item, instance_price_cp, separate_stack,
    item_weight_cn, repair_by, repair_cost_cp, unit_bundle,
)
from aose.data.loader import GameData
from aose.engine.currency import RATES, DENOMINATIONS
from aose.engine.detail import DetailCard, item_card
from aose.engine.dice import roll
from aose.engine.slots import SlotFill
from aose.engine.sources import content_available
from aose.models.omit import OmitWhen
from aose.models import Animal, Container, ContainerInstance, Item, ItemInstance, RuleSet, Vehicle
from aose.models.storage import StorageLocation

if TYPE_CHECKING:
    from aose.engine.proficiency import WeaponAllowance


class MaterialOption(BaseModel):
    """One entry of a shop row's material drop-down (``id`` "" = steel)."""
    id: str
    name: str
    cost_gp: float          # one purchase in this material (copper-exact)
    bundle_count: int = 1   # units one purchase grants (material ammo: 1)
    weight_cn: int = 0      # one unit's weight in this material (mithral halves)
    default: bool = False
    wait: str | None = None  # made to order (DPB p119): text only


class ShopItem(BaseModel):
    id: str
    name: str
    category: str
    cost_gp: float
    weight_cn: int = 0
    magic: bool = False
    class_allowed: bool = True
    buyable: bool = True    # False: found, never sold (energy weapons as artefacts)
    bundle_count: int = 1
    default_count: int = 1
    # How an acquisition line of this item lands (set by ``acquire.catalog``):
    # one stack of ``count``, or ``count`` instances; and whether it may
    # arrive unidentified.
    stackable: bool = False
    identifiable: bool = False
    # Material drop-down (set by ``acquire.catalog``); empty = steel only.
    materials: list[MaterialOption] = Field(default_factory=list)
    # Slots one purchase takes under slot encumbrance (set by
    # ``acquire.catalog`` when the catalog's ``weight`` is "slots").
    slots: int | None = None
    detail: DetailCard | None = None


class ShopCategory(BaseModel):
    id: str
    name: str
    # Rarely bought (the game pack's ``shop_categories``): listed last, folded.
    rarely: bool = False
    # The weight column's note for the whole category, when its rows' own
    # weights don't count (OSE detailed: gear is one flat weight, PB p221).
    weight_note: str | None = None
    items: list[ShopItem]


class InventoryRow(BaseModel):
    id: str
    instance_id: str = ""        # ItemInstance.instance_id — empty for rows built without spec
    category: str = "item"       # "item" | "enchanted" — drives the action macro
    name: str
    description: str = ""        # catalog description (for the per-item detail modal)
    count: int
    weight_cn: int = 0          # per-unit weight; row total = count * weight_cn
    cost_gp: float = 0          # bundle price at today's material price (refund value)
    sell_gp: float = 0          # per-unit half price, copper-exact (may be 0 for cheap bundles)
    equippable: bool = False     # weapon / armour / shield → True
    class_allowed: bool = True   # False when the character's class can't use it
    equipped_count: int = 0     # how many copies currently equipped (legacy flat view)
    bundle_count: int = 1        # units the shop sells per purchase
    can_refund: bool = True      # True when count >= bundle_count
    can_off_hand: bool = False   # two_weapon rule on + eligible + weapon passes test
    off_hand_blocked: bool = False  # can_off_hand but off hand already occupied
    detail: DetailCard | None = None   # structured card for the inline expander
    material_id: str | None = None      # the instance's material (None = steel)
    condition: str = "intact"           # intact | bent | broken | destroyed
    destroyed: bool = False             # worthless, unequippable; stays listed
    damage_action: Literal["bend", "break", "destroy"] | None = None  # NEXT step's verb
    damage_tip: str = ""                # tooltip copy for that verb
    repair_cost_gp: float | None = None  # bent/broken only (current rules)
    repair_by: str | None = None         # unpriced repair by this specialist (gunsmith)
    whole_stack: bool = False   # moves/sells whole; only "use" takes part (a power cell)
    unlimited: bool = False     # never spent (a void cell)


class ContainerView(OmitWhen):
    """Per-instance container rendering data for the inventory partial."""
    omit_when = {"slot_fill": None}
    instance_id: str
    catalog_id: str
    name: str
    state: str   # "carried" or "stashed"
    capacity_cn: int | None
    used_cn: int                 # raw sum of contents weight (for capacity)
    weight_multiplier: float
    own_weight_cn: int
    effective_weight_cn: int     # own + int(multiplier * used_cn) when carried, else 0
    contents: list[InventoryRow]
    detail: DetailCard | None = None   # catalog item card for the per-container modal
    # Pointer-type items stowed in this container (location=container/<instance_id>)
    stowed_coins: list = Field(default_factory=list)       # CoinRow
    stowed_gems: list = Field(default_factory=list)        # GemRow
    stowed_jewellery: list = Field(default_factory=list)   # JewelleryRow
    stowed_magic: list = Field(default_factory=list)       # MagicItemView
    stowed_enchanted: list = Field(default_factory=list)   # EnchantedView
    stowed_ammo: list = Field(default_factory=list)        # AmmoRow
    stowed_spell_sources: list = Field(default_factory=list)  # SpellSourceView
    slot_fill: SlotFill | None = None   # slot mode only


class CoinRow(BaseModel):
    denom: str
    count: int


class OwnerCaps(BaseModel):
    """Per-inventory capabilities; templates gate on these (no per-owner branches)."""
    has_equipped: bool = False    # show Equipped subsection + label is "Carried"
    can_wield: bool = False       # inline/modal Equip on loose rows
    can_stash: bool = False       # offer Stash/Unstash
    class_filter_equip: bool = True  # PC filters by class; retainers do not
    bucket_label: str = "Carried"    # "Carried" or "Stowed"


class TopLevelGroup(BaseModel):
    """One inventory pane — Carried, Stashed, or a carrier/retainer."""
    kind: str                             # carried | stashed | animal | vehicle | retainer
    id: str | None = None                 # carrier/retainer instance_id; None for person buckets
    label: str                            # display name
    caps: OwnerCaps = Field(default_factory=OwnerCaps)
    has_equipped: bool = False
    equipped: list[InventoryRow] = Field(default_factory=list)
    # Rich equipped display for the live sheet pane. PC + retainers fill
    # equipped_attacks (AttackProfile); equipped_worn holds armour/shield rows
    # (EquippedRow); equipped_magic holds worn magic rows (MagicItemView).
    equipped_attacks: list = Field(default_factory=list)
    equipped_worn: list = Field(default_factory=list)
    equipped_magic: list = Field(default_factory=list)
    loose: list[InventoryRow] = Field(default_factory=list)
    coins: list[CoinRow] = Field(default_factory=list)
    treasure_gems: list = Field(default_factory=list)       # GemRow — list to avoid circular import
    treasure_jewellery: list = Field(default_factory=list)  # JewelleryRow
    containers: list[ContainerView] = Field(default_factory=list)
    magic_items: list = Field(default_factory=list)         # MagicItemView (unequipped)
    enchanted: list = Field(default_factory=list)           # MagicItemView (enchanted)
    spell_sources: list = Field(default_factory=list)       # SpellSourceView
    ammo: list = Field(default_factory=list)                # AmmoView


class InventoryView(BaseModel):
    """Three-state inventory split for the UI."""
    equipped: list[InventoryRow]   # items currently equipped (subset of "on person")
    carried: list[InventoryRow]    # on person but not equipped — contribute to weight
    stashed: list[InventoryRow]    # off-person stash — no weight contribution
    containers: list[ContainerView] = []


def roll_starting_gold(rng: Optional[random.Random] = None) -> int:
    """3d6 × 10 gp — the AOSE/B/X starting-gold standard.  Range: 30–180 gp."""
    return roll("3d6", rng) * 10


# Category headings that are not just the title-cased id.
_CATEGORY_LABELS = {"scrolls": "Scrolls and Grimoires"}


def _category_label(cid: str) -> str:
    """Pretty default for a category id; users can edit YAML to introduce
    new categories without touching code."""
    return _CATEGORY_LABELS.get(cid) or cid.replace("_", " ").title()


def shop_categories(data: GameData, ruleset: RuleSet | None = None,
                    include_magic: bool = True,
                    allowed_weapons: "WeaponAllowance | None" = None,
                    allowed_armor: "set[str] | str" = "all",
                    allow_shields: bool = True,
                    include_companions: bool = True) -> list[ShopCategory]:
    """Group every item in ``data.items`` by its ``category`` field, in the
    game pack's ``shop_categories`` order and labels.  Within a category, items are sorted by cost then name so
    the cheap stuff is at the top.  When ``ruleset`` is given, items from a
    disabled source are omitted.  ``include_magic=False`` drops magic items
    entirely (the wizard's buy-with-starting-gold shop); ``include_companions=False``
    drops animals and vehicles.  The allowance args
    mirror :func:`class_allows`; each emitted ``ShopItem`` carries the
    resulting ``class_allowed`` flag (non-equippable gear is always True)."""
    by_cat: dict[str, list[Item]] = {}
    for item in data.items.values():
        is_magic = getattr(item, "item_type", None) == "magic" or getattr(
            item, "magic", False
        )
        if not include_magic and is_magic:
            continue
        if not include_companions and isinstance(item, (Animal, Vehicle)):
            continue
        if ruleset is not None and not content_available(item, ruleset):
            continue
        by_cat.setdefault(item.category, []).append(item)

    out: list[ShopCategory] = []
    profile = {c.id: (n, c) for n, c in enumerate(data.game.shop_categories)}
    order = sorted(by_cat, key=lambda cid: (profile[cid][0], "") if cid in profile
                   else (len(profile), cid))
    for cid in order:
        items = sorted(by_cat[cid], key=lambda i: (i.cost_gp, i.name))
        out.append(ShopCategory(
            id=cid,
            name=profile[cid][1].label if cid in profile else _category_label(cid),
            rarely=cid in profile and profile[cid][1].rarely,
            items=[
                ShopItem(
                    id=i.id, name=i.name, category=i.category,
                    cost_gp=i.cost_gp, weight_cn=i.weight_cn,
                    magic=i.magic, bundle_count=_bundle_count(i),
                    default_count=_bundle_count(i),
                    class_allowed=class_allows(
                        i, allowed_weapons, allowed_armor, allow_shields),
                    detail=item_card(i, data.spells, variable_damage=bool(
                        ruleset and ruleset.variable_weapon_damage), ruleset=ruleset),
                )
                for i in items
            ],
        ))
    return out


def class_allows(item, allowed_weapons, allowed_armor, allow_shields) -> bool:
    """Whether the character's class may equip ``item`` given its weapon
    allowance (``None``: any) and armour set (or ``"all"``).  Non-equippable
    items are always True.

    Single source of truth for the *UI* equip-eligibility decision: consumed by
    both the mundane inventory rows (``_build_row``) and the enchanted/magic
    views (``enchanted_items_view``), so the two rendering paths can never
    diverge on what a class may wield.  (``equip()`` in ``equip.py`` is the
    server-side gate that backstops it.)"""
    from aose.engine.proficiency import allows_weapon, base_armor_id
    from aose.models import Armor, Weapon  # local to avoid circular import
    if isinstance(item, Weapon):
        return allows_weapon(allowed_weapons, item)
    if isinstance(item, Armor):
        if item.is_shield:
            return allow_shields
        return allowed_armor == "all" or base_armor_id(item) in allowed_armor
    return True


def _build_row(item_id: str, count: int, data: GameData,
               allowed_weapons: "WeaponAllowance | None" = None,
               allowed_armor: "set[str] | str" = "all",
               allow_shields: bool = True,
               two_weapon: bool = False, eligible: bool = False,
               off_full: bool = False, *, inst: ItemInstance | None = None,
               ruleset: RuleSet) -> InventoryRow:
    """One inventory row.  Given the ``inst`` it shows, the row reads the item
    through the front door: its material and condition name and describe it
    ("Bronze Sword (bent)", mithral weight) and its material price under
    ``ruleset`` prices it.  The row shows the mundane item: an enchantment (which
    may be unidentified) is left to the enchanted views."""
    from aose.engine.equip import off_hand_eligible
    from aose.models import Armor, Weapon  # local to avoid circular import
    if inst is None:
        inst = ItemInstance(instance_id="", catalog_id=item_id, count=count)
    mundane = inst.model_copy(update={"enchantment_id": None}) if inst.enchantment_id else inst
    item = effective_item(mundane, data) or data.items.get(item_id)
    if item is None:
        return InventoryRow(id=item_id, name=item_id, count=count)
    bundle = _price_bundle(inst, data)
    price_cp = instance_price_cp(inst, data, ruleset)
    destroyed = inst.condition == "destroyed"
    verb = damage_verb(inst, data) if isinstance(item, Weapon) else None
    repair_cp = repair_cost_cp(inst, data, ruleset) if isinstance(item, Weapon) else None
    can_off = (two_weapon and eligible and isinstance(item, Weapon) and not destroyed
               and off_hand_eligible(item))
    return InventoryRow(
        id=item_id,
        name=item.name,
        description=getattr(item, "description", "") or "",
        count=count,
        weight_cn=item_weight_cn(item),
        cost_gp=price_cp / 100,
        sell_gp=(price_cp // (2 * bundle)) / 100,
        equippable=isinstance(item, (Weapon, Armor)) and not destroyed,
        class_allowed=class_allows(item, allowed_weapons, allowed_armor, allow_shields),
        bundle_count=bundle,
        can_refund=count >= bundle,
        can_off_hand=can_off,
        off_hand_blocked=can_off and off_full,
        detail=item_card(item, price_cp=price_cp, weight_cn=item_weight_cn(item),
                         variable_damage=ruleset.variable_weapon_damage, ruleset=ruleset),
        material_id=inst.material_id,
        condition=inst.condition,
        destroyed=destroyed,
        damage_action=verb,
        damage_tip=damage_tip(inst, data) if verb else "",
        repair_cost_gp=repair_cp / 100 if repair_cp else None,
        repair_by=repair_by(inst, data) if isinstance(item, Weapon) else None,
        whole_stack=bool(getattr(item, "separate_stacks", False)),
        unlimited=bool(getattr(item, "unlimited", False)),
    )


def inventory_view(inventory: list[str], stashed: list[str],
                   equipped: dict[str, str],
                   containers: list[ContainerInstance] | None = None,
                   data: GameData = None,
                   allowed_weapons: "WeaponAllowance | None" = None,
                   allowed_armor: "set[str] | str" = "all",
                   allow_shields: bool = True,
                   two_weapon: bool = False,
                   eligible: bool = False,
                   gargantua_1h_2h: bool = False,
                   spec=None, ruleset: RuleSet | None = None) -> InventoryView:
    """Three-section split of the character's loose items, plus a parallel
    ``containers`` list with each instance's contents already grouped.

    Items inside container ``contents`` are not surfaced in equipped/carried/
    stashed — they live only inside the container view.

    The optional allowance args mirror :func:`aose.engine.equip.equip`; each
    loose-item row gets a ``class_allowed`` flag so the UI can hide the Equip
    action for gear the character's class can't use.  Defaults leave every
    item allowed (backward-compatible).
    """
    containers = containers or []
    off_full = bool(equipped.get("off_hand"))
    # The legacy flat callers carry no spec: price them under the default rules.
    ruleset = ruleset or (spec.ruleset if spec is not None else RuleSet())

    def row(item_id: str, n: int) -> InventoryRow:
        return _build_row(item_id, n, data,
                          allowed_weapons, allowed_armor, allow_shields,
                          two_weapon=two_weapon, eligible=eligible,
                          off_full=off_full, ruleset=ruleset)

    # Build catalog_id → instance_id lookups from spec.items (non-enchanted plain items)
    _iid_carried: dict[str, str] = {}
    _iid_stashed: dict[str, str] = {}
    _iid_equipped: dict[str, str] = {}
    if spec is not None:
        for _i in spec.items:
            if _i.enchantment_id is not None:
                continue
            if _i.location.kind == "carried" and _i.catalog_id not in _iid_carried:
                _iid_carried[_i.catalog_id] = _i.instance_id
            elif _i.location.kind == "stashed" and _i.catalog_id not in _iid_stashed:
                _iid_stashed[_i.catalog_id] = _i.instance_id
            if _i.equip is not None and _i.catalog_id not in _iid_equipped:
                _iid_equipped[_i.catalog_id] = _i.instance_id

    equipped_count: Counter[str] = Counter()
    for v in equipped.values():
        equipped_count[v] += 1

    inv_count: Counter[str] = Counter(inventory)
    stash_count: Counter[str] = Counter(stashed)

    eq_rows: list[InventoryRow] = []
    carried_rows: list[InventoryRow] = []
    for item_id, total in inv_count.items():
        eq_n = min(equipped_count[item_id], total)
        carried_n = total - eq_n
        if eq_n:
            r = row(item_id, eq_n)
            eq_rows.append(r.model_copy(update={"instance_id": _iid_equipped.get(item_id, "")}))
        if carried_n:
            r = row(item_id, carried_n)
            carried_rows.append(r.model_copy(update={"instance_id": _iid_carried.get(item_id, "")}))

    stashed_rows = [row(i, n).model_copy(update={"instance_id": _iid_stashed.get(i, "")})
                    for i, n in stash_count.items()]

    container_views: list[ContainerView] = []
    for c in containers:
        if c.location.kind not in ("carried", "stashed"):
            continue   # rendered inside its carrier's card, not the loose list
        catalog = catalog_item(c, data)
        if not isinstance(catalog, Container):
            continue   # stale catalog id; surface as zero-state
        from aose.engine.storage import items_at, location_load_cn
        cont_loc = StorageLocation(kind="container", id=c.instance_id)
        content_items = items_at(spec, cont_loc) if spec is not None else []
        content_rows = [_build_row(i.catalog_id, i.count, data, inst=i, ruleset=spec.ruleset)
                        for i in content_items]
        content_rows.sort(key=lambda r: r.name)
        raw_used = location_load_cn(spec, cont_loc, data) if spec is not None else 0
        loc_kind = c.location.kind
        effective = (
            catalog.weight_cn + int(catalog.weight_multiplier * raw_used)
            if loc_kind == "carried" else 0
        )
        container_views.append(ContainerView(
            instance_id=c.instance_id,
            catalog_id=c.catalog_id,
            name=catalog.name,
            state=loc_kind,
            capacity_cn=catalog.capacity_cn,
            used_cn=raw_used,
            weight_multiplier=catalog.weight_multiplier,
            own_weight_cn=catalog.weight_cn,
            effective_weight_cn=effective,
            contents=content_rows,
            detail=item_card(catalog),
        ))

    eq_rows.sort(key=lambda r: r.name)
    carried_rows.sort(key=lambda r: r.name)
    stashed_rows.sort(key=lambda r: r.name)
    container_views.sort(key=lambda v: (v.state, v.name))
    return InventoryView(
        equipped=eq_rows, carried=carried_rows, stashed=stashed_rows,
        containers=container_views,
    )


def inventory_rows(inventory: list[str], data: GameData,
                   equipped: dict[str, str] | None = None,
                   ruleset: RuleSet | None = None) -> list[InventoryRow]:
    """Legacy flat-row API — preserved for callers that don't care about
    the three-state split.  Stash list isn't surfaced through this entry
    point; use :func:`inventory_view` instead."""
    view = inventory_view(
        inventory, [], equipped or {}, None, data, ruleset=ruleset,
    )
    # Merge equipped + carried into one row per item, with equipped_count
    # carrying the equipped half for callers using the legacy flat API.
    merged: dict[str, InventoryRow] = {}
    for row in view.carried:
        merged[row.id] = row.model_copy()
    for row in view.equipped:
        if row.id in merged:
            existing = merged[row.id]
            merged[row.id] = existing.model_copy(update={
                "count": existing.count + row.count,
                "equipped_count": row.count,
            })
        else:
            merged[row.id] = row.model_copy(update={"equipped_count": row.count})
    return sorted(merged.values(), key=lambda r: r.name)


class InsufficientFunds(ValueError):
    """Not enough carried coins to cover a purchase (routes map to HTTP 400)."""


class InsufficientGold(ValueError):
    pass


class UnknownItem(ValueError):
    pass


class ContainerFull(ValueError):
    pass


class ContainerNotEmpty(ValueError):
    pass


class UnknownContainer(ValueError):
    pass


def new_container_instance(catalog_id: str, data: GameData,
                           location: "StorageLocation | None" = None) -> ContainerInstance:
    """Create a fresh ContainerInstance for the given catalog item.

    Validates that ``catalog_id`` is a Container.
    """
    item = data.items.get(catalog_id)
    if item is None:
        raise UnknownItem(f"No item with id {catalog_id!r}")
    if not isinstance(item, Container):
        raise ValueError(f"{catalog_id!r} is not a container")
    return ContainerInstance(
        instance_id=uuid.uuid4().hex,
        catalog_id=catalog_id,
        location=location or StorageLocation(kind="carried"),
    )


def buy_container(containers: list[ContainerInstance], gold: int,
                  catalog_id: str, data: GameData
                  ) -> tuple[list[ContainerInstance], int]:
    """Like ``buy()`` but creates a ContainerInstance instead of appending to a
    flat inventory list.  Deducts ``cost_gp`` (rounded down) from ``gold``."""
    item = data.items.get(catalog_id)
    if item is None:
        raise UnknownItem(f"No item with id {catalog_id!r}")
    if not isinstance(item, Container):
        raise ValueError(f"{catalog_id!r} is not a container")
    cost = int(item.cost_gp)
    if gold < cost:
        raise InsufficientGold(
            f"Cannot afford {item.name}: {cost} gp required, {gold} on hand"
        )
    return ([*containers, new_container_instance(catalog_id, data)], gold - cost)


def add_free_container(containers: list[ContainerInstance],
                       catalog_id: str, data: GameData
                       ) -> list[ContainerInstance]:
    """Append a new container instance without deducting gold (GM gift / loot)."""
    return [*containers, new_container_instance(catalog_id, data)]


def remove_container(containers: list[ContainerInstance], gold: int,
                     instance_id: str, mode: str, data: GameData,
                     ) -> tuple[list[ContainerInstance], int]:
    """Remove a container instance.

    * ``drop``    — instance + contents discarded, no refund.
    * ``sell``    — refunds half cost; raises ``ContainerNotEmpty`` if non-empty.
    * ``refund``  — refunds full cost; raises ``ContainerNotEmpty`` if non-empty.
    """
    if mode not in REMOVE_MODES:
        raise ValueError(f"Unknown remove mode {mode!r}; want one of {REMOVE_MODES}")

    idx = next((i for i, c in enumerate(containers) if c.instance_id == instance_id), None)
    if idx is None:
        raise UnknownContainer(f"No container with id {instance_id!r}")
    target = containers[idx]

    # Caller must ensure the container is empty before selling/refunding.

    catalog = catalog_item(target, data)
    cost = int(catalog.cost_gp) if catalog else 0
    refund = 0
    if mode == "sell":
        refund = cost // 2
    elif mode == "refund":
        refund = cost

    new_containers = [*containers[:idx], *containers[idx + 1:]]
    return new_containers, gold + refund


def _bundle_count(item) -> int:
    """Units granted per purchase. Only AdventuringGear carries a bundle;
    every other item type behaves as a single unit."""
    return getattr(item, "bundle_count", 1)


def _price_bundle(inst, data: GameData) -> int:
    """Units one purchase of ``inst``'s kind grants (material ammunition: 1)."""
    return unit_bundle(inst.catalog_id, inst.material_id, data)


REMOVE_MODES = ("drop", "sell", "refund")


def _removal_cp(inst, mode: str, units: int, data: GameData, ruleset: RuleSet) -> int:
    """Copper returned for removing ``units`` of ``inst`` (its material price
    under ``ruleset``; destroyed = 0):

    * ``sell``   — half price per unit, floored to the copper over the lot
    * ``refund`` — full price per whole purchase (``units // bundle``)
    * ``drop``   — nothing
    """
    if mode == "drop":
        return 0
    price = instance_price_cp(inst, data, ruleset)
    bundle = _price_bundle(inst, data)
    if mode == "refund":
        return price * (units // bundle)
    return price * units // (2 * bundle)


# ── Coin-based spend (Task 10) ──────────────────────────────────────────────

_ORDER_LOW = ["cp", "sp", "ep", "gp", "pp"]   # ascending value
_VALS = [RATES[d] for d in _ORDER_LOW]        # [1, 10, 50, 100, 500]


def _exact_payment(avail: dict[str, int], cost_cp: int) -> dict[str, int] | None:
    """Largest-low-coin exact payment of ``cost_cp`` from ``avail``, or None.
    Each denomination divides the next, so after paying with one denomination
    the rest must be a multiple of the next — anything else is pruned at once
    (keeps the copper-step overshoot search in ``_payment_plan`` cheap)."""
    n = len(_ORDER_LOW)
    maxval = [0] * (n + 1)
    for i in range(n - 1, -1, -1):
        maxval[i] = maxval[i + 1] + avail.get(_ORDER_LOW[i], 0) * _VALS[i]

    def rec(i, remaining, chosen):
        if remaining == 0:
            return dict(chosen)
        if i == n:
            return None
        v = _VALS[i]
        step = _VALS[i + 1] if i + 1 < n else 1
        hi = min(avail.get(_ORDER_LOW[i], 0), remaining // v)
        for k in range(hi, -1, -1):
            rem2 = remaining - k * v
            if rem2 % step == 0 and rem2 <= maxval[i + 1]:
                chosen[_ORDER_LOW[i]] = k
                got = rec(i + 1, rem2, chosen)
                if got is not None:
                    return got
        chosen[_ORDER_LOW[i]] = 0
        return None

    return rec(0, cost_cp, {})


def _gp_text(cp: int) -> str:
    """``660`` -> ``"6.6"``: a copper amount as gp for messages."""
    return f"{cp / 100:.2f}".rstrip("0").rstrip(".")


def _payment_plan(avail: dict[str, int], cost_cp: int) -> tuple[dict[str, int], int]:
    """Return (spend_by_denom, change_cp). Tries exact first, then the smallest
    overshoot that the coins can pay exactly (always under one platinum piece:
    adding coins until the cost is covered overshoots by less than the last
    coin). Raises InsufficientFunds."""
    total = sum(avail.get(d, 0) * RATES[d] for d in DENOMINATIONS)
    if total < cost_cp:
        raise InsufficientFunds(
            f"need {_gp_text(cost_cp)} gp; only {_gp_text(total)} gp on hand"
        )
    over = 0
    while cost_cp + over <= total:
        sol = _exact_payment(avail, cost_cp + over)
        if sol is not None:
            return sol, over
        over += 1
    raise InsufficientFunds("cannot pay without breaking coins — convert first")


def credit_cp(spec, amount_cp: int, kind: str = "carried", *,
              loc: StorageLocation | None = None) -> None:
    """Add ``amount_cp`` to the coins at ``kind`` (carried by default), or at
    ``loc`` when given, as the fewest gp, sp and cp."""
    from aose.engine import storage as _storage
    loc = loc or StorageLocation(kind=kind)
    for denom in ("gp", "sp", "cp"):
        n, amount_cp = divmod(amount_cp, RATES[denom])
        if n:
            _storage._add_coins(spec, denom, n, loc)


def spend_cp(spec, cost_cp: int) -> None:
    """Spend ``cost_cp`` copper from CARRIED coins, lowest denomination first.
    If exact payment is impossible, pays the smallest overshoot and returns the
    change as carried gp/sp/cp. Mutates ``spec.coins`` in place."""
    spend_cp_across(spec, cost_cp, ("carried",))


def spend_cp_on_person(spec, cost_cp: int) -> None:
    """:func:`spend_cp` that may also draw on the coins in the containers the
    character carries (a kit's belt pouch, DW p19), after the loose ones; any
    change goes back where the last coins came from."""
    carried = StorageLocation(kind="carried")
    locs = [carried] + [StorageLocation(kind="container", id=c.instance_id)
                        for c in spec.containers if c.location == carried]
    _spend_at(spec, cost_cp, locs)


def spend_cp_stash_then_person(spec, cost_cp: int) -> dict[StorageLocation, int]:
    """Pay ``cost_cp`` from the stash first, then the loose carried coins,
    then the coins in carried containers (as :func:`spend_cp_on_person`).
    Checks everything before a coin moves (``InsufficientFunds`` leaves the
    coins as they were). Returns the copper taken from each location."""
    carried = StorageLocation(kind="carried")
    locs = [StorageLocation(kind="stashed"), carried] + [
        StorageLocation(kind="container", id=c.instance_id)
        for c in spec.containers if c.location == carried]
    return _spend_at(spec, cost_cp, locs)


def coins_at_cp(spec, kind: str) -> int:
    """The value in copper of the loose coin stacks at a person-level
    location (``carried`` or ``stashed``; coins inside containers excluded)."""
    loc = StorageLocation(kind=kind)
    return sum(c.count * RATES[c.denom] for c in spec.coins if c.location == loc)


def payment_preview(spec, cost_cp: int, kinds: tuple[str, ...] = ("stashed", "carried")) -> dict[str, int]:
    """Where ``spend_cp_across`` would take ``cost_cp`` from, without moving a
    coin (raises ``InsufficientFunds`` as it would)."""
    return spend_cp_across(spec.model_copy(deep=True), cost_cp, kinds)


def spend_cp_across(spec, cost_cp: int, kinds: tuple[str, ...] = ("stashed", "carried")) -> dict[str, int]:
    """Pay ``cost_cp`` from the loose coins at each location in ``kinds``, in
    order (wages: Stashed, then Carried). The first location that can cover
    what is left pays it, with any change returned there; every earlier
    location is emptied into the payment. Checks everything before a coin
    moves, so ``InsufficientFunds`` leaves the coins as they were. Returns the
    copper taken from each location (change deducted)."""
    taken = _spend_at(spec, cost_cp, [StorageLocation(kind=k) for k in kinds])
    return {loc.kind: paid for loc, paid in taken.items()}


def _spend_at(spec, cost_cp: int, locs: list[StorageLocation]) -> dict[StorageLocation, int]:
    """:func:`spend_cp_across` over explicit locations; the copper taken from
    each, by location."""
    from aose.engine import storage as _storage
    if cost_cp <= 0:
        return {}
    avail = [{c.denom: c.count for c in spec.coins if c.location == loc} for loc in locs]
    totals = [sum(n * RATES[d] for d, n in a.items()) for a in avail]
    if sum(totals) < cost_cp:
        raise InsufficientFunds(
            f"need {_gp_text(cost_cp)} gp; only {_gp_text(sum(totals))} gp on hand")
    remaining, plan = cost_cp, []
    for loc, a, total in zip(locs, avail, totals):
        if total >= remaining:
            spend_by, change = _payment_plan(a, remaining)   # may raise: nothing moved yet
            plan.append((loc, spend_by, change, remaining))
            break
        if total:
            plan.append((loc, dict(a), 0, total))
            remaining -= total
    taken: dict[StorageLocation, int] = {}
    for loc, spend_by, change, paid in plan:
        for denom, k in spend_by.items():
            if k:
                _storage._take_coins(spec, denom, k, loc)
        credit_cp(spec, change, loc=loc)
        taken[loc] = paid
    return taken


class PurchaseLine(BaseModel):
    """One thing bought with starting gold, as the wizard's ledger shows it:
    what it cost, and what a return gives back (one purchase, full price)."""
    kind: Literal["item", "container"]
    instance_id: str
    catalog_id: str
    name: str
    count: int                  # units held
    bundle: int = 1             # units one purchase grants
    spent_gp: float             # full price of every whole purchase held
    return_gp: float            # back for returning one purchase
    returnable: bool = True     # False: a container that still holds things


def purchase_lines(spec, data: GameData, ruleset: RuleSet) -> list[PurchaseLine]:
    """Every catalog item and container ``spec`` holds, priced as bought
    (``refund`` is the full price of one whole purchase): the wizard's "Bought
    so far" ledger. Enchanted and magic items are never bought at creation."""
    from aose.engine import storage as _storage
    out: list[PurchaseLine] = []
    for inst in spec.items:
        item = catalog_item(inst, data)
        if item is None or getattr(inst, "enchantment_id", None):
            continue
        bundle = _price_bundle(inst, data)
        whole = inst.count // bundle if bundle else 0
        if not whole:
            continue
        one = _removal_cp(inst, "refund", bundle, data, ruleset)
        made = effective_item(inst, data)
        out.append(PurchaseLine(
            kind="item", instance_id=inst.instance_id, catalog_id=inst.catalog_id,
            name=made.name if made else item.name,
            count=inst.count, bundle=bundle, spent_gp=one * whole / 100, return_gp=one / 100))
    for c in spec.containers:
        item = catalog_item(c, data)
        if item is None:
            continue
        cost = int(item.cost_gp)
        out.append(PurchaseLine(
            kind="container", instance_id=c.instance_id, catalog_id=c.catalog_id, name=item.name,
            count=1, spent_gp=cost, return_gp=cost,
            returnable=not _storage.holdings_count(spec, StorageLocation(kind="container", id=c.instance_id))))
    return out


def sell_container(spec, instance_id: str, mode: str, data: GameData) -> None:
    """Remove a container instance (the PC's or a retainer's); credit the owner's
    carried gp per mode."""
    from aose.engine import storage as _storage
    from aose.models.storage import StorageLocation as _SL
    # Contents live in the spec that holds the container (PC or a retainer).
    world = _storage._container_owner(spec, instance_id)[0]
    if mode in ("sell", "refund") and _storage.holdings_count(
            world, _SL(kind="container", id=instance_id)):
        raise ContainerNotEmpty(
            f"Cannot {mode} a container with contents — empty it first"
        )
    src_coll, _ = _storage._find_container_anywhere(spec, instance_id)
    new_containers, credit = remove_container(src_coll, 0, instance_id, mode, data)
    src_coll[:] = new_containers
    if mode == "drop":
        _storage.take_container_contents(world, instance_id)   # dropped with it
    if credit:
        # the owner's container, the owner's money
        _storage._add_coins(world, "gp", credit, StorageLocation(kind="carried"))


def sell_instance(spec, instance_id: str, mode: str, data: GameData,
                  *, count: int | None = None) -> None:
    """Remove units from the exact ItemInstance ``instance_id`` (carried or
    stashed); credit carried gp per mode.  Replaces the catalog-keyed
    ``sell_item``/``sell_from_stash`` — operates on the instance the user clicked,
    so multiple instances of one catalog id are unambiguous.

    ``count`` lets the shared stackable component remove N at once. ``None``
    preserves today's behaviour: one bundle for ``refund``, one unit otherwise.
    A given ``count`` is clamped to ``1..inst.count``.

    Credit (copper-exact, as gp/sp/cp) is :func:`_removal_cp` — the
    instance's current material price under the spec's rules (spec §5):
      * ``sell``   — per-unit half price × units removed
      * ``refund`` — per-bundle full price × whole bundles removed (``units // bundle``)
      * ``drop``   — nothing; a destroyed item is worth nothing either way
    """
    if mode not in REMOVE_MODES:
        raise ValueError(f"Unknown remove mode {mode!r}; want one of {REMOVE_MODES}")
    inst = next((i for i in spec.items if i.instance_id == instance_id), None)
    if inst is None:
        raise ValueError(f"no item instance {instance_id!r}")
    bundle = _price_bundle(inst, data)
    base = bundle if mode == "refund" else 1
    remove_n = base if count is None else max(1, min(count, inst.count))
    if separate_stack(inst, data):
        remove_n = inst.count   # a power cell sells or drops whole
    if inst.count < remove_n:
        raise ValueError(
            f"Cannot {mode} {inst.catalog_id!r}: insufficient count {inst.count} < {remove_n}")
    if inst.count <= remove_n:
        inst.equip = None
        inst.loaded_ammo_id = None
        spec.items.remove(inst)
    else:
        inst.count -= remove_n
    credit_cp(spec, _removal_cp(inst, mode, remove_n, data,
                                getattr(spec, "ruleset", None) or RuleSet()))

