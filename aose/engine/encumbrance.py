"""Encumbrance and effective movement, using the OSE Advanced table.

Movement is **set** by the (armor class, weight band) pair — armour doesn't
subtract from a base rate, it picks a row of the table.  A Dwarf in chain
mail therefore walks at 30', not 60' minus 60'.

OSE Advanced movement (feet per turn), for the 120'-base human:

  Coins carried   | Unarmoured | Leather | Metal
  --------------- | ---------- | ------- | -----
  Up to 400 cn    |    120     |   90    |  60
  401 – 800       |     90     |   60    |  45
  801 – 1200      |     60     |   45    |  30
  1201 – 1600     |     30     |   15    |  15
  Over 1600       |      0     |    0    |   0

For demihuman races whose ``base_movement`` is below 120 (Dwarf, Halfling at
60'), every cell is scaled by ``base / 120`` and rounded down to the nearest
5'.  This matches the OSE Classic demihuman movement rates (Dwarf in chain
= 30', unencumbered = 60', etc.).

The three encumbrance modes pick which row/column of the table applies:
  * ``none``     – ignored, return race base outright
  * ``basic``    – armour class only; always uses band 0 (light)
  * ``detailed`` – uses the actual weight band from carried items

Carried weight is the sum of inventory ``weight_cn``.  Equipped items live in
``inventory`` already; we do **not** add their weight again from
``equipped`` (hand/body slots), which was a double-counting bug.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from aose.engine.items import catalog_item
from aose.data.loader import GameData
from aose.models import Armor, CharacterSpec


MAX_LOAD = 1600
TREASURE_CATEGORIES = {"magic_potions", "magic_rods_staves_wands", "scrolls"}


def _is_carried(obj) -> bool:
    loc = getattr(obj, "location", None)
    return loc is None or loc.kind == "carried"

ArmorMovementClass = Literal["none", "leather", "metal"]

# AOSE detailed encumbrance bands (coin weights → movement).
_BAND_UPPER = [400, 600, 800, 1600]            # band 4 == over MAX_LOAD
_BAND_LABELS = ["≤ 400", "401–600", "601–800", "801–1600", "> 1600"]
_DETAILED_MOVE = [120, 90, 60, 30, 0]          # feet/turn per band


def weight_band(weight_cn: int) -> int:
    """Return 0–4 for the AOSE detailed band. Band 4 == over the 1,600 cap."""
    for i, upper in enumerate(_BAND_UPPER):
        if weight_cn <= upper:
            return i
    return 4


def band_label(band: int) -> str:
    return _BAND_LABELS[band]


def carried_weight_cn(spec: CharacterSpec, data: GameData) -> int:
    """Total tracked weight in coins = treasure + detailed-mode equipment.
    Used for the detailed band and as the sheet's carried-weight figure."""
    return treasure_weight_cn(spec, data) + equipment_weight_cn(spec, data)


def banding_weight_cn(spec: CharacterSpec, data: GameData) -> int:
    """Weight used for movement banding: raw carried weight minus the active
    carry-capacity bonus, floored at zero.  The *displayed* carried weight stays
    raw — only the band/movement improves."""
    from aose.engine.magic import carry_capacity_bonus
    return max(0, carried_weight_cn(spec, data) - carry_capacity_bonus(spec, data))


def treasure_item_weight(item) -> int:
    """AOSE treasure-encumbrance weight for a carried magic item / scroll.
    Potions 10, wands 10, rods 20, staves 40, protection scrolls 1; anything
    else 0.  Derived from category + id prefix so catalog YAML needs no edits."""
    cat = getattr(item, "category", "")
    if cat == "magic_potions":
        return 10
    if cat == "scrolls":
        return 1
    if cat == "magic_rods_staves_wands":
        iid = getattr(item, "id", "")
        if iid.startswith("staff"):
            return 40
        if iid.startswith("rod"):
            return 20
        if iid.startswith("wand"):
            return 10
    return 0


def treasure_weight_cn(spec: CharacterSpec, data: GameData) -> int:
    """Weight of tracked treasure: coins (1 cn each) + gems (1) + jewellery
    (10) + carried treasure magic items (potions/rods/staves/wands) + scrolls
    held as spell sources (1 cn each)."""
    from aose.engine import currency, valuables

    total = currency.coin_count(spec, carried_only=True) + valuables.valuables_weight_cn(spec)
    for mi in spec.magic_items:
        if not _is_carried(mi):
            continue
        item = catalog_item(mi, data)
        if item is not None:
            total += treasure_item_weight(item)
    total += sum(1 for s in spec.spell_sources if s.kind == "scroll")
    return total


