"""Builders for the slot-encumbrance tests: a hero, items and packs on either pack."""
from __future__ import annotations

import itertools
from functools import cache

from aose.data.loader import GameData
from aose.models import (
    CharacterSpec, ClassEntry, CoinStack, ContainerInstance, GemStack, ItemInstance,
    JewelleryPiece, RuleSet,
)
from aose.models.storage import StorageLocation
from aose.paths import game_dir
from tests.twin import TWIN_ID, twin_games

CARRIED = StorageLocation(kind="carried")
_ids = itertools.count(1)


@cache
def ose() -> GameData:
    return GameData.load(game_dir("ose"))


@cache
def dw() -> GameData:
    return twin_games(dw_slots=True).get(TWIN_ID)


def inside(container_id: str) -> StorageLocation:
    return StorageLocation(kind="container", id=container_id)


def item(catalog_id, count=1, *, at=CARRIED, equip=None, material_id=None) -> ItemInstance:
    return ItemInstance(instance_id=f"{catalog_id}-{next(_ids)}", catalog_id=catalog_id,
                        count=count, location=at, equip=equip, material_id=material_id)


def pack(catalog_id, instance_id, *, at=CARRIED) -> ContainerInstance:
    return ContainerInstance(instance_id=instance_id, catalog_id=catalog_id, location=at)


def hero(data, *, name="Hero", items=(), containers=(), magic=(), coins=0, gems=0,
         jewellery=0, str_score=10, str_option=False, encumbrance="slots") -> CharacterSpec:
    return CharacterSpec(
        name=name,
        abilities={"STR": str_score, "INT": 10, "WIS": 10, "DEX": 10, "CON": 10, "CHA": 10},
        race_id="human",
        classes=[ClassEntry(class_id="fighter", level=1, hp_rolls=[6])],
        alignment="neutral",
        ruleset=RuleSet(game=data.game.id, encumbrance=encumbrance, slot_str_modifier=str_option),
        items=list(items), containers=list(containers), magic_items=list(magic),
        coins=[CoinStack(denom="gp", count=coins)] if coins else [],
        gems=[GemStack(instance_id="gems", value=10, count=gems)] if gems else [],
        jewellery=[JewelleryPiece(instance_id=f"jw{n}", value=100) for n in range(jewellery)],
    )


def morgan(data, **kw) -> CharacterSpec:
    """The CC2 p29 example: 6 equipped, 4 packed."""
    spec = hero(data, **kw)
    spec.items = [
        item("chain_mail", equip="armor"), item("shield", equip="off_hand"),
        item("sword", equip="main_hand"), item("short_bow"), item("arrow", 20),
        item("rope_50ft", at=inside("morgan-pack")), item("tinder_box", at=inside("morgan-pack")),
        item("iron_rations", 3, at=inside("morgan-pack")), item("waterskin", at=inside("morgan-pack")),
    ]
    spec.containers = [pack("backpack", "morgan-pack")]
    return spec
