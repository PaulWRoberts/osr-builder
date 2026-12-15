"""A monster stat block (Referee's Book monster entries; DPB p134's townsfolk).

Combat numbers derive from the Hit Dice rating through the monster tables
(``aose/engine/monster_stats.py``), or are printed on the block (``saves``,
``attack_bonus``) in a game without those tables (Dolmenwood). A monster with ``retainer: true`` may be
hired as a retainer: its NPC is a ``CharacterSpec`` whose ``monster`` field
names it instead of carrying classes.
"""
from typing import Any, Union, Literal

from pydantic import BaseModel, ConfigDict, Field

from .choice import DailyUses
from .game import DEFAULT_CORE_SOURCE, SaveKey
from .item import AnimalAttack
from .modifier import GrantedModifier

AllowedList = Union[list[str], Literal["all"]]


class MonsterAbility(BaseModel):
    """One ▶ ability of a stat block, feature-shaped (like ``RaceFeature``) so
    the feature engine reads it for a monster NPC. ``mechanical`` keys:
    ``class_on_xp: true`` — on gaining XP it must select a character class,
    becoming a level-1 character of the monster's ``race_id`` (RB p97);
    ``promotable: true`` — the referee may promote it to a class (DPB p135's
    long-serving townsfolk), at any time."""
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    text: str
    mechanical: dict[str, Any] | None = None
    granted_modifiers: list[GrantedModifier] = Field(default_factory=list)
    daily_uses: DailyUses | None = None
    spell_id: str | None = None


class Monster(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    source: str = DEFAULT_CORE_SOURCE
    # Where the entry sits in its book ("PB p96"): the public view points
    # readers there in place of the book's text.
    page: str = ""
    description: str = ""
    ac: int                          # descending; ascending is 19 - ac
    hd: str                          # HD rating ("½", "2", "1+2") → hit dice, THAC0
    # The attack-matrix row when it is not the HD's (the normal human: "NH").
    attack_as_hd: str | None = None
    # The parenthesised save-as ("NH" or int), read from the monster tables;
    # or ``saves`` printed on the block (DPB p134). One is required (loader).
    save_as_hd: int | str | None = None
    saves: dict[SaveKey, int] | None = None
    # A printed attack bonus (THAC0 19 - bonus), else the attack matrix's.
    attack_bonus: int | None = None
    hp: int                          # the stat block's average hp
    attacks: list[AnimalAttack] = Field(default_factory=list)
    movement: str                    # "120' (40')"
    morale: int
    alignment: str                   # as printed: "Any, usually Lawful"
    xp: int                          # XP for defeating one
    number_appearing: str = ""
    treasure_type: str = ""
    abilities: list[MonsterAbility] = Field(default_factory=list)
    # The PC race this creature is (the normal human: human). A retainer of it
    # is that race, and a class it gains on XP must be open to that race.
    race_id: str | None = None
    # May be hired as a retainer.
    retainer: bool = False
    # A hired NPC of it adds its CON modifier to its rolled hit points (min 1),
    # as a character does: the normal human's hit points vary with health.
    hp_con_bonus: bool = False
    # A hired NPC of it adds its DEX modifier to AC, as a character does (the
    # normal human: a level-0 retainer with ability scores, PB p116). Without
    # it the printed ``ac`` stands whatever the NPC's DEX (DPB p134's
    # townsfolk: AC 10).
    ac_dex_bonus: bool = False
    # What a retainer of this monster may wear and wield (it has no class).
    weapons_allowed: AllowedList = Field(default_factory=list)
    armor_allowed: AllowedList = Field(default_factory=list)
    shields_allowed: bool = False
    # A retainer of it earns XP (townsfolk don't, DPB p135) and starts with a
    # kit by its allowances (townsfolk have none, DPB p134).
    earns_xp: bool = True
    starting_equipment: bool = True
    # Read by the weapon-allowance resolver alongside a class's fields.
    optional_weapons_allowed: list[str] = Field(default_factory=list)
    weapon_qualities_allowed: list[str] = Field(default_factory=list)

    @property
    def gains_class_on_xp(self) -> bool:
        return any((a.mechanical or {}).get("class_on_xp") for a in self.abilities)

    @property
    def promotable(self) -> bool:
        """It may take a class: on gaining XP, or by the referee's promotion."""
        return self.gains_class_on_xp or any((a.mechanical or {}).get("promotable")
                                             for a in self.abilities)