def equipment_weight_cn(spec: CharacterSpec, data: GameData) -> int:
    """Detailed-mode equipment weight (everything that isn't tracked treasure):

      * carried weapons + armour by ``items.item_weight_cn`` (listed weight ×
        the mithral or enchanted-armour weight_multiplier);
      * non-treasure magic items (rings, misc) and other carried items by their
        own weight;
      * adventuring gear by the profile's ``misc_gear_cn``: a flat weight
        (OSE: 80 cn, PB p221) when the character carries ANY loose
        AdventuringGear, gear's own weights untracked; or, when it is None,
        each item's weight × count.

    Treasure (coins/gems/jewellery/scrolls/potions/rods/staves/wands) is NOT
    counted here — it lives in treasure_weight_cn and contributes directly."""
    from aose.models import AdventuringGear
    from aose.engine.items import effective_item, item_weight_cn
    from aose.engine.storage import items_at
    from aose.models.storage import StorageLocation

    CARRIED = StorageLocation(kind="carried")
    misc_gear_cn = data.game.misc_gear_cn
    total = 0
    has_gear = False
    for inst in items_at(spec, CARRIED):
        item = effective_item(inst, data)
        if item is None:
            continue
        if isinstance(item, AdventuringGear) and misc_gear_cn is not None:
            has_gear = True          # weight ignored — folded into the flat weight
        else:
            # weapons, armour (material/enchantment multiplier), poison,
            # ammunition (0 cn), etc.
            total += item_weight_cn(item) * inst.count

    for mi in spec.magic_items:
        if not _is_carried(mi):
            continue
        item = catalog_item(mi, data)
        if item is not None and item.category not in TREASURE_CATEGORIES:
            total += item.weight_cn

    # Carried containers contribute own weight + scaled contents.
    # They have listed weights (Bag of Holding has a 0.06 multiplier), so they
    # are NOT subsumed into the flat gear weight.
    from aose.models import Container as _Container
    from aose.models.storage import StorageLocation
    for c in spec.containers:
        if c.location.kind != "carried":
            continue
        catalog = catalog_item(c, data)
        if not isinstance(catalog, _Container):
            continue
        from aose.engine.storage import container_weight_cn
        total += container_weight_cn(spec, c, data)

    # Carried spell books (scrolls are treasure, above); a book in a carried
    # container counts through container_weight_cn.
    book_cn = data.game.spell_books.weight_cn
    total += book_cn * sum(1 for s in spec.spell_sources
                           if s.kind == "spellbook" and s.location == CARRIED)

    if has_gear:
        total += misc_gear_cn
    return total


def armor_movement_class(spec: CharacterSpec, data: GameData) -> ArmorMovementClass:
    from aose.engine.equip import slot_item
    item = slot_item(spec, "armor", data)
    if not isinstance(item, Armor) or item.is_shield:
        return "none"
    # Basic encumbrance has no medium band: medium armour counts as metal.
    return "metal" if item.movement_impact == "medium" else item.movement_impact


_BASIC_TABLE = {
    ("none", False): 120, ("none", True): 90,
    ("leather", False): 90, ("leather", True): 60,
    ("metal", False): 60, ("metal", True): 30,
}


def _basic_movement(spec: CharacterSpec, data: GameData) -> int:
    """Basic encumbrance: armour worn × carrying-treasure toggle. Equipment
    weight is untracked; only the 1,600 treasure cap can immobilise."""
    if treasure_weight_cn(spec, data) > MAX_LOAD:
        return 0
    armor_cls = armor_movement_class(spec, data)
    return _BASIC_TABLE[(armor_cls, spec.carrying_treasure)]


def effective_movement(spec: CharacterSpec, data: GameData) -> int:
    """Exploration movement (feet/turn) after encumbrance, halved while
    weakened after being revived or raised (PB p224)."""
    move = _encumbered_movement(spec, data)
    if spec.weakened and spec.death_state == "alive":
        move //= 2
    return move


def _encumbered_movement(spec: CharacterSpec, data: GameData) -> int:
    base = data.races[spec.race_id].base_movement
    mode = spec.ruleset.encumbrance
    if mode == "none":
        return base
    if mode == "basic":
        return _basic_movement(spec, data)
    if mode == "slots":
        from aose.engine import slots
        return slots.slot_movement(spec, data)
    band = weight_band(banding_weight_cn(spec, data))
    return _DETAILED_MOVE[band]


# ── Public table-display structures for the sheet ──────────────────────────

class ThresholdRow(BaseModel):
    label: str                # armour name (basic) or band label (detailed)
    movements: list[int]      # basic: [no_treasure, carrying]; detailed: [rate]
    is_current_row: bool


class EncumbranceTable(BaseModel):
    mode: Literal["basic", "detailed"]
    columns: list[str]        # header labels for `movements`
    rows: list[ThresholdRow]
    current_col: int | None   # basic: active treasure column; detailed: None
    thresholds: list[int] = []  # detailed: each mobile band's upper cn limit below the max


_BASIC_ROW_CLASSES = ("none", "leather", "metal")


def _shown(feet: int, game) -> int:
    """A movement cell as the game reads it: feet per turn, or Speed (the
    encounter rate, feet ÷ 3; DPB p148's 40/30/20/10)."""
    return feet // 3 if game.movement_display == "speed" else feet


def encumbrance_table(spec: CharacterSpec, data: GameData) -> EncumbranceTable | None:
    """Movement table for the sheet, or None when encumbrance is off.
    Basic = 3 armour rows × 2 treasure columns; detailed = the four mobile
    weight bands (the >1,600 immobile band is omitted from the display).
    Cells are in the game's own unit (``movement_display``), labels from the
    profile."""
    mode = spec.ruleset.encumbrance
    if mode in ("none", "slots"):
        return None

    if mode == "basic":
        current_cls = armor_movement_class(spec, data)
        rows = [
            ThresholdRow(
                label=name,
                movements=[_shown(_BASIC_TABLE[(cls, False)], data.game),
                           _shown(_BASIC_TABLE[(cls, True)], data.game)],
                is_current_row=(cls == current_cls),
            )
            for name, cls in zip(data.game.basic_encumbrance_rows, _BASIC_ROW_CLASSES)
        ]
        return EncumbranceTable(
            mode="basic",
            columns=list(data.game.basic_encumbrance_columns),
            rows=rows,
            current_col=(1 if spec.carrying_treasure else 0),
        )

    current_band = weight_band(banding_weight_cn(spec, data))
    rows = [
        ThresholdRow(label=band_label(b), movements=[_shown(_DETAILED_MOVE[b], data.game)],
                     is_current_row=(b == current_band))
        for b in range(4)
    ]
    return EncumbranceTable(mode="detailed", columns=[data.game.terms.movement],
                            rows=rows, current_col=None,
                            thresholds=[u for u in _BAND_UPPER if u < MAX_LOAD])
