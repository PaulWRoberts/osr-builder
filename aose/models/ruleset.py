from typing import Any, ClassVar, Literal

from pydantic import (
    ConfigDict, Field, model_validator,
)

from .game import DEFAULT_GAME_ID, GameId
from .omit import OmitWhen


EncumbranceMode = Literal["none", "basic", "detailed", "slots"]
AcSystem = Literal["ascending", "descending_matrix", "descending_thac0"]
Demihumans = Literal["race_and_class", "demihuman_classes", "both"]
RaceMethod = Literal["race_and_class", "demihuman_class"]
CoreContent = Literal["all", "bx"]

# What a source can add, for describing it ("adds 3 classes, 12 items"). Content
# is switched per source, never per category.
CONTENT_CATEGORIES = ("classes", "equipment", "magic_items")

# The rules split out of Weapon proficiency on 2026-12-08 (see RuleSet).
_WEAPON_PROFICIENCY_PARTS = {"non_proficient_attacks", "weapon_specialisation"}


class RuleSet(OmitWhen):
    """Every dump (``model_dump``, JSON or not, and nested in a character, a
    retainer, a draft, a preset or a campaign) leaves ``game`` out when it is the
    default game, and ``slot_str_modifier``, ``quick_equipment``,
    ``d6_thief_skills``, ``skill_expertise`` and ``bx_rules_only`` out while they are off and
    ``buy_equipment`` while it is on, so an OSE
    ruleset is stored exactly as it was before games existed (see ``OmitWhen``)."""
    model_config = ConfigDict(extra="forbid")
    omit_when: ClassVar[dict[str, Any]] = {
        "game": DEFAULT_GAME_ID, "slot_str_modifier": False,
        "quick_equipment": False, "d6_thief_skills": False, "skill_expertise": False,
        "buy_equipment": True, "bx_rules_only": False, "disallowed_gear": False,
        "simple_spell_books": False, "limits_on_turning_undead": False}

    # The game this ruleset belongs to; the game pack offers or pins each rule.
    # Left out of a dump when it is the default game, so storage stays as it
    # was (see OmitWhen).
    game: GameId = DEFAULT_GAME_ID

    # How armour class and attacks are shown: ascending AC with an attack bonus,
    # or descending AC with the attack matrix or THAC0.
    ac_system: AcSystem = "descending_thac0"
    secondary_skills: bool = False
    # Weapon proficiency (PB p25): each character is trained with a few weapon
    # types. Two rules hang off it, each meaningless while it is off:
    # non-proficient attacks (the to-hit penalty with any other weapon) and
    # weapon specialisation (martial classes spend a 2nd slot for +1/+1).
    weapon_proficiency: bool = False
    non_proficient_attacks: bool = False
    weapon_specialisation: bool = False
    multiclassing: bool = False
    reroll_1s_2s_hp_l1: bool = False
    # Classes with an `advanced_hit_die` roll it instead of `hit_die` (PB p13).
    advanced_hit_dice: bool = False
    # No alignment tongues (PB p23): alignment stays, its secret language goes.
    no_alignment_languages: bool = False
    # Hovering at death's door (PB p224): 0 to -3 hp is unconscious, not dead;
    # -1 hp a round until -10. Limits on magical resurrection (PB p225): CON-based
    # survival roll and a lifetime cap of initial CON. See aose/engine/death.py.
    deaths_door: bool = False
    resurrection_limits: bool = False
    # Subduing (PB p241): subdual damage is tallied apart from real damage and
    # only marks the character Subdued (death.take_subdual / is_subdued).
    subduing: bool = False
    # Increasing back-stab damage (PB p44, p66, p84; DG p120): back-stab and
    # assassination multiply damage further at higher levels. Copy only: the
    # classes carry the wording as ClassFeature.rule_text.
    increasing_backstab_damage: bool = False
    # Fighter combat dominance (PB p54): a fighter-only ability, copy only
    # (the fighter's feature carries mechanical.requires_rule).
    fighter_combat_dominance: bool = False
    # Limits on turning the undead (PB p135): one attempt per encounter; after
    # a success another, a round later, against the next lowest HD type, until
    # one fails; a turned monster is affected for 1 turn. The sheet tracks it
    # in CharacterSpec.turning (aose/engine/turning.py). Omitted while off.
    limits_on_turning_undead: bool = False
    # Age and lifespan (PB p30): starting age is rolled by race, and a secret
    # lifespan is rolled at creation (aose/engine/age.py). Races outside the
    # table are unaffected.
    age_lifespan: bool = False
    # Training (PB p91): a character whose XP reaches the next level must train
    # (paid by the week) before advancing, and gains no XP meanwhile. Player
    # characters only; see aose/engine/training.py.
    training: bool = False
    # How demihumans are played: a race plus a class, demihuman classes (the
    # class is the race), or either at the player's choice. Each character
    # records the method it was made with (CharacterSpec.race_method).
    demihumans: Demihumans = "race_and_class"
    lift_demihuman_restrictions: bool = False
    # High-level play (PB p93): classes that normally stop at 14th level advance
    # to 36th (aose/engine/high_level.py). Race caps still apply unless lifted.
    high_level_play: bool = False
    variable_weapon_damage: bool = False
    advanced_spell_books: bool = False
    human_racial_abilities: bool = False
    # Strict Mode is not a rule: it is a referee's live restriction on a whole
    # campaign (campaigns.strict_mode, read via CampaignService.strict_for_*).
    optional_staves: bool = False
    two_weapon_fighting: bool = False
    # Using disallowed weapons and armour (DPB p119): the class and kindred
    # bars stop refusing, at a cost (GameProfile.disallowed_gear). OSE pins it
    # off. Omitted from dumps while off.
    disallowed_gear: bool = False
    # Simple spell books (DPB p78): one book holds every spell learned, with
    # no capacity. OSE pins it off. Omitted from dumps while off.
    simple_spell_books: bool = False
    individual_initiative: bool = False
    combat_talents: bool = False
    # CC1 p29: thieves roll their skills on a d6 and spend expertise points
    d6_thief_skills: bool = False
    # Customising skills (DW p69 hunter, p75 thief; the bard's p58 in Phase 3):
    # a class whose skills carry ``expertise.requires_rule: skill_expertise``
    # spends expertise points on them. One rule for every such class.
    skill_expertise: bool = False
    cantrips: bool = False
    read_magic_cantrip: bool = False
    # Deities and cults (CC4 p10, CC6 p10, DG p15): one rule per book. With a
    # book's rule on, a clerical caster may worship one of its cults
    # (CharacterSpec.cult; aose/engine/cults.py).
    cults_carcass_crawler_4: bool = False
    cults_carcass_crawler_6: bool = False
    cults_demonic_grimoire: bool = False
    # Materials (CC5 p16-17): weaker bone/bronze/stone gear priced by the setting's
    # dominant material, and made-to-order adamantine/mithral/silver gear.
    weaker_materials: bool = False
    dominant_material: Literal["bone", "stone", "bronze", "steel"] = "steel"
    enhanced_materials: bool = False
    # Energy weapons (CC2 p24-27): futuristic blades, guns and power cells, in
    # play with this rule whatever Issue 2's content switch says (ItemBase.rule).
    energy_weapons: bool = False
    energy_weapon_availability: Literal["commonplace", "exceptional", "artefacts"] = "commonplace"
    energy_guns_for_clerics: bool = False
    set_to_stun: bool = False
    # Quick equipment (CC2 p16-17): players may roll a starting kit instead of buying.
    quick_equipment: bool = False
    # Buying equipment (DW p19 makes it optional): roll 3d6 x 10 gp and shop.
    # Off, a class with a kit takes the kit; a class without one still buys
    # (aose/web/wizard_kit.py). OSE pins it on.
    buy_equipment: bool = True
    # Black powder firearms (CC1 p24-27): matchlock, wheellock and flintlock
    # guns, in play with this rule whatever Issue 1's content switch says.
    black_powder_firearms: bool = False
    firearms_for_clerics: bool = False
    firearm_armour_penetration: bool = False

    encumbrance: EncumbranceMode = "basic"
    # CC2 p29: the melee STR modifier is added to each packed band (slot encumbrance only)
    slot_str_modifier: bool = False

    # "B/X Options Only" (the core shelf's switch): not a rule but a filter on
    # the rule form. While on, the core content is B/X, a choose-one group
    # takes a B/X option where it has one, only optional rules the book marks
    # B/X are offered, and every other core rule is off
    # (parse_ruleset_from_form).
    bx_rules_only: bool = False

    # Core content: everything in the core books, or only what was in the 1981
    # Basic/Expert game (data/<game>/bx_content.yaml).
    core_content: CoreContent = "all"
    # Non-core sources (supplements, Carcass Crawler issues, adventures) whose
    # content is in play. Opt-in: a source added to the builder later stays out
    # of every existing ruleset until someone ticks it.
    content_sources: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _split_weapon_proficiency(cls, data: Any) -> Any:
        """Until 2026-12-08 Weapon proficiency also carried the non-proficiency
        penalty and specialisation. A ruleset that has it on but names neither
        split-out rule predates the split, so it keeps all three. Lives on the
        model so every stored ruleset (local files, hosted rows, drafts,
        presets, campaign policies) is read the same way."""
        if (isinstance(data, dict) and data.get("weapon_proficiency")
                and not data.keys() & _WEAPON_PROFICIENCY_PARTS):
            data = {**data, **dict.fromkeys(_WEAPON_PROFICIENCY_PARTS, True)}
        return data


def fixed_race_method(ruleset: RuleSet) -> RaceMethod | None:
    """The race method a ruleset fixes, or ``None`` when the player chooses
    (``demihumans == "both"``)."""
    if ruleset.demihumans == "race_and_class":
        return "race_and_class"
    if ruleset.demihumans == "demihuman_classes":
        return "demihuman_class"
    return None
