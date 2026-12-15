from pathlib import Path
from typing import Any

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from aose.engine.items import catalog_item
from aose.web.spa import page
from aose.engine.portraits import default_portrait
from aose.web.portrait_routes import draft_portrait_context
from aose.web.game_context import NO_GAME_MESSAGE, game_data, query_game, request_games

from aose.web.book import class_entry, race_entry, spell_entry
from aose.characters import (
    all_presets,
    delete_draft,
    default_preset,
    default_preset_id,
    load_draft,
    load_user_settings,
    new_character_id,
    new_draft_id,
    resolve_preset,
    save_character,
    save_draft,
)
from aose.engine.presets import preset_summary
from aose.engine.ability_mods import (
    ability_modifier,
    ability_warnings,
    apply_ability_adjustments,
    apply_racial_modifiers,
)
from aose.engine.alignment import allowed_alignments as _allowed_alignments
from aose.engine import spells as spell_engine
from aose.engine.dice import (
    hit_die_sides,
    labelled,
    hp_reroll_floor,
    roll_3d6_detailed,
    roll_die,
)
from aose.engine.equip import WieldError
from aose.engine.features import hp_best_of
from aose.engine.leveling import best_prime_req_bonus_pct, prime_req_bonus_pct
from aose.engine.feature_choices import (ChoiceError, effective_pick, roll_choice, taken_options,
                                         validate_choice)
from aose.engine.proficiency import (
    allowed_armor_ids,
    allowed_weapon_ids,
    base_weapon_id,
    shields_allowed,
    MAX_SPECIALISATIONS,
    specialisation_allowed,
    total_proficiency_slots,
    two_weapon_eligible,
)
from aose.engine.shop import (
    REMOVE_MODES,
    roll_starting_gold,
)
from aose.models import (
    Ability,
    AnimalInstance,
    CharacterSpec,
    ClassEntry,
    ContainerInstance,
    ItemInstance,
    MagicItemInstance,
    RuleSet,
    SpellSource,
    VehicleInstance,
)
from aose.models.ruleset import fixed_race_method
from aose.models.storage import StorageLocation
from aose.data.games import UnknownGameError, mapping_game_id
from aose.engine.sources import (
    class_spell_list_enabled,
    content_available,
    rule_allows,
    class_available,
    race_available,
    class_level_cap,
    class_open_to_race,
    race_for_class,
)
from aose.web.settings_routes import (
    _ruleset_view_context,
    ruleset_from_request_form,
)
from aose.engine import quick_equipment as qe
from aose.web.wizard_kit import (
    EQUIPMENT_KEYS,
    draft_parts,
    gear_method,
    gear_view,
    kit_applied,
    kit_assemble,
    kit_choose,
    kit_note,
    kit_roll,
    kit_unpick,
    kit_view,
    mark_applied,
    method_under,
    set_gear_method,
)

router = APIRouter(prefix="/wizard")


STEP_LABELS = {
    "preset": "Rules",
    "rules": "Customise",
    "abilities": "Abilities",
    "method": "Method",
    "race": "Race",
    "class": "Class",
    "adjust": "Adjustments",
    "class_setup": "HP & Skills",
    "identity": "Identity",
    "equipment": "Equipment",
    "review": "Review",
}


def _ruleset_of(draft: dict[str, Any]) -> RuleSet:
    return RuleSet(**draft.get("ruleset", {}))


def _race_method(draft: dict[str, Any]) -> str | None:
    """The draft's race method: fixed by its ruleset, else the player's pick
    (``draft["race_method"]``, under ``demihumans == "both"``), else None."""
    return fixed_race_method(_ruleset_of(draft)) or draft.get("race_method")


def _separate_race(draft: dict[str, Any]) -> bool:
    """Whether the draft picks race and class separately."""
    return _race_method(draft) == "race_and_class"


def _method_open(draft: dict[str, Any]) -> bool:
    """Whether the player picks the demihuman method (``demihumans == "both"``)."""
    return fixed_race_method(_ruleset_of(draft)) is None


RACE_METHODS = ("race_and_class", "demihuman_class")


def _wizard_steps(draft: dict[str, Any]) -> list[str]:
    """Build the ordered list of wizard steps that apply to *this* draft.

    An independent draft opens on the preset picker; the rule form (``rules``)
    follows only once the player chose Customise. A campaign draft has neither
    (the GM's rules apply). Steps gated by optional rules are inserted only
    when the rule is active. For a demihuman-class draft the race step is
    folded into the class step (race-as-class mode), so it drops out of the
    breadcrumb. Under ``demihumans == "both"`` a method step follows
    abilities; until it is answered the race step stays listed (pending), so
    the breadcrumb doesn't jump when the player picks race and class.
    """
    if draft.get("campaign_id"):
        steps = []
    else:
        steps = ["preset", "rules"] if draft.get("customised") else ["preset"]
    steps.append("abilities")
    if _method_open(draft):
        steps.append("method")
    if _separate_race(draft) or _race_method(draft) is None:
        steps.append("race")
    steps += ["class", "adjust", "class_setup", "identity", "equipment", "review"]
    return steps
ABILITY_ORDER = [Ability.STR, Ability.INT, Ability.WIS, Ability.DEX, Ability.CON, Ability.CHA]
ALIGNMENT_LABELS = {"law": "Lawful", "neutral": "Neutral", "chaos": "Chaotic"}

# Multiple Classes optional rule: a character may be of up to three classes.
MAX_CLASSES = 3


def _drafts_dir(request: Request) -> Path:
    return request.state.drafts_dir


def _characters_dir(request: Request) -> Path:
    return request.state.characters_dir


def _draft_beyond_view(draft: dict, games) -> bool:
    """A draft started with full access, after the user moved to the public
    view: it may name content the view lacks (aose/data/games.py)."""
    from aose.data.games import _strings, _without_rules, rules_beyond_view
    game = mapping_game_id(draft)
    removed = games.removed.get(game, frozenset())
    if not removed.isdisjoint(_strings(_without_rules(draft))):
        return True
    return rules_beyond_view(_ruleset_of(draft), games.get(game), games.full.get(game))


def _load(request: Request, draft_id: str) -> dict[str, Any]:
    """The draft, or a 404: none by that id, or its game has no pack here
    (the message a character of that game gets). Cancel never loads, so a
    draft of a removed game can still be deleted."""
    try:
        draft = load_draft(draft_id, _drafts_dir(request))
    except FileNotFoundError:
        raise HTTPException(404, f"Draft '{draft_id}' not found")
    games = request_games(request)
    try:
        games.get(mapping_game_id(draft))
    except UnknownGameError:
        raise HTTPException(404, NO_GAME_MESSAGE)
    if games.is_public_view and _draft_beyond_view(draft, games):
        from aose.characters.storage import NotInView
        raise NotInView(str(draft.get("name") or ""))
    if draft.get("campaign_id"):
        policy = _campaign_rules(request, draft["campaign_id"])
        if (draft.get("campaign_rules_revision") != policy["rules_revision"]
                or _ruleset_of(draft) != policy["ruleset"]):
            raise HTTPException(409, "The GM changed this campaign's rules. Start a new campaign character.")
        draft["campaign_name"] = policy["name"]
        if draft.get("retainer") and not policy["is_referee"]:
            raise HTTPException(403, "Only the campaign's referee can build its retainers.")
        # Strict Mode is not part of the policy comparison above: toggling it
        # never 409s a draft. It is read live on every request instead.
        request.state.wizard_strict = (draft["campaign_id"], policy["strict_mode"])
        # Shown in the rules digest only: the wizard shop never sells magic.
        request.state.wizard_no_magic_shop = policy["no_magic_shop"]
    return draft


def _draft_strict(request: Request, draft: dict[str, Any]) -> bool:
    """Whether Strict Mode governs this draft right now.

    Only a campaign draft can be strict, and only while its campaign is: the
    flag is the campaign's live restriction (``campaigns.strict_mode``), never
    stored on the draft. A draft rolled under strict-off keeps its rolls; from
    the next request the strict locks apply."""
    from aose.campaigns.service import CampaignService
    from aose.characters.database import HostedCharacters
    campaign_id = draft.get("campaign_id")
    if not campaign_id or draft.get("retainer"):
        return False   # a referee building a retainer is never held to Strict Mode
    cached = getattr(request.state, "wizard_strict", None)
    if cached is not None and cached[0] == campaign_id:
        return bool(cached[1])
    owner = _characters_dir(request)
    if not isinstance(owner, HostedCharacters):
        return False
    return CampaignService(owner.database).strict_for_campaign(campaign_id)


def _campaign_rules(request: Request, campaign_id: str):
    from aose.campaigns.service import CampaignError, CampaignService
    from aose.characters.database import HostedCharacters
    from aose.web.auth.workspace import current_uid
    owner = _characters_dir(request)
    uid = current_uid(request)
    if not isinstance(owner, HostedCharacters) or uid is None:
        raise HTTPException(404, "Campaign not found")
    try:
        return CampaignService(owner.database).creation_rules(campaign_id, uid)
    except CampaignError as exc:
        raise HTTPException(exc.status, exc.message)


def _has_class_pick(draft: dict[str, Any]) -> bool:
    return "class_id" in draft or "class_ids" in draft


def _has_hp(draft: dict[str, Any]) -> bool:
    return "hp_roll" in draft or "hp_rolls" in draft


def _class_ids(draft: dict[str, Any]) -> list[str]:
    """Return the picked class ids regardless of single/multi-class storage."""
    if "class_ids" in draft:
        return list(draft["class_ids"])
    if "class_id" in draft:
        return [draft["class_id"]]
    return []


def _casts_at_level_1(cls) -> bool:
    """True if the class casts at L1: has a spell list and either L1 spell slots
    (arcane/divine) or L1 mental powers known."""
    row = cls.progression.get(1)
    return bool(cls.spell_lists) and bool(row and (row.spell_slots or row.powers_known))


# ── Downstream-clear helpers (used when the user navigates back and changes
# an earlier choice — keeps the draft from carrying stale data) ───────────

def _clear_kit(draft: dict[str, Any]) -> None:
    """A kit belongs to the race it was rolled for (its ``by_size`` and
    ``kit_swaps`` substitutions): an applied kit's gear goes with it, and so do
    stored parts. Bought gear (no kit) stays."""
    if kit_applied(draft):
        for key in EQUIPMENT_KEYS:
            draft.pop(key, None)
    elif (draft.get("kit") or {}).get("parts"):
        draft.pop("kit", None)


def _clear_after_abilities(draft: dict[str, Any]) -> None:
    _clear_kit(draft)
    for k in ("race_id", "age", "age_race", "lifespan", "lifespan_race", "class_id", "class_ids", "ability_adjustments",
              "hp_roll", "hp_rolls", "hp_sets", "proficiencies",
              "spellcasting", "spellbooks", "starting_books", "spell_sources", "placed_sources", "spells_done", "languages", "cult",
              "feature_choices", "_has_feature_choices", "_feature_choice_group_ids", "_roll_group_ids",
              "picks"):
        draft.pop(k, None)


def _clear_after_race(draft: dict[str, Any]) -> None:
    # age: a starting age belongs to the race it was set for
    for k in ("age", "age_race", "lifespan", "lifespan_race", "class_id", "class_ids", "ability_adjustments",
              "hp_roll", "hp_rolls", "hp_sets", "proficiencies",
              "spellcasting", "spellbooks", "starting_books", "spell_sources", "placed_sources", "spells_done", "languages", "cult",
              "feature_choices", "_has_feature_choices", "_feature_choice_group_ids", "_roll_group_ids",
              "picks"):
        draft.pop(k, None)


def _clear_after_class(draft: dict[str, Any]) -> None:
    # A class change can invalidate the chosen alignment (e.g. picking paladin
    # after choosing chaos). name and secondary_skill don't depend on class.
    for k in ("ability_adjustments", "hp_roll", "hp_rolls", "hp_sets", "proficiencies",
              "spellcasting", "spellbooks", "starting_books", "spell_sources", "placed_sources", "spells_done", "alignment", "languages", "cult",
              "feature_choices", "_has_feature_choices", "_feature_choice_group_ids", "_roll_group_ids",
              "picks"):
        draft.pop(k, None)


def _feature_choices_complete(draft: dict[str, Any]) -> bool:
    """Every required feature-choice group has a rolled (or overridden) entry."""
    group_ids = draft.get("_feature_choice_group_ids", [])
    chosen = draft.get("feature_choices", {})
    return all(gid in chosen for gid in group_ids)


def _class_setup_complete(draft: dict[str, Any]) -> bool:
    """The consolidated Class Setup step is complete when HP is rolled AND
    weapon proficiencies are chosen (if the rule is on) AND starting spells are
    chosen (if any picked class casts at L1) AND feature choices are made (if
    any picked class/race has feature_choices groups)."""
    rs = _ruleset_of(draft)
    if not _has_hp(draft):
        return False
    if rs.weapon_proficiency and "proficiencies" not in draft:
        return False
    if draft.get("spellcasting") and not draft.get("spells_done"):
        return False
    if draft.get("_has_feature_choices") and not _feature_choices_complete(draft):
        return False
    return True


def alignments_label(alignments) -> str:
    from aose.engine.cults import alignments_label as _label
    return _label(alignments)


def _draft_cult(draft: dict[str, Any], data):
    """The draft's chosen cult while it may still be worshipped: its rule and
    book are on, a picked class casts clerical spells, and the class's (and,
    once chosen, the character's) alignment fits."""
    from aose.engine.cults import cult_eligible
    cult = data.cults.get(draft.get("cult") or "")
    if cult is None:
        return None
    classes = [data.classes[c] for c in _class_ids(draft) if c in data.classes]
    if not cult_eligible(cult, classes, _ruleset_of(draft), data, draft.get("alignment")):
        return None
    return cult


def _draft_weapon_classes(draft: dict[str, Any], data) -> list:
    """The picked classes for weapon permissions, with a demon lord cult's
    weapons in place of the cleric's blunt-only doctrine (DG p15)."""
    from aose.engine.cults import apply_weapon_doctrine
    classes = [data.classes[c] for c in _class_ids(draft) if c in data.classes]
    return apply_weapon_doctrine(classes, _draft_cult(draft, data))


def _draft_bar(draft: dict[str, Any], data):
    """The draft's kindred bar (``features.kindred_bar``): the weapons its race
    can't use at Level 1. None of a race-as-class draft's race features apply."""
    from aose.engine.features import kindred_bar, kindred_bar_before_class
    from aose.engine.proficiency import NO_BAR
    from aose.models import ClassEntry
    race_id = draft.get("race_id")
    if race_id not in data.races:
        return NO_BAR
    if not _class_ids(draft):
        return kindred_bar_before_class(data.races[race_id], _ruleset_of(draft),
                                        _race_method(draft))
    probe = CharacterSpec(
        name="draft", abilities={a: 10 for a in ("STR", "INT", "WIS", "DEX", "CON", "CHA")},
        race_id=race_id, alignment="neutral",
        classes=[ClassEntry(class_id=c, level=1, hp_rolls=[1]) for c in _class_ids(draft)],
        ruleset=_ruleset_of(draft), race_method=_race_method(draft),
        feature_choices=dict(draft.get("feature_choices", {})))
    return kindred_bar(probe, data)


def _unequip_barred(draft: dict[str, Any], data) -> None:
    """A race or class change can bar a weapon the draft holds equipped: put
    it down and say why on the Equipment step."""
    from aose.engine.items import effective_item
    from aose.models import Weapon
    bar = _draft_bar(draft, data)
    if not bar:
        return
    for raw in draft.get("items", []):
        if raw.get("equip") not in ("main_hand", "off_hand"):
            continue
        item = effective_item(ItemInstance.model_validate(raw), data)
        if isinstance(item, Weapon) and bar.refuses(item):
            raw["equip"] = None
            draft.setdefault("equipment_notices", []).append(
                f"{item.name} unequipped: {bar.reason(item)}")


def _faith_context(draft: dict[str, Any], data) -> dict:
    """The Faith section of HP & Skills: shown to clerical casters while any
    cult rule is on (CC4 p10, CC6 p10, DG p15). Optional; never blocks Next."""
    from aose.engine.cults import available_cults, is_clerical_caster
    from aose.sheet.faith import faith_groups
    classes = [data.classes[c] for c in _class_ids(draft) if c in data.classes]
    cults = available_cults(_ruleset_of(draft), data)
    show = bool(cults) and any(is_clerical_caster(c) for c in classes)
    cult = _draft_cult(draft, data)
    return {
        "show_faith": show,
        "faith_cults": faith_groups(cults, data, classes) if show else [],
        "faith_selected": cult.id if cult else None,
    }


def _identity_complete(draft: dict[str, Any], data) -> bool:
    """Identity is complete once name and alignment are set (and the secondary
    skill, when that rule is on; a kindred's background is optional)."""
    if not draft.get("name"):
        return False
    if "alignment" not in draft:
        return False
    table = _skill_table(draft, data)
    if table is not None and not table.optional and "secondary_skill" not in draft:
        return False
    if _age_rolls(draft, data) and "age" not in draft:
        return False
    return True


def _next_incomplete_step(draft: dict[str, Any], data) -> str:
    if "abilities" not in draft or not draft.get("abilities_confirmed"):
        return "abilities"
    if _race_method(draft) is None:
        return "method"
    # In race-as-class mode, race_id is assigned by the class POST handler,
    # so we don't have a standalone race step to send the user to.
    if _separate_race(draft) and "race_id" not in draft:
        return "race"
    if not _has_class_pick(draft):
        return "class"
    if "ability_adjustments" not in draft:
        return "adjust"
    if not _class_setup_complete(draft):
        return "class_setup"
    if not _identity_complete(draft, data):
        return "identity"
    if "gold" not in draft:
        return "equipment"
    return "review"


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _next_step_redirect(draft_id: str, draft: dict[str, Any], data) -> RedirectResponse:
    """Send the player to the draft's next incomplete step."""
    return _redirect(f"/wizard/{draft_id}/{_next_incomplete_step(draft, data)}")


def _base_context(request: Request, draft_id: str, draft: dict, current_step: str) -> dict:
    """Build the template context, including per-step state (done/current/todo)
    so the breadcrumb can render completed steps as back-navigation links."""
    data = game_data(request, draft)   # records the draft's game for every step
    steps = _wizard_steps(draft)
    labels = {**STEP_LABELS, "race": data.game.terms.race}   # the game names its race step
    current_index = steps.index(current_step)
    next_incomplete = _next_incomplete_step(draft, data)
    try:
        next_idx = steps.index(next_incomplete)
    except ValueError:
        next_idx = len(steps)  # ruleset changed; treat all as done

    floor_idx = _strict_floor_index(draft, steps, _draft_strict(request, draft))
    step_states: list[dict] = []
    for i, step in enumerate(steps):
        if step == current_step:
            state = "current"
        elif i < next_idx:
            state = "locked" if i < floor_idx else "done"
        else:
            state = "todo"
        step_states.append({
            "id": step,
            "label": labels[step],
            "state": state,
        })

    return {
        "draft_id": draft_id,
        "draft": draft,
        "current_step": current_step,
        "current_step_index": current_index,
        "wizard_steps": steps,
        "step_states": step_states,
        "campaign_name": draft.get("campaign_name"),
        "campaign_id": draft.get("campaign_id"),
    }


def _gate(request: Request, draft: dict, required_step: str, draft_id: str) -> RedirectResponse | None:
    """Redirect to the next incomplete step if the user is past their progress
    — or has wandered into a step that the active ruleset doesn't include."""
    steps = _wizard_steps(draft)
    data = game_data(request, draft)
    if required_step not in steps:
        # Rule turned off after the user landed here; bounce them forward.
        return _next_step_redirect(draft_id, draft, data)
    next_step = _next_incomplete_step(draft, data)
    if steps.index(required_step) > steps.index(next_step):
        return _redirect(f"/wizard/{draft_id}/{next_step}")
    return None


def _strict_floor_index(draft: dict[str, Any], steps: list[str], strict: bool) -> int:
    """Earliest step index navigable under Strict Mode (0 when Strict is off).

    Rolling abilities locks the preset and rules steps; rolling HP locks every step before
    the HP page (``class_setup``). The floor only ever rises."""
    if not strict:
        return 0
    floor = 0
    if "abilities" in draft or draft.get("ability_dice"):
        floor = max(floor, steps.index("abilities"))
    if _has_hp(draft) or draft.get("hp_sets"):
        floor = max(floor, steps.index("class_setup"))
    return floor


def _strict_back_gate(request: Request, draft: dict[str, Any], step: str,
                      draft_id: str) -> RedirectResponse | None:
    """Redirect forward when *step* is below the Strict-Mode lock floor."""
    steps = _wizard_steps(draft)
    if step not in steps:
        return None
    if steps.index(step) < _strict_floor_index(draft, steps, _draft_strict(request, draft)):
        return _next_step_redirect(draft_id, draft, game_data(request, draft))
    return None


def _next_unrolled_ability(draft: dict[str, Any]) -> str | None:
    """The next ability (in STR→CHA order) still to roll, or None when done."""
    if "abilities" in draft:
        return None
    rolled = draft.get("ability_dice") or {}
    return next((a.value for a in ABILITY_ORDER if a.value not in rolled), None)


def _roll_next_ability(draft: dict[str, Any]) -> None:
    """Roll 3d6 for the next ability in order (one button press per score).

    Abilities are always 3d6 down the line — there are no alternate methods.
    Each score's dice are kept in ``draft["ability_dice"]`` (draft-only, never
    persisted to the character); ``draft["abilities"]`` appears only once all
    six are rolled, so everything downstream still sees a complete set or none.
    """
    name = _next_unrolled_ability(draft)
    if name is None:
        return
    rolled = draft.setdefault("ability_dice", {})
    with labelled(name):
        rolled[name] = roll_3d6_detailed()
    if len(rolled) == len(ABILITY_ORDER):
        draft["abilities"] = {a.value: sum(rolled[a.value]) for a in ABILITY_ORDER}


def _may_start_over(draft: dict[str, Any], strict: bool) -> bool:
    """Roll again (start over at STR) is free unless Strict Mode holds a
    complete, non-hopeless set."""
    if not strict:
        return True
    if "abilities" not in draft:
        return False
    return ability_warnings(draft["abilities"])["subpar"]


@router.get("/new")
async def new_wizard(request: Request, campaign_id: str | None = None, retainer: int = 0):
    """Start a draft: the user's own, a campaign character (one-use start
    from the campaign page), or — ``retainer=1`` — a retainer the campaign's
    referee builds to offer for hire (its own one-use start)."""
    from aose.characters.database import HostedCharacters
    characters_dir = _characters_dir(request)
    policy = None
    if retainer and not campaign_id:
        raise HTTPException(400, "A retainer is built for a campaign.")
    if campaign_id:
        start = "campaign_retainer_wizard_start" if retainer else "campaign_wizard_start"
        if ("session" not in request.scope
                or request.session.pop(start, None) != campaign_id):
            raise HTTPException(403, "Start character creation from the campaign page.")
        policy = _campaign_rules(request, campaign_id)
        if retainer and not policy["is_referee"]:
            raise HTTPException(403, "Only the campaign's referee can build its retainers.")
    if policy:
        # A campaign's characters play the campaign's game; ?game= may only agree.
        game_id = policy["game"]
        if not request_games(request).is_available(game_id):
            from aose.campaigns.service import UNAVAILABLE_GAME_MESSAGE
            raise HTTPException(404, UNAVAILABLE_GAME_MESSAGE)
        requested = request.query_params.get("game")
        if requested and requested != game_id:
            raise HTTPException(400, "This campaign is for another game.")
    else:
        game_id = query_game(request)
    data = game_data(request, game_id)
    while True:
        draft_id = new_draft_id()
        if (_drafts_dir(request) / f"{draft_id}.json").exists():
            continue
        if isinstance(characters_dir, HostedCharacters):
            with characters_dir.database.connect() as conn:
                used = conn.execute("""SELECT 1 FROM hosted_finalizations
                    WHERE owner_uid = ? AND draft_id = ?""", (characters_dir.uid, draft_id)).fetchone()
            if used:
                continue
        break
    # Abilities are rolled by the player on the abilities step, not here.
    if policy:
        draft: dict[str, Any] = {
            "ruleset": policy["ruleset"].model_dump(), "campaign_id": policy["id"],
            "campaign_name": policy["name"], "campaign_rules_revision": policy["rules_revision"],
            "rules_confirmed": True}
        if retainer:
            draft["retainer"] = True
    else:   # the user's default preset (Beginner until they pick one)
        preset = default_preset(data, load_user_settings(request.state.settings_path))
        draft = {"ruleset": preset.ruleset.model_dump(), "preset_id": preset.id,
                 "customised": False}
    save_draft(draft_id, draft, _drafts_dir(request))
    # Straight to rolling abilities: the rules are one tab back.
    return _redirect(f"/wizard/{draft_id}/{_next_incomplete_step(draft, data)}")


# ── Rules preset (the first step of an independent character) ───────────

CUSTOM_PRESET_ID = "custom"


@router.get("/{draft_id}/preset", response_class=HTMLResponse)
async def get_preset(request: Request, draft_id: str):
    """Built-in presets, then the user's own, then Customise. The draft's
    preset is selected (none when it has since been deleted)."""
    draft = _load(request, draft_id)
    if draft.get("campaign_id"):
        return _redirect(f"/wizard/{draft_id}/abilities")
    blocked = _strict_back_gate(request, draft, "preset", draft_id)
    if blocked:
        return blocked
    data = game_data(request, draft)
    selected = draft.get("preset_id")
    ctx = _base_context(request, draft_id, draft, "preset")
    user_settings = load_user_settings(request.state.settings_path)
    default_id = default_preset_id(data, user_settings)
    ctx["presets"] = [{
        "id": p.id, "name": p.name, "summary": preset_summary(p.ruleset, data),
        "builtin": p.builtin, "selected": p.id == selected, "default": p.id == default_id,
    } for p in all_presets(data, user_settings)]
    ctx["customise"] = {"id": CUSTOM_PRESET_ID, "selected": selected == CUSTOM_PRESET_ID}
    return page(request, "wizard", ctx)


@router.post("/{draft_id}/preset")
async def post_preset(request: Request, draft_id: str):
    """A preset snapshots its ruleset into the draft (targeted clears for any
    rule that changed) and the wizard moves on. Customise opens the rule form
    seeded from the preset named by ``seed`` (the one picked last on the
    page), or the draft's current rules without one. Neither changes the
    user's default preset (that is chosen on the settings page)."""
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    if draft.get("campaign_id"):
        raise HTTPException(403, "Campaign rules are controlled by the GM.")
    blocked = _strict_back_gate(request, draft, "preset", draft_id)
    if blocked:
        return blocked
    form = await request.form()
    preset_id = str(form.get("preset_id", ""))
    settings_path = request.state.settings_path
    user_settings = load_user_settings(settings_path)
    if preset_id == CUSTOM_PRESET_ID:
        seed = resolve_preset(data, user_settings, str(form.get("seed", "")))
        if seed is not None:
            _apply_rule_changes(draft, _ruleset_of(draft), seed.ruleset, data)
        draft.update(preset_id=CUSTOM_PRESET_ID, customised=True)
        save_draft(draft_id, draft, _drafts_dir(request))
        return _redirect(f"/wizard/{draft_id}/rules")
    preset = resolve_preset(data, user_settings, preset_id)
    if preset is None:
        raise HTTPException(400, "Pick one of the presets, or Customise.")
    _apply_rule_changes(draft, _ruleset_of(draft), preset.ruleset, data)
    draft.update(preset_id=preset.id, customised=False)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _next_step_redirect(draft_id, draft, data)


# ── Per-character ruleset (after Customise on the preset step) ────────────

@router.get("/{draft_id}/rules", response_class=HTMLResponse)
async def get_rules(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    if draft.get("campaign_id"):
        return _redirect(f"/wizard/{draft_id}/abilities")
    if not draft.get("customised"):
        return _redirect(f"/wizard/{draft_id}/preset")
    blocked = _strict_back_gate(request, draft, "rules", draft_id)
    if blocked:
        return blocked
    ruleset = _ruleset_of(draft)
    ctx = _base_context(request, draft_id, draft, "rules")
    ctx.update(_ruleset_view_context(request, ruleset))
    return page(request, "wizard", ctx)


def _apply_rule_changes(draft: dict[str, Any], old_rs: RuleSet, new_rs: RuleSet, data=None) -> None:
    """Save the new ruleset on the draft and apply targeted clears for any
    rule changes that would invalidate downstream choices.

    Cascading clears (most disruptive first):

    * abilities not yet rolled (safety) → re-seed abilities + clear from race down.
    * demihumans change → clear race + class + below (the race-as-class
      flow restructures both steps).
    * lift_demihuman_restrictions toggle → clear class + below (mirrors a race
      change, so an on→off flip can't leave a now-illegal class/level pick).
    * reroll_1s_2s_hp_l1 or advanced_hit_dice change → clear hp_roll(s) only.
    * weapon_proficiency or weapon_specialisation change → clear
      proficiencies only (slots spent on specialising come back).
    * multiclassing turned OFF while a combo is picked → clear class + below.
    * quick_equipment turned OFF → drop the kit-or-buy choice, and a kit
      draft's equipment step with it.
    * buy_equipment turned OFF while the draft buys and the new rules leave
      it only the kit → drop the choice and the bought gear and gold with it
      (nothing bought under the old rules survives; kit gear is never touched).
    """
    old_method = (method_under(old_rs, draft, data, _class_ids(draft))
                  if data is not None else None)
    draft["ruleset"] = new_rs.model_dump()
    if new_rs != old_rs:
        # Pending (unsaved) picks were made under the old rules.
        draft.pop("picks", None)

    # A cult whose book or rule is now off is no longer chosen.
    if data is not None and draft.get("cult"):
        from aose.engine.cults import cult_available
        cult = data.cults.get(draft["cult"])
        if cult is None or not cult_available(cult, new_rs, data):
            draft.pop("cult", None)

    # Equipment clears apply regardless of how far through the wizard the draft is.
    if old_rs.two_weapon_fighting and not new_rs.two_weapon_fighting and data is not None:
        from aose.models import Weapon as _W
        items = [ItemInstance.model_validate(i) for i in draft.get("items", [])]
        changed = False
        for inst in items:
            if inst.equip == "off_hand":
                base = catalog_item(inst, data)
                if isinstance(base, _W):
                    inst.equip = None
                    changed = True
        if changed:
            draft["items"] = [i.model_dump() for i in items]

    if old_rs.quick_equipment and not new_rs.quick_equipment:
        # The kit-or-buy choice goes with the rule: a kit's equipment step is
        # cleared, bought gear stays. Turning the rule on clears nothing. The
        # kit may be in force without a stored choice (a pack's default_method).
        if (draft.get("gear_method") == "kit" or old_method == "kit"
                or kit_applied(draft)):
            for key in EQUIPMENT_KEYS:
                draft.pop(key, None)
        draft.pop("gear_method", None)

    if old_rs.buy_equipment and not new_rs.buy_equipment and data is not None:
        if (old_method == "buy" and not kit_applied(draft)
                and method_under(new_rs, draft, data, _class_ids(draft)) == "kit"):
            for key in EQUIPMENT_KEYS:
                draft.pop(key, None)
        if draft.get("gear_method") == "buy":
            draft.pop("gear_method")

    if new_rs.demihumans != old_rs.demihumans:
        # A method picked under "both" belongs to the old mode.
        draft.pop("race_method", None)

    if "abilities" not in draft:
        return

    if new_rs.demihumans != old_rs.demihumans:
        _clear_after_abilities(draft)
        return

    if new_rs.lift_demihuman_restrictions != old_rs.lift_demihuman_restrictions:
        _clear_after_race(draft)

    if (new_rs.reroll_1s_2s_hp_l1 != old_rs.reroll_1s_2s_hp_l1
            or new_rs.advanced_hit_dice != old_rs.advanced_hit_dice):
        draft.pop("hp_roll", None)
        draft.pop("hp_rolls", None)
        draft.pop("hp_sets", None)

    if new_rs.human_racial_abilities != old_rs.human_racial_abilities:
        # HP best-of (Blessed) eligibility AND post-racial scores changed; clear the HP roll
        # and any ability adjustments computed off the old post-racial baseline.
        draft.pop("hp_roll", None)
        draft.pop("hp_rolls", None)
        draft.pop("hp_sets", None)
        draft.pop("ability_adjustments", None)
        draft.pop("languages", None)

    if (new_rs.weapon_proficiency != old_rs.weapon_proficiency
            or new_rs.weapon_specialisation != old_rs.weapon_specialisation):
        draft.pop("proficiencies", None)

    if new_rs.age_lifespan != old_rs.age_lifespan:
        # A rolled age becomes a typed one when the rule goes off; a typed
        # age gives way to a roll when it comes on.
        for k in ("age_race", "lifespan", "lifespan_race"):
            draft.pop(k, None)
        if new_rs.age_lifespan:
            draft.pop("age", None)

    if old_rs.combat_talents and not new_rs.combat_talents:
        fc = dict(draft.get("feature_choices", {}))
        removed = fc.pop("combat_talents", [])
        draft["feature_choices"] = fc
        # Drop talent-granted specialisation(s) and Slayer params.
        if "weapon_specialist" in removed:
            draft["weapon_specialisations"] = []
        draft["choice_params"] = {k: v for k, v in draft.get("choice_params", {}).items()
                                  if k.partition("#")[0] not in removed}

    if old_rs.cantrips and not new_rs.cantrips and data is not None:
        books = dict(draft.get("spellbooks", {}))
        for cid, ids in books.items():
            books[cid] = [sid for sid in ids
                          if sid in data.spells and data.spells[sid].level != 0]
        draft["spellbooks"] = books

    if not new_rs.multiclassing and "class_ids" in draft:
        _clear_after_race(draft)

    if data is not None and (new_rs.content_sources != old_rs.content_sources
                             or new_rs.core_content != old_rs.core_content):
        race_id = draft.get("race_id")
        if race_id in data.races and not content_available(data.races[race_id], new_rs):
            _clear_after_abilities(draft)
            return
        for cid in _class_ids(draft):
            if cid in data.classes and not content_available(data.classes[cid], new_rs):
                _clear_after_race(draft)
                break


@router.post("/{draft_id}/rules")
async def post_rules(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    if draft.get("campaign_id"):
        raise HTTPException(403, "Campaign rules are controlled by the GM.")
    blocked = _strict_back_gate(request, draft, "rules", draft_id)
    if blocked:
        return blocked
    form = await request.form()
    new_rs = ruleset_from_request_form(request, form, data)
    old_rs = _ruleset_of(draft)
    _apply_rule_changes(draft, old_rs, new_rs, data)
    # A posted rule form is the player's own ruleset, whichever way they came.
    draft.update(preset_id=CUSTOM_PRESET_ID, customised=True)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _next_step_redirect(draft_id, draft, data)


@router.post("/{draft_id}/abilities/roll")
async def post_abilities_roll(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    blocked = _strict_back_gate(request, draft, "abilities", draft_id)
    if blocked:
        return blocked
    if _next_unrolled_ability(draft) is None:
        raise HTTPException(400, "All six ability scores are rolled — use Roll again to start over.")
    if not draft.get("ability_dice"):
        # first score of a fresh set: nothing downstream can stand on it yet
        _clear_after_abilities(draft)
        draft.pop("abilities_confirmed", None)
    _roll_next_ability(draft)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/abilities")


@router.post("/{draft_id}/abilities/reset")
async def post_abilities_reset(request: Request, draft_id: str):
    """Roll again: wipe every rolled score and start over at STR."""
    draft = _load(request, draft_id)
    blocked = _strict_back_gate(request, draft, "abilities", draft_id)
    if blocked:
        return blocked
    if not _may_start_over(draft, _draft_strict(request, draft)):
        raise HTTPException(400, "Ability scores are already rolled and locked.")
    _clear_after_abilities(draft)
    for key in ("abilities", "ability_dice", "abilities_confirmed", "abilities_set"):
        draft.pop(key, None)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/abilities")


@router.post("/{draft_id}/abilities/set")
async def post_abilities_set(request: Request, draft_id: str):
    """Set the six scores outright (3–18): a referee building a retainer may
    set them instead of rolling. Replaces whatever was rolled or set."""
    draft = _load(request, draft_id)
    if not draft.get("retainer"):
        raise HTTPException(403, "Ability scores are rolled, 3d6 in order.")
    form = await request.form()
    scores: dict[str, int] = {}
    for ab in ABILITY_ORDER:
        try:
            value = int(str(form.get(ab.value, "")).strip())
        except ValueError:
            raise HTTPException(400, f"{ab.value} must be a number from 3 to 18.")
        if not 3 <= value <= 18:
            raise HTTPException(400, f"{ab.value} must be a number from 3 to 18.")
        scores[ab.value] = value
    _clear_after_abilities(draft)
    for key in ("ability_dice", "abilities_confirmed"):
        draft.pop(key, None)
    draft["abilities"] = scores
    draft["abilities_set"] = True
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/abilities")


@router.get("/{draft_id}/abilities", response_class=HTMLResponse)
async def get_abilities(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    blocked = _strict_back_gate(request, draft, "abilities", draft_id)
    if blocked:
        return blocked
    ctx = _base_context(request, draft_id, draft, "abilities")
    complete = "abilities" in draft
    ctx["abilities_rolled"] = complete
    ctx["next_ability"] = _next_unrolled_ability(draft)
    ability_dice = draft.get("ability_dice") or {}
    rows = []
    for ab in ABILITY_ORDER:
        if complete:
            score = draft["abilities"][ab.value]
        elif ab.value in ability_dice:
            score = sum(ability_dice[ab.value])
        else:
            score = None
        rows.append({
            "name": ab.value,
            "score": score,
            "modifier": None if score is None else ability_modifier(score),
            "dice": ability_dice.get(ab.value),
        })
    ctx["ability_rows"] = rows
    # A referee building a retainer may set the scores instead of rolling.
    ctx["can_set_abilities"] = bool(draft.get("retainer"))
    ctx["abilities_set"] = bool(draft.get("abilities_set"))
    if draft.get("campaign_id"):
        from aose.web.settings_routes import ruleset_summary_view
        ctx["campaign_rules"] = ruleset_summary_view(
            _ruleset_of(draft), game_data(request, draft), strict=_draft_strict(request, draft),
            no_magic_shop=getattr(request.state, "wizard_no_magic_shop", None))
    if complete:
        ctx.update(ability_warnings(draft["abilities"]))  # subpar, all_low, very_low
        ctx["can_reroll"] = _may_start_over(draft, _draft_strict(request, draft))
    return page(request, "wizard", ctx)


@router.post("/{draft_id}/abilities")
async def post_abilities(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    blocked = _strict_back_gate(request, draft, "abilities", draft_id)
    if blocked:
        return blocked
    if "abilities" not in draft:
        return _redirect(f"/wizard/{draft_id}/abilities")
    draft["abilities_confirmed"] = True
    save_draft(draft_id, draft, _drafts_dir(request))
    return _next_step_redirect(draft_id, draft, data)


# ── Demihuman method (only when the rules leave it to the player) ─────────

@router.get("/{draft_id}/method", response_class=HTMLResponse)
async def get_method(request: Request, draft_id: str):
    """Race and class, or a demihuman class (PB p13, p18). Offered only under
    ``demihumans == "both"``; a fixed ruleset bounces forward."""
    draft = _load(request, draft_id)
    blocked = _strict_back_gate(request, draft, "method", draft_id)
    if blocked:
        return blocked
    redirect = _gate(request, draft, "method", draft_id)
    if redirect:
        return redirect
    ctx = _base_context(request, draft_id, draft, "method")
    chosen = draft.get("race_method")
    terms = game_data(request, draft).game.terms   # the draft's own game's words
    race = terms.race
    ctx["methods"] = [
        {"id": "race_and_class", "name": f"{race} and class",
         "summary": f"Choose {terms.a_race}, then a class allowed to it.",
         "selected": chosen == "race_and_class"},
        {"id": "demihuman_class", "name": terms.race_class,
         "summary": terms.race_class_summary,
         "selected": chosen == "demihuman_class"},
    ]
    ctx["ability_summary"] = _ability_summary(draft["abilities"])
    return page(request, "wizard", ctx)


@router.post("/{draft_id}/method")
async def post_method(request: Request, draft_id: str, race_method: str = Form(...)):
    """Record the player's method. Changing it restructures the race and class
    steps, so every pick after abilities is cleared (as toggling the mode)."""
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    blocked = _strict_back_gate(request, draft, "method", draft_id)
    if blocked:
        return blocked
    if not _method_open(draft):
        raise HTTPException(
            400, f"These rules fix how {data.game.terms.demihumans.lower()} are played.")
    if race_method not in RACE_METHODS:
        terms = data.game.terms
        raise HTTPException(
            400, f"Choose {terms.race.lower()} and class, or a {terms.race_class.lower()}.")
    if "abilities" not in draft or not draft.get("abilities_confirmed"):
        return _redirect(f"/wizard/{draft_id}/abilities")
    if draft.get("race_method") != race_method:
        _clear_after_abilities(draft)
        draft["race_method"] = race_method
    save_draft(draft_id, draft, _drafts_dir(request))
    return _next_step_redirect(draft_id, draft, data)


def _ability_summary(abilities: dict[str, int]) -> list[dict[str, int | str]]:
    """Six-entry strip (name/score/modifier) for the race & class step header."""
    return [
        {
            "name": ab.value,
            "score": abilities[ab.value],
            "modifier": ability_modifier(abilities[ab.value]),
        }
        for ab in ABILITY_ORDER
    ]


def _meets_ability_requirements(reqs: dict[Ability, int], abilities: dict[str, int]) -> bool:
    return all(abilities.get(ab.value, 0) >= score for ab, score in reqs.items())


def _flat_xp_bonus(draft: dict[str, Any], data, cls, abilities: dict[str, int]) -> int:
    """The XP adjustment beyond the prime requisite that the draft's race and
    ``cls`` would grant (unconditional ``xp_bonus`` modifiers), read the way
    the sheet reads it (``leveling.xp_adjustment_pct``) from a probe spec."""
    from aose.engine.leveling import xp_adjustment_pct
    from aose.models import ClassEntry
    probe = CharacterSpec(
        name="draft", abilities=dict(abilities), race_id=draft["race_id"], alignment="neutral",
        classes=[ClassEntry(class_id=cls.id, level=1, hp_rolls=[1])],
        ruleset=_ruleset_of(draft), race_method=_race_method(draft),
        feature_choices=dict(draft.get("feature_choices", {})))
    return xp_adjustment_pct(probe, data, cls) - prime_req_bonus_pct(cls, abilities)


def _unmet_requirements(reqs: dict[Ability, int], abilities: dict[str, int]) -> str | None:
    """Why a race or class is struck, in the player's own figures:
    "Needs CON 9 (you have 6)"; None when every requirement is met."""
    unmet = [f"{ab.value} {need} (you have {abilities.get(ab.value, 0)})"
             for ab, need in reqs.items() if abilities.get(ab.value, 0) < need]
    return "Needs " + ", ".join(unmet) if unmet else None


def _post_racial_abilities(draft: dict[str, Any], data) -> dict[str, int]:
    """Rolled base plus racial modifiers (Advanced only, once a race is chosen).

    In Basic / race-as-class mode, or before a race is picked, this is the
    rolled base unchanged. When the human_racial_abilities rule is on, the
    race's optional modifiers (Human +1 CHA / +1 CON) are folded in too.
    Modifiers are clamped to [3, 18]. This is the input and baseline for the
    ability-adjustment step and the class requirement check.
    """
    base = draft["abilities"]
    rs = _ruleset_of(draft)
    if not _separate_race(draft) or "race_id" not in draft:
        return dict(base)
    return apply_racial_modifiers(
        base, data.races[draft["race_id"]],
        include_optional=rs.human_racial_abilities,
    )


def _creation_abilities(draft: dict[str, Any], data) -> dict[str, int]:
    """Post-racial scores with the player's ability adjustments applied — the
    creation-final scores stored on the character. Used by HP, finalize, review."""
    return apply_ability_adjustments(
        _post_racial_abilities(draft, data),
        draft.get("ability_adjustments", {}),
    )


@router.get("/{draft_id}/race", response_class=HTMLResponse)
async def get_race(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    blocked = _strict_back_gate(request, draft, "race", draft_id)
    if blocked:
        return blocked
    redirect = _gate(request, draft, "race", draft_id)
    if redirect:
        return redirect
    data = game_data(request, draft)
    abilities = draft["abilities"]
    ruleset = _ruleset_of(draft)
    in_play = {cid for cid, cls in data.classes.items() if content_available(cls, ruleset)}
    races = []
    for race in sorted(data.races.values(), key=lambda r: r.name):
        if not race_available(race, ruleset):
            continue
        effective = apply_racial_modifiers(abilities, race)
        ability_changes = [
            {
                "name": ab.value,
                "rolled": abilities[ab.value],
                "delta": delta,
                "effective": effective[ab.value],
            }
            for ab, delta in race.ability_modifiers.items()
        ]
        meets = _meets_ability_requirements(race.ability_requirements, abilities)
        races.append({
            "id": race.id,
            "name": race.name,
            "infravision": race.infravision,
            "base_movement": race.base_movement,
            "requirements": {ab.value: v for ab, v in race.ability_requirements.items()},
            "languages": race.languages,
            "ability_changes": ability_changes,
            "meets_requirements": meets,
            "selected": draft.get("race_id") == race.id,
            "entry": race_entry(race, in_play),
            "select_reason": None if meets else _unmet_requirements(
                race.ability_requirements, abilities),
        })
    ctx = _base_context(request, draft_id, draft, "race")
    ctx["races"] = races
    ctx["ability_summary"] = _ability_summary(abilities)
    return page(request, "wizard", ctx)


@router.post("/{draft_id}/race")
async def post_race(request: Request, draft_id: str, race_id: str = Form(...)):
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    blocked = _strict_back_gate(request, draft, "race", draft_id)
    if blocked:
        return blocked
    if not _separate_race(draft):
        # No method yet, or a demihuman class (the race comes from the class).
        return _next_step_redirect(draft_id, draft, data)
    if race_id not in data.races:
        raise HTTPException(400, f"Unknown {data.game.terms.race.lower()} '{race_id}'")
    race = data.races[race_id]
    if draft.get("campaign_id") and not race_available(race, _ruleset_of(draft)):
        raise HTTPException(
            403, f"This {data.game.terms.race.lower()} is disabled by the campaign's GM.")
    if not _meets_ability_requirements(race.ability_requirements, draft["abilities"]):
        raise HTTPException(400, f"Abilities do not meet {race.name} requirements")
    if draft.get("race_id") != race_id:
        # Race changed — class allowance, level caps, and any picked
        # multi-class combos may no longer apply.  Clear everything downstream,
        # and the kit, which was substituted for the old race.
        _clear_after_race(draft)
        _clear_kit(draft)
    draft["race_id"] = race_id
    _unequip_barred(draft, data)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/class")



@router.get("/{draft_id}/class", response_class=HTMLResponse)
async def get_class(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    blocked = _strict_back_gate(request, draft, "class", draft_id)
    if blocked:
        return blocked
    redirect = _gate(request, draft, "class", draft_id)
    if redirect:
        return redirect
    data = game_data(request, draft)
    abilities = _post_racial_abilities(draft, data)
    ruleset = _ruleset_of(draft)
    separate = _separate_race(draft)
    race_method = _race_method(draft)

    # In race-as-class mode the user has not picked a race yet, so race-based
    # filtering and level caps don't apply on the cards.
    if separate:
        race = data.races[draft["race_id"]]
        race_name = race.name
    else:
        race = None
        race_name = None

    classes = []
    for cls in sorted(data.classes.values(), key=lambda c: c.name):
        if not class_available(cls, ruleset, race_method):
            continue

        meets_abilities = _meets_ability_requirements(cls.ability_requirements, abilities)

        if separate:
            allowed_by_race = class_open_to_race(cls, race, ruleset, race_method,
                                                 data.default_race_id)
            level_cap = class_level_cap(race, cls.id, ruleset)
        else:
            allowed_by_race = True  # no race chosen yet
            level_cap = None         # race caps don't bind a race-as-class entry

        if not allowed_by_race:
            reason = f"Not available to {race_name}"
        elif not meets_abilities:
            reason = _unmet_requirements(cls.ability_requirements, abilities)
        else:
            reason = None
        # The prime-requisite XP adjustment these scores give (PB p21), and the
        # best the Adjustments step (next) could make of it (PB p18).
        # Plus any flat XP bonus the race and class grant (a Dolmenwood human's
        # Spirited, +10%, DPB p45), as the finished sheet counts it.
        # The chosen class, once adjusted, shows its adjusted scores and no
        # "by adjusting" (a class change clears the adjustments, so every other
        # row still starts from the unadjusted scores).
        adjusted = cls.id in _class_ids(draft) and bool(draft.get("ability_adjustments"))
        scores = _creation_abilities(draft, data) if adjusted else abilities
        extra = _flat_xp_bonus(draft, data, cls, scores) if separate else 0
        xp_pct = prime_req_bonus_pct(cls, scores) + extra
        xp_best_pct = (xp_pct if adjusted
                       else best_prime_req_bonus_pct(cls, abilities, data.game.adjustment) + extra)
        classes.append({
            "id": cls.id,
            "name": cls.name,
            "hit_die": cls.rolled_hit_die(ruleset),
            "prime_requisites": [a.value for a in cls.prime_requisites],
            "prime_scores": [{"ability": a.value, "score": scores[a.value]}
                             for a in cls.prime_requisites],
            "xp_pct": xp_pct,
            "xp_best_pct": xp_best_pct if xp_best_pct != xp_pct else None,
            "level_cap": level_cap,
            "race_locked": cls.race_locked,
            "allowed_by_race": allowed_by_race,
            "meets_abilities": meets_abilities,
            "available": allowed_by_race and meets_abilities,
            "selected": cls.id in _class_ids(draft),
            "entry": class_entry(cls, ruleset, data.game.terms),
            "select_reason": reason,
        })

    # Free-form multi-classing: when the rule is on (split mode only) the user
    # may pick up to MAX_CLASSES classes, each subject to the same ability /
    # race gating as a single pick.
    multiclass_enabled = ruleset.multiclassing and separate and not draft.get("retainer")

    ctx = _base_context(request, draft_id, draft, "class")
    ctx["classes"] = classes
    ctx["multiclass_enabled"] = multiclass_enabled
    ctx["max_classes"] = MAX_CLASSES
    ctx["selected_count"] = len(_class_ids(draft))
    ctx["race_name"] = race_name
    ctx["race_as_class_mode"] = not separate
    ctx["ability_summary"] = _ability_summary(abilities)
    return page(request, "wizard", ctx)


def _set_spellcasting_flag(draft: dict[str, Any], data) -> None:
    """Cache whether any picked class casts at L1 so the draft-only step
    helpers (_wizard_steps / _next_incomplete_step) can gate the spells step."""
    draft["spellcasting"] = any(
        _casts_at_level_1(data.classes[cid]) for cid in _class_ids(draft)
    )


@router.post("/{draft_id}/class")
async def post_class(request: Request, draft_id: str):
    """Accept one class, or — with the Multiclassing rule on — up to
    ``MAX_CLASSES`` classes (free-form).  The class id(s) arrive as one or more
    ``class_id`` form fields; a single field may also be comma-joined
    (``"fighter,magic_user"``) for convenience.  Each picked class must meet its
    own ability requirements and the race's class allowance."""
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    blocked = _strict_back_gate(request, draft, "class", draft_id)
    if blocked:
        return blocked
    if _race_method(draft) is None:
        return _redirect(f"/wizard/{draft_id}/method")
    ruleset = _ruleset_of(draft)
    separate = _separate_race(draft)

    form = await request.form()
    ids: list[str] = []
    for raw in form.getlist("class_id"):
        ids.extend(x.strip() for x in str(raw).split(",") if x.strip())
    ids = list(dict.fromkeys(ids))  # dedupe, preserve order

    if not ids:
        raise HTTPException(400, "No class selected")
    for cid in ids:
        if cid not in data.classes:
            raise HTTPException(400, f"Unknown class '{cid}'")
        if draft.get("campaign_id") and not class_available(data.classes[cid], ruleset, _race_method(draft)):
            raise HTTPException(403, "This class is disabled by the campaign's GM.")

    is_multi = len(ids) > 1
    if is_multi and draft.get("retainer"):
        raise HTTPException(400, "A retainer has a single class.")
    if is_multi:
        if not ruleset.multiclassing:
            raise HTTPException(400, "Multi-class picks require the Multiclassing rule.")
        if not separate:
            # Race-as-class + multi-class isn't modelled; reject defensively.
            raise HTTPException(
                400, f"Multi-class with {data.game.terms.race}-as-Class is not supported in this build.",
            )
        if len(ids) > MAX_CLASSES:
            raise HTTPException(400, f"A character may have at most {MAX_CLASSES} classes.")

    # Per-class gating (ability requirements + race allowance / race-as-class).
    effective = _post_racial_abilities(draft, data)
    for cid in ids:
        cls = data.classes[cid]
        if not _meets_ability_requirements(cls.ability_requirements, effective):
            raise HTTPException(400, f"Abilities do not meet {cls.name} requirements")

        if separate:
            if cls.race_locked:
                race_class = data.game.terms.race_class.lower()
                raise HTTPException(
                    400, f"{cls.name} is a {race_class}: choose {race_class} in the method step to play one.")
            race = data.races[draft["race_id"]]
            if not class_open_to_race(cls, race, ruleset, _race_method(draft), data.default_race_id):
                raise HTTPException(400, f"{race.name} cannot be a {cls.name}")

    # Reject alignment-incompatible multi-class combos up front so the player
    # never reaches an unsatisfiable Identity page. (Single-class is never empty.)
    if not _allowed_alignments([data.classes[c] for c in ids]):
        raise HTTPException(
            400, "These classes have incompatible alignment requirements."
        )

    # Race-as-class (single only): derive the race from the picked class.
    if not separate:
        cls = data.classes[ids[0]]
        derived_race_id = race_for_class(cls, data.default_race_id)
        if derived_race_id not in data.races:
            raise HTTPException(500, f"Race '{derived_race_id}' missing from data/{data.game.id}/races/.")
        if draft.get("race_id") != derived_race_id:
            for k in ("age", "age_race", "lifespan", "lifespan_race"):
                draft.pop(k, None)
        draft["race_id"] = derived_race_id

    # Clear downstream choices if the class set changed.
    if _class_ids(draft) != ids:
        _clear_after_class(draft)
    if is_multi:
        draft.pop("class_id", None)
        draft["class_ids"] = ids
    else:
        draft.pop("class_ids", None)
        draft["class_id"] = ids[0]
    _set_spellcasting_flag(draft, data)
    groups = _active_choice_groups(draft, data)
    draft["_has_feature_choices"] = bool(groups)
    draft["_feature_choice_group_ids"] = [g.id for g in groups]
    # Only roll-dice groups block rolls_ready; pick-only groups are validated client-side.
    draft["_roll_group_ids"] = [g.id for g in groups if g.roll_dice]
    _unequip_barred(draft, data)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _next_step_redirect(draft_id, draft, data)


def _adjust_context(draft: dict[str, Any], data) -> dict:
    """Per-ability rows for the adjust step: post-racial score, raisable /
    lowerable marks, legal raise/lower options (lowers stop at the floor), and
    any previously stored allocation."""
    from aose.engine.ability_mods import ability_floor, adjustable_abilities

    classes = [data.classes[cid] for cid in _class_ids(draft) if cid in data.classes]
    post_racial = _post_racial_abilities(draft, data)
    rules = data.game.adjustment
    adj = adjustable_abilities(classes, rules)
    stored = draft.get("ability_adjustments", {})
    rows = []
    for ab in ABILITY_ORDER:
        name = ab.value
        delta = stored.get(name, 0)
        score = post_racial[name]
        raisable = name in adj["raisable"]
        lowerable = name in adj["lowerable"]
        floor = ability_floor(name, classes, rules.floor) if lowerable else None

        raise_options = []
        if raisable:
            raise_options = [
                {"amount": amt, "final": score + amt}
                for amt in range(0, rules.raise_cap - score + 1)
            ]
        lower_options = []
        if lowerable:
            lower_options = [
                {"amount": amt, "final": score - amt}
                for amt in range(0, score - floor + 1, 2)
            ]

        rows.append({
            "name": name,
            "score": score,
            "raisable": raisable,
            "lowerable": lowerable,
            "raise_val": delta if delta > 0 else 0,
            "lower_val": -delta if delta < 0 else 0,
            "raise_options": raise_options,
            "lower_options": lower_options,
        })
    return {
        "adjust_rows": rows,
        "raise_cap": rules.raise_cap,
        "lowerable": [a.value for a in rules.lowerable],
    }


@router.get("/{draft_id}/adjust", response_class=HTMLResponse)
async def get_adjust(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    blocked = _strict_back_gate(request, draft, "adjust", draft_id)
    if blocked:
        return blocked
    redirect = _gate(request, draft, "adjust", draft_id)
    if redirect:
        return redirect
    ctx = _base_context(request, draft_id, draft, "adjust")
    ctx.update(_adjust_context(draft, game_data(request, draft)))
    return page(request, "wizard", ctx)


@router.post("/{draft_id}/adjust")
async def post_adjust(request: Request, draft_id: str):
    from aose.engine.ability_mods import AdjustmentError, validate_ability_adjustments

    draft = _load(request, draft_id)
    data = game_data(request, draft)
    blocked = _strict_back_gate(request, draft, "adjust", draft_id)
    if blocked:
        return blocked
    classes = [data.classes[cid] for cid in _class_ids(draft) if cid in data.classes]
    post_racial = _post_racial_abilities(draft, data)

    form = await request.form()
    adjustments: dict[str, int] = {}
    for ab in ABILITY_ORDER:
        name = ab.value
        try:
            up = int(form.get(f"raise_{name}", 0) or 0)
            down = int(form.get(f"lower_{name}", 0) or 0)
        except ValueError:
            raise HTTPException(400, f"Invalid number for {name}")
        if up < 0 or down < 0:
            raise HTTPException(400, "Adjustment amounts must be non-negative.")
        delta = up - down
        if delta:
            adjustments[name] = delta

    try:
        validate_ability_adjustments(post_racial, classes, adjustments,
                                     data.game.adjustment)
    except AdjustmentError as e:
        raise HTTPException(400, str(e))

    draft["ability_adjustments"] = adjustments
    draft.pop("languages", None)  # final INT may have changed
    save_draft(draft_id, draft, _drafts_dir(request))
    return _next_step_redirect(draft_id, draft, data)


# ── Secondary skill helpers (reused by identity routes) ────────────────────

def _skill_table(draft: dict[str, Any], data):
    """The table the draft's secondary skill comes from: its kindred's
    background table, else the pack's Secondary Skills table while that rule
    is on, else None. A kindred-class draft's ``race_id`` is its class's kindred."""
    from aose.engine.secondary_skills import table_for
    return table_for(data.races.get(draft.get("race_id") or ""), data, _ruleset_of(draft))


def _skill_owner(draft: dict[str, Any], data) -> str:
    """Who owns the draft's skill table, stored beside the skill as
    ``skill_table`` (as ``age_race`` is beside the age): the race id for a
    kindred's background table, ``""`` for the pack's table."""
    race = data.races.get(draft.get("race_id") or "")
    return race.id if race is not None and race.backgrounds is not None else ""


def _available_skills(draft: dict[str, Any], data) -> list[str]:
    from aose.engine.secondary_skills import selectable_names
    table = _skill_table(draft, data)
    return selectable_names(table.entries) if table is not None else []


def _drop_stale_skill(draft: dict[str, Any], data) -> bool:
    """Drop a skill (and its rolls and hand pick) that came from another
    table than the draft's: a background rolled or chosen for another kindred
    (or kindred-class). The stored ``skill_table`` owner decides, so a name
    on both tables still goes; a draft without one falls back to the names.
    True if anything went."""
    table = _skill_table(draft, data)
    if table is None:
        return False
    names = {e.name for e in table.entries}
    owner = draft.get("skill_table")
    changed = False
    held = "secondary_skill" in draft or bool(draft.get("skill_rolls"))
    if held and (owner is not None and owner != _skill_owner(draft, data)
                 or any(n not in names for n in draft.get("secondary_skill") or [])
                 or any(r.get("name") not in names for r in draft.get("skill_rolls") or [])):
        for k in ("secondary_skill", "skill_rolls", "skill_table"):
            draft.pop(k, None)
        changed = True
    picks = draft.get("picks", {}).get("identity", {})
    if picks.get("secondary_skill") and picks["secondary_skill"] not in names:
        picks.pop("secondary_skill")
        changed = True
    return changed


def _roll_skill_step(data, draft: dict[str, Any]) -> None:
    """One press of the secondary-skill roll: append it to
    ``draft["skill_rolls"]`` and set ``secondary_skill`` once the presses
    settle (a "roll for two skills" asks for two more rolls, re-rolling a
    repeat or a further roll-twice). A kindred's background rolls its own die."""
    from aose.engine.secondary_skills import SecondarySkillError, resolved, roll_step
    table = _skill_table(draft, data)
    if table is None:
        raise HTTPException(400, "This character has no secondary skill to roll.")
    if not table.entries:
        raise HTTPException(500, "No secondary skills configured.")
    history = draft.setdefault("skill_rolls", [])
    draft["skill_table"] = _skill_owner(draft, data)
    try:
        with labelled(table.label):
            history.append(roll_step(table.entries, history))
    except SecondarySkillError as e:
        raise HTTPException(400, str(e))
    names = resolved(history)
    if names is not None:
        draft["secondary_skill"] = names


# ── Starting age (Identity step; PB p30 Age and Lifespan) ─────────────────

def _age_table(draft: dict[str, Any], data):
    """The race's Age and Lifespan row when the rule is on and the race is
    listed, else None (the player types an age, or leaves it blank)."""
    from aose.engine.age import age_table
    if not draft.get("race_id") or draft["race_id"] not in data.races:
        return None
    return age_table(data.races[draft["race_id"]], _ruleset_of(draft))


def _age_rolls(draft: dict[str, Any], data) -> bool:
    """Whether this draft's starting age must be rolled: the rule is on and
    the draft's race has an Age and Lifespan row in its game's data."""
    race = data.races.get(draft.get("race_id"))
    return bool(_ruleset_of(draft).age_lifespan and race is not None
                and race.age_lifespan is not None)


def _parse_age(raw) -> int | None:
    """A typed age: blank is None; otherwise a whole number 1–9999."""
    text = str(raw if raw is not None else "").strip()
    if not text:
        return None
    try:
        value = int(text)
    except ValueError:
        raise HTTPException(400, "Age must be a whole number of years.")
    if not 1 <= value <= 9999:
        raise HTTPException(400, "Age must be between 1 and 9999.")
    return value


def _age_context(request: Request, draft: dict[str, Any]) -> dict:
    table = _age_table(draft, game_data(request, draft))
    strict = _draft_strict(request, draft)
    rolled = table is not None and draft.get("age_race") == draft.get("race_id") and "age" in draft
    immortal = table is not None and table.lifespan is None
    return {
        "age": draft.get("age"),
        # an immortal kindred (DW elf) rolls its age and has no lifespan
        "immortal": immortal,
        "age_roll": None if table is None else {
            "formula": str(table.starting),
            "rolled": rolled,
            "locked": rolled and strict,
            "strict": strict,
            # the player's own roll, a separate button; under Strict Mode it
            # is the referee's secret, rolled at finalize, and not offered here
            "lifespan_formula": None if strict or immortal else str(table.lifespan),
            "lifespan": None if strict else _draft_lifespan(draft),
        },
    }


def _draft_lifespan(draft: dict[str, Any]) -> int | None:
    """The lifespan the player rolled for the draft's current race, if any."""
    if draft.get("lifespan_race") != draft.get("race_id"):
        return None
    return draft.get("lifespan")


def _keep_identity_fields(draft: dict[str, Any], form, data) -> None:
    """A roll button submits the whole Identity form: keep what was typed."""
    name = (form.get("name") or "").strip()
    if name:
        draft["name"] = name
    alignment = form.get("alignment")
    allowed = {o["id"] for o in _identity_alignment_options(draft, data)}
    if alignment in allowed:
        draft["alignment"] = alignment
    chosen_languages = list(dict.fromkeys(form.getlist("language")))
    if chosen_languages:
        draft["languages"] = chosen_languages


# ── Identity & Background (name + alignment + optional skill, after class setup)

def _identity_alignment_options(draft: dict[str, Any], data) -> list[dict]:
    """Alignment radio options filtered to the legal set for the picked class(es)."""
    classes = [data.classes[cid] for cid in _class_ids(draft) if cid in data.classes]
    allowed = _allowed_alignments(classes)
    cult = data.cults.get(draft.get("cult") or "")
    if cult is not None and _draft_cult({**draft, "alignment": None}, data) is cult:
        allowed &= set(cult.alignments)          # a worshipper's alignment (CC4/CC6/DG)
    return [
        {"id": a, "label": ALIGNMENT_LABELS[a]}
        for a in ("law", "neutral", "chaos")
        if a in allowed
    ]


def _draft_spec_for_languages(draft: dict[str, Any], data):
    """A throwaway CharacterSpec for granted_languages lookup (race + classes).
    Returns None if the draft has no race/class chosen yet."""
    from aose.models import CharacterSpec, ClassEntry

    race_id = draft.get("race_id")
    class_ids = draft.get("class_ids") or ([draft["class_id"]] if draft.get("class_id") else [])
    if not race_id or not class_ids:
        return None
    abil = _creation_abilities(draft, data)
    return CharacterSpec(
        name=draft.get("name") or "draft",
        abilities=abil,
        race_id=race_id,
        alignment=draft.get("alignment") or "neutral",
        classes=[ClassEntry(class_id=c, level=1, hp_rolls=[1]) for c in class_ids],
        race_method=_race_method(draft),
    )


def _languages_context(draft: dict[str, Any], data) -> dict:
    """Languages section state for the Identity page."""
    from aose.engine.languages import (
        additional_language_count,
        alignment_language,
        available_additional,
        broken_speech,
        display_name,
        granted_languages,
        native_languages,
        tongue_alignment,
    )

    race = data.races[draft["race_id"]]
    final_int = _creation_abilities(draft, data)["INT"]
    native = native_languages(race)

    already = set(native)
    align_tongue = None
    alignment = tongue_alignment(draft.get("alignment"), _ruleset_of(draft))
    if alignment in data.languages.alignment:
        align_tongue = alignment_language(alignment, data.languages)
        already.add(align_tongue)

    # Granted (class/race feature) tongues are known, never learnable.
    spec_like = _draft_spec_for_languages(draft, data)
    granted = granted_languages(spec_like, data) if spec_like else []
    already.update(granted)

    chosen = draft.get("languages", [])
    options = [
        {"id": lang_id, "name": display_name(lang_id, data.languages)}
        for lang_id in available_additional(data.languages, already,
                                            barred=race.barred_languages)
    ]
    return {
        "native_languages": [display_name(n, data.languages) for n in native],
        "alignment_language": align_tongue,
        "granted_languages": [display_name(g, data.languages) for g in granted],
        "language_slots": additional_language_count(final_int),
        "language_options": options,
        "chosen_languages": chosen,
        "broken_speech": broken_speech(final_int, data.game),
    }


@router.get("/{draft_id}/identity", response_class=HTMLResponse)
async def get_identity(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    redirect = _gate(request, draft, "identity", draft_id)
    if redirect:
        return redirect
    data = game_data(request, draft)
    rs = _ruleset_of(draft)
    ctx = _base_context(request, draft_id, draft, "identity")
    ctx["alignments"] = _identity_alignment_options(draft, data)
    cult = _draft_cult({**draft, "alignment": None}, data)
    ctx["faith_note"] = (f"{cult.name}, {cult.epithet}, admits "
                         f"{alignments_label(cult.alignments)} worshippers."
                         if cult else None)
    table = _skill_table(draft, data)
    if _drop_stale_skill(draft, data):
        save_draft(draft_id, draft, _drafts_dir(request))
    ctx["show_skill"] = table is not None
    if table is not None:
        skills = _available_skills(draft, data)
        ctx["skill_label"] = table.label
        ctx["skill_die"] = table.die
        ctx["skill_optional"] = table.optional
        if not skills:
            raise HTTPException(
                500,
                f"Secondary Skills rule is active but data/{data.game.id}/secondary_skills.yaml is empty.",
            )
        ctx["skills"] = skills
        ctx["skill_locked"] = _draft_strict(request, draft)
        ctx["skill_rolled"] = "secondary_skill" in draft
        ctx["current_skills"] = draft.get("secondary_skill") or []
        ctx["skill_rolls"] = draft.get("skill_rolls") or []
        ctx["skill_rolling"] = bool(ctx["skill_rolls"]) and "secondary_skill" not in draft
        current = ctx["current_skills"]
        ctx["skill_choice"] = draft.get("picks", {}).get("identity", {}).get(
            "secondary_skill",
            current[0] if len(current) == 1 and current[0] in skills else "")
    ctx.update(_languages_context(draft, data))
    ctx.update(_age_context(request, draft))
    ctx.update(draft_portrait_context(data, draft["race_id"], _draft_portrait(draft)))
    return page(request, "wizard", ctx)


@router.post("/{draft_id}/identity/age-roll")
async def post_identity_age_roll(request: Request, draft_id: str):
    """Roll the starting age (Age and Lifespan rule). Strict Mode allows one
    roll; otherwise each press re-rolls. The lifespan is its own roll."""
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    table = _age_table(draft, data)
    if table is None:
        raise HTTPException(400, "This character's age is chosen, not rolled.")
    if (_draft_strict(request, draft) and "age" in draft
            and draft.get("age_race") == draft.get("race_id")):
        raise HTTPException(400, "Starting age is locked in Strict Mode.")
    _keep_identity_fields(draft, await request.form(), data)
    from aose.engine.age import roll_starting_age
    with labelled("Starting age"):
        draft["age"] = roll_starting_age(table)
    draft["age_race"] = draft["race_id"]
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/identity")


@router.post("/{draft_id}/identity/lifespan-roll")
async def post_identity_lifespan_roll(request: Request, draft_id: str):
    """Roll the lifespan in the open (Age and Lifespan rule); each press
    re-rolls. Not under Strict Mode: there it is the referee's secret, rolled
    at finalize and never into the draft (the whole draft reaches the browser)."""
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    table = _age_table(draft, data)
    if table is None:
        raise HTTPException(400, "This character has no lifespan to roll.")
    if table.lifespan is None:
        raise HTTPException(400, "An immortal kindred has no lifespan.")
    if _draft_strict(request, draft):
        raise HTTPException(400, "Lifespan is rolled in secret in Strict Mode.")
    form = await request.form()
    _keep_identity_fields(draft, form, data)
    if draft.get("age_race") == draft.get("race_id") and "age" in draft:
        typed = _parse_age(form.get("age"))
        if typed is not None:
            draft["age"] = typed           # keep a typed-over age too
    from aose.engine.age import roll_lifespan
    with labelled("Lifespan"):
        draft["lifespan"] = roll_lifespan(table, secret=False)
    draft["lifespan_race"] = draft["race_id"]
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/identity")


@router.post("/{draft_id}/identity/skill-roll")
async def post_identity_skill_roll(request: Request, draft_id: str):
    """Roll the secondary skill. First roll allowed in every mode;
    Strict Mode refuses a re-roll once the skill is set (mirrors HP/gold)."""
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    _drop_stale_skill(draft, data)
    if "secondary_skill" in draft and _draft_strict(request, draft):
        table = _skill_table(draft, data)
        raise HTTPException(400, f"{table.label if table else 'Secondary skill'} is locked in Strict Mode.")
    form = await request.form()
    _keep_identity_fields(draft, form, data)
    if _age_table(draft, data) is None and "age" in form:
        draft["age"] = _parse_age(form.get("age"))
        if draft["age"] is None:
            draft.pop("age")

    if "secondary_skill" in draft:            # a re-roll starts over
        draft.pop("secondary_skill")
        draft.pop("skill_rolls", None)
    _roll_skill_step(data, draft)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/identity")


@router.post("/{draft_id}/identity")
async def post_identity(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    rs = _ruleset_of(draft)
    form = await request.form()

    name = (form.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Name required")

    alignment = form.get("alignment")
    allowed = {o["id"] for o in _identity_alignment_options(draft, data)}
    if alignment not in allowed:
        raise HTTPException(400, "Invalid alignment for the chosen class(es).")

    table = _skill_table(draft, data)
    if table is not None:
        _drop_stale_skill(draft, data)
        if "secondary_skill" not in draft and not table.optional:
            raise HTTPException(400, f"Roll your {table.label.lower()} first.")
        submitted = form.get("secondary_skill")
        # a kindred background (DPB p19) may be chosen until one is rolled
        choosable = (not _draft_strict(request, draft)
                     or (table.optional and "secondary_skill" not in draft))
        if submitted and choosable:
            if submitted not in _available_skills(draft, data):
                raise HTTPException(400, f"Unknown skill: {submitted!r}")
            draft["secondary_skill"] = [submitted]  # manual collapses to one
            draft["skill_table"] = _skill_owner(draft, data)
            draft.pop("skill_rolls", None)

    age_table = _age_table(draft, data)
    if age_table is not None:
        if "age" not in draft or draft.get("age_race") != draft["race_id"]:
            raise HTTPException(400, "Roll your starting age first.")
        if (not _draft_strict(request, draft) and age_table.lifespan is not None
                and _draft_lifespan(draft) is None):
            raise HTTPException(400, "Roll your lifespan first.")
        if not _draft_strict(request, draft):
            typed = _parse_age(form.get("age"))
            if typed is not None:
                draft["age"] = typed       # a typed age overrides the roll
    else:
        typed = _parse_age(form.get("age"))
        for k in ("age_race", "lifespan", "lifespan_race"):
            draft.pop(k, None)
        if typed is None:
            draft.pop("age", None)
        else:
            draft["age"] = typed

    from aose.engine.languages import LanguageError, tongue_alignment, validate_languages

    chosen_languages = list(dict.fromkeys(form.getlist("language")))
    race = data.races[draft["race_id"]]
    final_int = _creation_abilities(draft, data)["INT"]
    try:
        validate_languages(
            chosen_languages, race, tongue_alignment(alignment, _ruleset_of(draft)),
            final_int, data.languages,
        )
    except LanguageError as e:
        raise HTTPException(400, str(e))

    if "portrait" in form:
        _set_draft_portrait(draft, data, form.get("portrait"))

    draft["name"] = name
    draft["alignment"] = alignment
    draft["languages"] = chosen_languages
    _drop_picks(draft, "identity")
    save_draft(draft_id, draft, _drafts_dir(request))
    return _next_step_redirect(draft_id, draft, data)


# ── Feature choices (CC3 pick/roll groups) ─────────────────────────────────

def _active_choice_groups(draft: dict[str, Any], data) -> list:
    """The FeatureChoice groups that apply: each class's groups, plus the race's
    groups in separate-race-class mode. Groups gated by ``requires_rule`` are
    excluded when that rule is off. In race-as-class mode the race groups
    don't apply — the class carries them."""
    rs = _ruleset_of(draft)
    groups = []
    for cid in _class_ids(draft):
        cls = data.classes.get(cid)
        if cls is not None:
            groups.extend(cls.feature_choices)
    if _separate_race(draft):
        race = data.races.get(draft.get("race_id"))
        if race is not None:
            groups.extend(race.feature_choices)
    # A group with no picks at Level 1 (DW p64: the fighter's talents start at
    # Level 2) isn't chosen at creation, so it can't hold the step open.
    from aose.engine.feature_choices import effective_pick
    groups = [g for g in groups
              if (not g.requires_rule or getattr(rs, g.requires_rule, False))
              and effective_pick(g, 1) > 0]
    return groups


def _draft_choice_owners(draft: dict[str, Any], data) -> list:
    """The draft's classes, plus its kindred in separate-race-class mode: the
    owners whose groups share a choice table (:func:`taken_options`)."""
    owners = [cls for cid in _class_ids(draft) if (cls := data.classes.get(cid)) is not None]
    race = data.races.get(draft.get("race_id")) if _separate_race(draft) else None
    return owners + ([race] if race is not None else [])


def _feature_choices_context(draft: dict[str, Any], data, *, strict: bool = False) -> dict:
    """Render rows for the Features section. Rolling is an explicit player
    action (see post_feature_choice_roll); nothing is auto-rolled here."""
    from aose.engine.feature_choices import effective_pick
    from aose.models import Weapon as _W
    from aose.engine.proficiency import base_weapon_id as _bwid, allowed_weapon_ids as _awi
    groups = _active_choice_groups(draft, data)
    rs = _ruleset_of(draft)
    chosen_map = dict(draft.get("feature_choices", {}))

    # Weapon options for param inputs on Weapon specialist.
    allowed = _awi(_draft_weapon_classes(draft, data), data, rs, bar=_draft_bar(draft, data))
    feature_weapon_options = sorted(
        (
            {"id": i.id, "name": i.type_name or i.name}
            for i in data.items.values()
            if isinstance(i, _W) and _bwid(i) == i.id
            and allowed.allows(i) and rule_allows(i, rs)
        ),
        key=lambda w: w["name"],
    )

    rows = []
    for g in groups:
        chosen = set(chosen_map.get(g.id, []))
        pick = effective_pick(g, 1)  # creation is always level 1
        rows.append({
            "id": g.id, "name": g.name, "text": g.text, "pick": pick,
            "cosmetic": g.cosmetic, "roll_dice": g.roll_dice,
            "rolled": g.id in chosen_map,
            "options": [
                {"id": o.id, "name": o.name, "text": o.text,
                 "selected": o.id in chosen,
                 "param": (o.param.model_dump() if o.param else None)}
                for o in g.options
                if not (o.excluded_when_rule and getattr(rs, o.excluded_when_rule, False))
            ],
        })
    return {
        "feature_groups": rows,
        "feature_choices_locked": strict,
        "has_feature_choices": bool(groups),
        # Pick-only groups (no roll table, e.g. Combat Talents) are a deliberate
        # selection, not a roll — Strict Mode never locks them.
        "has_pick_groups": any(not g.roll_dice for g in groups),
        "feature_weapon_options": feature_weapon_options,
    }


# ── Weapon proficiencies (optional, gated by ruleset.weapon_proficiency) ──

def _proficiency_context(draft: dict[str, Any], data) -> dict:
    """Slots, weapon options (filtered to class allowances), and specialise
    flag for the proficiency step."""
    ids = _class_ids(draft)
    classes = [data.classes[cid] for cid in ids if cid in data.classes]
    pairs = [(c, 1) for c in classes]                 # creation = level 1
    required = total_proficiency_slots(pairs)
    allow_special = specialisation_allowed(classes, _ruleset_of(draft))
    allowed = allowed_weapon_ids(_draft_weapon_classes(draft, data), data, _ruleset_of(draft),
                                 bar=_draft_bar(draft, data))
    from aose.models import Weapon
    # Proficiency is per base weapon type; magic variants (Sword +1, …) share
    # their base weapon's proficiency, so only offer base weapons here.
    weapons = sorted(
        (i for i in data.items.values()
         if isinstance(i, Weapon) and base_weapon_id(i) == i.id),
        key=lambda w: w.name,
    )
    rs = _ruleset_of(draft)
    weapons = [w for w in weapons if allowed.allows(w) and rule_allows(w, rs)]
    earned = required
    # A partial catalog may offer fewer legal weapons than the class earns
    # slots. Spend what can be selected here; the sheet retains the remainder.
    required = min(earned, len(weapons) + (MAX_SPECIALISATIONS if allow_special and weapons else 0))
    label = " / ".join(c.name for c in classes) if classes else ""
    chosen = draft.get("proficiencies", {}) or {}
    chosen_weapons = set(chosen.get("weapons", []))
    chosen_special = set(chosen.get("specialisations", []))
    rows = [
        {
            "id": w.id,
            "name": w.type_name or w.name,
            "qualities": ", ".join(sorted(w.quality_ids)),
            "selected": w.id in chosen_weapons,
            "specialised": w.id in chosen_special,
        }
        for w in weapons
    ]
    return {
        "class_name": label,
        "required": required,
        "earned_proficiencies": earned,
        "reserved_proficiencies": earned - required,
        "weapons": rows,
        "allow_specialise": allow_special,
    }



def _apply_proficiencies(draft: dict[str, Any], form, data) -> None:
    weapons = list(dict.fromkeys(form.getlist("weapon")))
    specialisations = list(dict.fromkeys(form.getlist("specialise")))
    ids = _class_ids(draft)
    classes = [data.classes[cid] for cid in ids if cid in data.classes]
    required = _proficiency_context(draft, data)["required"]
    allowed = allowed_weapon_ids(_draft_weapon_classes(draft, data), data, _ruleset_of(draft),
                                 bar=_draft_bar(draft, data))
    allow_special = specialisation_allowed(classes, _ruleset_of(draft))
    from aose.models import Weapon
    rs = _ruleset_of(draft)
    bad = [w for w in weapons
           if not (isinstance(data.items.get(w), Weapon) and allowed.allows(data.items[w])
                   and rule_allows(data.items[w], rs))]
    if bad:
        raise HTTPException(400, f"Weapon(s) not allowed for this class: {bad}")
    if specialisations and not allow_special:
        raise HTTPException(400, "This character cannot specialise.")
    if len(specialisations) > MAX_SPECIALISATIONS:
        raise HTTPException(400, "A character may specialise in only one weapon.")
    if any(s not in weapons for s in specialisations):
        raise HTTPException(400, "Can only specialise a weapon you are proficient with.")
    spent = len(weapons) + len(specialisations)
    if spent != required:
        raise HTTPException(
            400,
            f"Must spend exactly {required} proficiency slot(s) at creation; "
            f"spent {spent} (each weapon = 1, each specialisation = +1).",
        )
    draft["proficiencies"] = {"weapons": weapons, "specialisations": specialisations}


@router.post("/{draft_id}/proficiencies")
async def post_proficiencies(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    form = await request.form()
    _apply_proficiencies(draft, form, data)
    _drop_picks(draft, "class_setup", lambda k: k in ("weapon", "specialise"))
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/class_setup")


def _apply_feature_overrides(draft: dict[str, Any], form, data, *, strict: bool = False) -> None:
    """Validate & merge submitted feature picks (non-strict manual override).
    Only groups present in the form are touched; others keep their rolled value."""
    from aose.engine.feature_choices import effective_pick
    groups = {g.id: g for g in _active_choice_groups(draft, data)}
    chosen_map = dict(draft.get("feature_choices", {}))
    params = dict(draft.get("choice_params", {}))
    specials = list(draft.get("weapon_specialisations", []))
    posted: dict[str, list[str]] = {}
    for gid, g in groups.items():
        field = form.getlist(f"choice_{gid}")
        if not field:
            continue
        # Strict Mode locks rolls: a roll-table group can't be hand-edited once
        # set. Pick-only groups (no roll table) stay editable in every mode.
        if strict and g.roll_dice:
            continue
        posted[gid] = list(dict.fromkeys(field))
    chosen_map.update(posted)
    owners = _draft_choice_owners(draft, data)
    for gid, picked in posted.items():
        g = groups[gid]
        # Not a pick another group made from the same shared table.
        others = {k: v for k, v in chosen_map.items() if k != gid}
        try:
            validate_choice(g, picked, pick=effective_pick(g, 1),
                            taken=taken_options(g, owners, others))
        except ChoiceError as e:
            raise HTTPException(400, str(e))
        for opt in g.options:
            if opt.id not in picked or opt.param is None:
                continue
            raw = (form.get(f"param_{opt.id}") or "").strip()
            if not raw:
                raise HTTPException(400, f"{opt.name}: choose {opt.param.label}.")
            if opt.param.kind == "weapon":
                if raw not in specials:
                    specials.append(raw)
            else:
                params[opt.id] = raw
    draft["feature_choices"] = chosen_map
    draft["choice_params"] = params
    draft["weapon_specialisations"] = specials


@router.post("/{draft_id}/feature-choices")
async def post_feature_choices(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    if _draft_strict(request, draft):
        raise HTTPException(400, "Feature choices are locked in Strict Mode.")
    form = await request.form()
    _apply_feature_overrides(draft, form, data, strict=False)
    _drop_picks(draft, "class_setup", lambda k: k.startswith(("choice_", "param_")))
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/class_setup")


@router.post("/{draft_id}/feature-choices/roll")
async def post_feature_choice_roll(request: Request, draft_id: str):
    """Roll a single feature-choice table. First roll allowed in every mode;
    Strict Mode refuses a re-roll once the group is set (mirrors HP/gold)."""
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    form = await request.form()
    group_id = form.get("group_id")
    groups = {g.id: g for g in _active_choice_groups(draft, data)}
    if group_id not in groups:
        raise HTTPException(400, f"Unknown feature group '{group_id}'")
    chosen = dict(draft.get("feature_choices", {}))
    if group_id in chosen and _draft_strict(request, draft):
        raise HTTPException(400, "Feature is already rolled and locked (Strict Mode).")
    # A re-roll replaces this group's picks; another group's from a shared
    # table stay off the table.
    others = {k: v for k, v in chosen.items() if k != group_id}
    taken = taken_options(groups[group_id], _draft_choice_owners(draft, data), others)
    try:
        with labelled(getattr(groups[group_id], "name", None) or "Feature"):
            chosen[group_id] = roll_choice(groups[group_id], taken=taken,
                                           pick=effective_pick(groups[group_id], 1))
    except ChoiceError as e:
        raise HTTPException(400, str(e))
    draft["feature_choices"] = chosen
    # The roll replaces any pending hand-pick for this group.
    option_ids = {f"param_{o.id}" for o in groups[group_id].options}
    _drop_picks(draft, "class_setup", lambda k: k == f"choice_{group_id}" or k in option_ids)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/class_setup")


def _multiclass_total_hp(rolls: list[int], con_mod: int) -> int:
    """Multi-class L1 HP: floor(avg of class rolls) + CON mod, min 1."""
    if not rolls:
        return 0
    return max(1, sum(rolls) // len(rolls) + con_mod)


def _hp_best_of(draft: dict[str, Any], data) -> tuple[int, str | None]:
    """``(sets, feature_name)``: how many level-1 HP sets the draft's race
    rolls, keeping the best (:func:`~aose.engine.features.hp_best_of`)."""
    ids = _class_ids(draft)
    race_id = draft.get("race_id")
    race_as_class = (not _separate_race(draft) and len(ids) == 1
                     and data.classes[ids[0]].race_locked == race_id)
    return hp_best_of(data.races.get(race_id), _ruleset_of(draft), _race_method(draft),
                      race_as_class=race_as_class)


def _hp_plan(draft: dict[str, Any], data) -> tuple[list[str], int, int]:
    """``(hit_dice, sets_needed, min_die)`` for the level-1 HP roll: one hit
    die per class in a set; a race feature such as Blessed may need more sets,
    keeping the best; "re-roll 1s & 2s" makes 3 the lowest die a set keeps."""
    ruleset = _ruleset_of(draft)
    hit_dice = [data.classes[cid].rolled_hit_die(ruleset) for cid in _class_ids(draft)]
    sets, _name = _hp_best_of(draft, data)
    return hit_dice, sets, (3 if ruleset.reroll_1s_2s_hp_l1 else 1)


def _hp_low_dice(hp_set: list[list[int]], hit_dice: list[str],
                 min_die: int) -> list[int]:
    """Indexes of the dice in a rolled set still showing a result the
    re-roll rule makes the player roll again (its current, last value)."""
    return [i for i, (history, hd) in enumerate(zip(hp_set, hit_dice))
            if history[-1] < hp_reroll_floor(hit_die_sides(hd), min_die)]


def _roll_hp_step(draft: dict[str, Any], data) -> None:
    """One press of the HP roll button. Re-rolls the latest set's 1s and 2s
    when the re-roll rule leaves any; otherwise rolls the next set (one die per
    class). Once every needed set is rolled and settled, keeps the set with the
    larger sum (ties keep the first) as ``hp_roll`` / ``hp_rolls``.

    ``draft["hp_sets"]`` holds each set as one result history per class die
    (the last value is the one that counts), so a re-rolled 1 or 2 stays on
    the page."""
    hit_dice, needed, min_die = _hp_plan(draft, data)
    sets: list = draft.setdefault("hp_sets", [])
    if sets and len(sets[-1]) == len(hit_dice) and _hp_low_dice(sets[-1], hit_dice, min_die):
        for i in _hp_low_dice(sets[-1], hit_dice, min_die):
            with labelled("Hit points (re-roll)"):
                sets[-1][i].append(roll_die(hit_die_sides(hit_dice[i])))
    elif len(sets) < needed:
        with labelled("Hit points"):
            sets.append([[roll_die(hit_die_sides(hd))] for hd in hit_dice])
    else:
        raise HTTPException(400, "Hit points are already rolled.")
    if len(sets) < needed or _hp_low_dice(sets[-1], hit_dice, min_die):
        return
    finals = [[h[-1] for h in st] for st in sets]
    kept = max(finals, key=sum)              # max keeps the first on a tie
    if len(hit_dice) == 1:
        draft["hp_roll"] = kept[0]
        draft.pop("hp_rolls", None)
    else:
        draft["hp_rolls"] = kept
        draft.pop("hp_roll", None)


def _hp_context(draft: dict[str, Any], data, *, strict: bool = False) -> dict:
    """Template context for the HP section. Totals stay None until every
    needed set is rolled (and, under the re-roll rule, free of 1s and 2s)."""
    ruleset = _ruleset_of(draft)
    con_mod = ability_modifier(_creation_abilities(draft, data)["CON"])
    ids = _class_ids(draft)
    classes = [data.classes[cid] for cid in ids]
    is_multi = len(ids) > 1
    hit_dice, needed, min_die = _hp_plan(draft, data)

    total = None
    if is_multi and draft.get("hp_rolls"):
        total = _multiclass_total_hp(draft["hp_rolls"], con_mod)
    elif not is_multi and "hp_roll" in draft:
        total = max(1, draft["hp_roll"] + con_mod)
    hp_done = total is not None

    raw_sets = draft.get("hp_sets") or []
    sums = [sum(h[-1] for h in st) for st in raw_sets]
    kept_idx = sums.index(max(sums)) if hp_done and sums else None
    hp_sets = []
    for i, st in enumerate(raw_sets):
        low = set(_hp_low_dice(st, hit_dice, min_die))
        hp_sets.append({
            "dice": [{
                "class_name": cls.name, "hit_die": cls.rolled_hit_die(ruleset),
                "rerolled": history[:-1], "value": history[-1], "low": j in low,
            } for j, (cls, history) in enumerate(zip(classes, st))],
            "total": sums[i],
            "kept": kept_idx == i and needed > 1,
        })

    action = None
    if not hp_done:
        if raw_sets and _hp_low_dice(raw_sets[-1], hit_dice, min_die):
            action = "Re-roll the 1s and 2s"
        elif not raw_sets:
            action = "Roll first set" if needed > 1 else "Roll HP"
        else:
            action = "Roll second set"
    return {
        "is_multi": is_multi,
        "hp_class_name": " / ".join(c.name for c in classes),
        "hit_die": hit_dice[0],
        "con_mod": con_mod,
        "hp_rolls_kept": (draft["hp_rolls"] if is_multi else [draft["hp_roll"]])
                         if hp_done else None,
        "hp_dice": [{"class_name": c.name, "hit_die": hd} for c, hd in zip(classes, hit_dice)],
        "total_hp": total,
        "reroll_rule": ruleset.reroll_1s_2s_hp_l1,
        "hp_best_of": _hp_best_of(draft, data)[1],
        "hp_done": hp_done,
        "hp_sets": hp_sets,
        "hp_action": action,
        "can_reroll_hp": not strict,
    }


@router.get("/{draft_id}/class_setup", response_class=HTMLResponse)
async def get_class_setup(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    redirect = _gate(request, draft, "class_setup", draft_id)
    if redirect:
        return redirect
    data = game_data(request, draft)
    ruleset = _ruleset_of(draft)
    ctx = _base_context(request, draft_id, draft, "class_setup")
    strict = _draft_strict(request, draft)
    ctx.update(_hp_context(draft, data, strict=strict))
    # Proficiency section (only when the rule is on).
    ctx["show_proficiencies"] = ruleset.weapon_proficiency
    if ruleset.weapon_proficiency:
        ctx.update(_proficiency_context(draft, data))
        ctx["proficiencies_done"] = "proficiencies" in draft
    else:
        ctx["proficiencies_done"] = True
    # Spell section (only when a picked class casts at L1).
    ctx["show_spells"] = bool(draft.get("spellcasting"))
    if draft.get("spellcasting"):
        ctx["caster_classes"] = _caster_entries(draft, data)
        ctx["spells_done"] = bool(draft.get("spells_done"))
    else:
        ctx["spells_done"] = True
    ctx.update(_faith_context(draft, data))
    # Feature choices (CC3 pick/roll groups).
    choice_ctx = _feature_choices_context(draft, data, strict=strict)
    ctx.update(choice_ctx)
    ctx["features_done"] = _feature_choices_complete(draft)
    # Pick-only groups (no roll_dice) are validated client-side; only groups
    # that require a server-side roll block rolls_ready.
    roll_group_ids = draft.get("_roll_group_ids", [])
    chosen = draft.get("feature_choices", {})
    ctx["rolls_ready"] = (
        ctx["hp_done"]
        and all(gid in chosen for gid in roll_group_ids)
    )
    ctx["ready"] = _class_setup_complete(draft)
    _overlay_class_setup_picks(ctx, draft, strict)
    return page(request, "wizard", ctx)


@router.post("/{draft_id}/hp/roll")
async def post_hp_roll(request: Request, draft_id: str):
    """Roll the next HP set, or re-roll the latest set's 1s and 2s (see
    :func:`_roll_hp_step`). Once HP is settled, a press starts over with a
    fresh first set — refused under Strict Mode."""
    draft = _load(request, draft_id)
    if _has_hp(draft):
        if _draft_strict(request, draft):
            raise HTTPException(400, "Hit points are already rolled and locked.")
        for k in ("hp_sets", "hp_roll", "hp_rolls"):
            draft.pop(k, None)
    _roll_hp_step(draft, game_data(request, draft))
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/class_setup")


@router.post("/{draft_id}/cult")
async def post_cult(request: Request, draft_id: str):
    """Choose (or, with a blank ``cult_id``, clear) the cult a clerical caster
    worships. An alignment the cult does not admit is cleared so Identity asks
    again."""
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    form = await request.form()
    cult_id = (form.get("cult_id") or "").strip()
    if not cult_id:
        draft.pop("cult", None)
    else:
        from aose.engine.cults import cult_eligible
        cult = data.cults.get(cult_id)
        classes = [data.classes[c] for c in _class_ids(draft) if c in data.classes]
        if cult is None or not cult_eligible(cult, classes, _ruleset_of(draft), data):
            raise HTTPException(400, "That cult cannot be chosen for this character.")
        draft["cult"] = cult_id
        if draft.get("alignment") not in (None, *cult.alignments):
            draft.pop("alignment", None)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/class_setup")


@router.post("/{draft_id}/hp")
async def post_hp(request: Request, draft_id: str):
    """Single 'Next' action for Class Setup. Sections declared via hidden
    ``section`` markers are validated and saved here; sections saved earlier
    via their own routes are left untouched. Advances only when every
    applicable section is complete."""
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    form = await request.form()
    sections = set(form.getlist("section"))
    if "proficiencies" in sections:
        _apply_proficiencies(draft, form, data)
    if "spells" in sections:
        _apply_spells(draft, form, data)
    if "features" in sections:
        # _apply_feature_overrides itself leaves rolled groups locked under
        # Strict Mode; pick-only groups (Combat Talents) remain editable.
        _apply_feature_overrides(draft, form, data, strict=_draft_strict(request, draft))
    _drop_picks(draft, "class_setup")
    save_draft(draft_id, draft, _drafts_dir(request))
    return _next_step_redirect(draft_id, draft, data)


# ── Pending picks: selections remembered as they are made ─────────────────
#
# The multi-section steps (Class Setup, Identity) save each selection as it is
# made, so a roll that refreshes the page — or leaving and coming back — keeps
# it. Class Setup picks can't be written to the canonical keys before they are
# complete (their presence marks a section done), so they wait in
# ``draft["picks"]["class_setup"]`` keyed like the form's fields and are laid
# over the page; Next validates and saves them properly, then drops them.
# Identity writes name/alignment/languages straight through (as the skill roll
# already did) and holds only the skill dropdown pending.

_PICK_LIST_FIELDS = ("weapon", "specialise")
_PICK_LIST_PREFIXES = ("spell_", "cantrip_", "choice_", "book_")


def _drop_picks(draft: dict[str, Any], step: str, matches=None) -> None:
    picks = draft.get("picks", {})
    held = picks.get(step)
    if held is None:
        return
    if matches is None:
        picks.pop(step)
    else:
        picks[step] = {k: v for k, v in held.items() if not matches(k)}
    if not picks:
        draft.pop("picks", None)


def _clean_class_setup_picks(raw: dict) -> dict:
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or len(key) > 120:
            continue
        if key in _PICK_LIST_FIELDS or key.startswith(_PICK_LIST_PREFIXES):
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise HTTPException(400, f"{key}: expected a list of ids.")
            out[key] = list(dict.fromkeys(value))[:200]
        elif key.startswith("param_"):
            if not isinstance(value, str):
                raise HTTPException(400, f"{key}: expected text.")
            out[key] = value.strip()[:200]
    return out


def _overlay_class_setup_picks(ctx: dict, draft: dict[str, Any], strict: bool) -> None:
    """Show pending picks over the saved state. A field the picks hold is
    authoritative (an empty list means "none picked"); ids no longer offered
    simply match nothing."""
    picks = draft.get("picks", {}).get("class_setup", {})
    if "weapon" in picks:
        for w in ctx.get("weapons", []):
            w["selected"] = w["id"] in picks["weapon"]
            w["specialised"] = w["id"] in picks.get("specialise", [])
    for c in ctx.get("caster_classes", []):
        if f"book_{c['class_id']}" in picks:
            for b in c.get("books", []):
                b["selected"] = str(b["index"]) in picks[f"book_{c['class_id']}"]
        for prefix, rows in (("spell_", "candidates"), ("cantrip_", "cantrip_candidates")):
            field = f"{prefix}{c['class_id']}"
            if field in picks:
                for s in c.get(rows, []):
                    s["selected"] = s["id"] in picks[field]
    params = draft.get("choice_params", {})
    for g in ctx.get("feature_groups", []):
        locked = strict and g["roll_dice"]
        field = f"choice_{g['id']}"
        if field in picks and not locked:
            for o in g["options"]:
                o["selected"] = o["id"] in picks[field]
        for o in g["options"]:
            if o["param"] is None:
                continue
            o["param_value"] = picks.get(f"param_{o['id']}", params.get(o["id"], ""))


@router.post("/{draft_id}/picks/{step}")
async def post_picks(request: Request, draft_id: str, step: str):
    """Remember a step's in-progress selections without advancing (JSON body,
    answers 204). Counts aren't enforced here — Next does that."""
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    try:
        raw = await request.json()
    except ValueError:
        raise HTTPException(400, "Expected a JSON body.")
    if not isinstance(raw, dict):
        raise HTTPException(400, "Expected a JSON object.")
    if step == "class_setup":
        draft.setdefault("picks", {})["class_setup"] = _clean_class_setup_picks(raw)
    elif step == "identity":
        if "name" in raw:
            name = str(raw["name"] or "").strip()[:200]
            if name:
                draft["name"] = name
            else:
                draft.pop("name", None)
        if "alignment" in raw:
            allowed = {o["id"] for o in _identity_alignment_options(draft, data)}
            if raw["alignment"] in allowed:
                draft["alignment"] = raw["alignment"]
        if isinstance(raw.get("language"), list):
            from aose.engine.languages import (
                LanguageError, tongue_alignment, validate_languages,
            )
            chosen = list(dict.fromkeys(str(x) for x in raw["language"]))
            try:
                if not draft.get("alignment"):
                    raise ValueError("no alignment yet")
                validate_languages(chosen, data.races[draft["race_id"]],
                                   tongue_alignment(draft["alignment"], _ruleset_of(draft)),
                                   _creation_abilities(draft, data)["INT"], data.languages)
                draft["languages"] = chosen
            except (LanguageError, KeyError, ValueError, TypeError):
                pass  # a pick the step wouldn't accept stays unsaved
        if "age" in raw:
            try:
                typed = _parse_age(raw["age"])
            except HTTPException:
                typed = None           # a value the step wouldn't accept stays unsaved
            else:
                rolled_locked = (_age_table(draft, data) is not None
                                 and (_draft_strict(request, draft)
                                      or draft.get("age_race") != draft.get("race_id")))
                if not rolled_locked:
                    if typed is None:
                        if _age_table(draft, data) is None:
                            draft.pop("age", None)
                    else:
                        draft["age"] = typed
        if "portrait" in raw:
            _set_draft_portrait(draft, data, raw["portrait"])
        if "secondary_skill" in raw:
            skill = str(raw["secondary_skill"] or "")
            if skill and skill not in _available_skills(draft, data):
                raise HTTPException(400, f"Unknown skill: {skill!r}")
            draft.setdefault("picks", {}).setdefault("identity", {})["secondary_skill"] = skill
    else:
        raise HTTPException(404, f"Step '{step}' has no picks to remember.")
    save_draft(draft_id, draft, _drafts_dir(request))
    return Response(status_code=204)


# ── Spells (optional step; only when a picked class casts at L1) ───────────

def _caster_entries(draft: dict[str, Any], data) -> list[dict]:
    """Per-casting-class rendering rows for the spells step."""
    abilities = draft["abilities"]
    ruleset = _ruleset_of(draft)
    int_score = abilities.get("INT", 10)
    books = draft.get("spellbooks", {})
    rows: list[dict] = []
    for cid in _class_ids(draft):
        cls = data.classes[cid]
        if not _casts_at_level_1(cls):
            continue
        if cls.starting_spell_books is not None:
            rows.append(_starting_book_row(draft, cls, data))
            continue
        entry = ClassEntry(class_id=cid, level=1, spellbook=books.get(cid, []))
        ctype = spell_engine.caster_type_of(cls, data)
        enabled_lists = {
            lid for lid in cls.spell_lists
            if lid in data.spell_lists
            and class_spell_list_enabled(data.spell_lists[lid], ruleset)
        }
        accessible = spell_engine.accessible_levels(entry, cls)
        demoted = (spell_engine.DEMOTED_READ_MAGIC_IDS
                   if spell_engine._read_magic_demoted(cls, data, ruleset) else set())
        candidates = sorted(
            (s for s in data.spells.values()
             if set(s.spell_lists) & enabled_lists
             and (ctype == "mental" or s.level in accessible)
             and s.id not in demoted),
            key=lambda s: (s.level, s.name),
        )
        is_dedicated = (ctype == "arcane"
                        and spell_engine.is_dedicated_arcane(cls, data))
        cantrip_required = (spell_engine.beginning_cantrip_count(entry, cls, data, ruleset)
                            if is_dedicated else 0)
        cantrip_candidates = []
        if cantrip_required:
            hide = set()
            if ruleset.read_magic_cantrip:
                hide = spell_engine.DEMOTED_READ_MAGIC_IDS | {spell_engine.READ_MAGIC_CANTRIP_ID}
            cantrip_candidates = [
                {"id": s.id, "name": s.name, "level": s.level,
                 "description": s.description,
                 "entry": spell_entry(s, data.game.terms),
                 "selected": s.id in books.get(cid, [])}
                for s in sorted(
                    (sp for sp in data.spells.values()
                     if sp.level == 0 and set(sp.spell_lists) & enabled_lists
                     and sp.id not in hide),
                    key=lambda sp: sp.name,
                )
            ]
        rows.append({
            "class_id": cid,
            "class_name": cls.name,
            "caster_type": ctype,
            "required": (spell_engine.beginning_spell_count(entry, cls, int_score, ruleset)
                         if ctype in ("arcane", "mental") else 0),
            "advanced": ruleset.advanced_spell_books,
            "candidates": [{"id": s.id, "name": s.name, "level": s.level,
                            "description": s.description,
                            "entry": spell_entry(s, data.game.terms),
                            "selected": s.id in books.get(cid, [])}
                           for s in candidates],
            "cantrip_required": cantrip_required,
            "cantrip_candidates": cantrip_candidates,
        })
    return rows


def _starting_book_row(draft: dict[str, Any], cls, data) -> dict:
    """The spells-step row for a class that starts with one of its premade
    spell books (rolled or chosen, DPB p72) instead of picking spells."""
    chosen = draft.get("starting_books", {}).get(cls.id)
    books = cls.starting_spell_books
    return {
        "class_id": cls.id,
        "class_name": cls.name,
        "caster_type": spell_engine.caster_type_of(cls, data),
        "required": 0,
        "advanced": False,
        "candidates": [],
        "cantrip_required": 0,
        "cantrip_candidates": [],
        "books": [
            {"index": i, "name": book.name, "selected": i == chosen,
             "spells": [{"id": sid, "name": data.spells[sid].name,
                         "level": data.spells[sid].level,
                         "entry": spell_entry(data.spells[sid], data.game.terms)}
                        for sid in book.spell_ids]}
            for i, book in enumerate(books.books)
        ],
        "book_die": f"d{len(books.books)}",
        "book_page": books.page,
    }


def _set_starting_book(draft: dict[str, Any], cls, index: int, data) -> None:
    """Give the draft ``cls``'s premade starting book ``index``: its spells
    become the class's spell book, and the book itself one carried spell
    source, replacing any starting book chosen earlier. An unchanged book keeps
    its source (and so wherever the equipment step put it)."""
    from aose.engine.spell_sources import SpellSourceError, starting_book_source
    try:
        source = starting_book_source(cls, index, data)
    except SpellSourceError as exc:
        raise HTTPException(400, str(exc))
    names = {book.name for book in cls.starting_spell_books.books}
    sources = list(draft.get("spell_sources", []))
    mine = [s for s in sources if s.get("kind") == "spellbook" and s.get("name") in names]
    chosen = dict(draft.get("starting_books", {}))
    if chosen.get(cls.id) == index and [s.get("name") for s in mine] == [source.name]:
        return
    chosen[cls.id] = index
    draft["starting_books"] = chosen
    books = dict(draft.get("spellbooks", {}))
    books[cls.id] = list(cls.starting_spell_books.books[index].spell_ids)
    draft["spellbooks"] = books
    draft["spell_sources"] = [s for s in sources if s not in mine] + [source.model_dump()]
    # The new book hasn't been placed by the player yet (see _land_carried_books).
    gone = {s.get("instance_id") for s in mine}
    placed = [i for i in draft.get("placed_sources", []) if i not in gone]
    if placed:
        draft["placed_sources"] = placed
    else:
        draft.pop("placed_sources", None)


def _form_book_index(form, cls) -> int:
    raw = form.get(f"book_{cls.id}")
    try:
        index = int(raw)
    except (TypeError, ValueError):
        raise HTTPException(400, f"{cls.name} must choose a starting spell book.")
    if not 0 <= index < len(cls.starting_spell_books.books):
        raise HTTPException(400, f"{cls.name} has no starting spell book {raw}.")
    return index


def _apply_spells(draft: dict[str, Any], form, data) -> None:
    int_score = draft["abilities"].get("INT", 10)
    ruleset = _ruleset_of(draft)
    books: dict[str, list[str]] = dict(draft.get("spellbooks", {}))
    for cid in _class_ids(draft):
        cls = data.classes[cid]
        if not _casts_at_level_1(cls):
            continue
        if cls.starting_spell_books is not None:
            _set_starting_book(draft, cls, _form_book_index(form, cls), data)
            books[cid] = list(draft["spellbooks"][cid])
            continue
        entry = ClassEntry(class_id=cid, level=1)
        ctype = spell_engine.caster_type_of(cls, data)
        if ctype == "divine":
            books[cid] = []
            continue
        chosen = list(dict.fromkeys(form.getlist(f"spell_{cid}")))
        required = spell_engine.beginning_spell_count(entry, cls, int_score, ruleset)
        noun = "power" if ctype == "mental" else "starting spell"
        if len(chosen) != required:
            raise HTTPException(
                400, f"{cls.name} must choose exactly {required} {noun}(s); "
                     f"got {len(chosen)}."
            )
        accessible = spell_engine.accessible_levels(entry, cls)
        demoted = (spell_engine.DEMOTED_READ_MAGIC_IDS
                   if spell_engine._read_magic_demoted(cls, data, ruleset) else set())
        for sid in chosen:
            spell = data.spells.get(sid)
            on_list = spell is not None and bool(set(spell.spell_lists) & set(cls.spell_lists))
            if not on_list or (ctype == "arcane" and spell.level not in accessible):
                raise HTTPException(400, f"{sid!r} is not a valid {cls.name} {noun}.")
            if sid in demoted:
                raise HTTPException(400, f"{sid!r} is replaced by the Read Magic Cantrip rule.")

        # Cantrips (CC5): a separate pick, merged into the same spell book.
        cantrips_chosen: list[str] = []
        if ctype == "arcane" and spell_engine.is_dedicated_arcane(cls, data):
            cantrip_required = spell_engine.beginning_cantrip_count(entry, cls, data, ruleset)
            cantrips_chosen = list(dict.fromkeys(form.getlist(f"cantrip_{cid}")))
            if len(cantrips_chosen) != cantrip_required:
                raise HTTPException(
                    400, f"{cls.name} must choose exactly {cantrip_required} cantrip(s); "
                         f"got {len(cantrips_chosen)}."
                )
            for sid in cantrips_chosen:
                spell = data.spells.get(sid)
                on_list = spell is not None and bool(set(spell.spell_lists) & set(cls.spell_lists))
                if not on_list or spell.level != 0:
                    raise HTTPException(400, f"{sid!r} is not a valid {cls.name} cantrip.")
        books[cid] = [*chosen, *cantrips_chosen]
    draft["spellbooks"] = books
    draft["spells_done"] = True


@router.post("/{draft_id}/spells")
async def post_spells(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    form = await request.form()
    _apply_spells(draft, form, data)
    _drop_picks(draft, "class_setup", lambda k: k.startswith(("spell_", "cantrip_", "book_")))
    save_draft(draft_id, draft, _drafts_dir(request))
    return _next_step_redirect(draft_id, draft, data)


@router.post("/{draft_id}/spells/roll-book")
async def post_roll_starting_book(request: Request, draft_id: str, class_id: str = Form(...)):
    """Roll a class's premade starting spell book (DPB p72: roll or choose).
    Choosing stays open under Strict Mode; a second roll does not."""
    from aose.engine.spell_sources import roll_starting_book
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    cls = data.classes.get(class_id)
    if (class_id not in _class_ids(draft) or cls is None
            or cls.starting_spell_books is None or not _casts_at_level_1(cls)):
        raise HTTPException(400, "That class has no starting spell books.")
    if _draft_strict(request, draft) and class_id in draft.get("starting_books", {}):
        raise HTTPException(400, "The starting spell book is already rolled and locked.")
    _set_starting_book(draft, cls, roll_starting_book(cls), data)
    _drop_picks(draft, "class_setup", lambda k: k == f"book_{class_id}")
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/class_setup")


# ── Equipment (always-on step right before Review) ────────────────────────

def _equipment_context(draft: dict[str, Any], game_data, draft_id: str) -> dict:
    """Build the rendering context for the equipment partial — shared between
    the wizard equipment step and the live character sheet."""

    # Build inventory_groups for the box: carried, stashed and each animal or
    # vehicle bought at creation (no retainers yet).
    from aose.sheet.view import build_inventory_groups as _big, AmmoOption
    from aose.engine import storage as _storage
    from aose.engine.ammo import accepts, resolve_ammo
    from aose.models import Ammunition as _Ammunition, Weapon as _Weapon
    load_options: dict = {}
    inventory_groups = []
    companions: list[dict] = []
    _move_targets: list = [
        {"kind": "carried", "id": None, "label": "Carried"},
        {"kind": "stashed", "id": None, "label": "Stashed"},
    ]
    try:
        _spec = _draft_to_spec(draft, game_data)
        inventory_groups = [
            g for g in _big(_spec, game_data)
            if g.kind in ("carried", "stashed", "animal", "vehicle")
        ]
        _move_targets = _storage.move_targets(_spec, game_data)
        from aose.engine.companions import vehicle_cost_gp as _vehicle_cost_gp
        # Sell-back prices per companion (the same half / full the items show).
        for kind, roster in (("animal", _spec.animals), ("vehicle", _spec.vehicles)):
            for c in roster:
                cat = catalog_item(c, game_data)
                cost = (_vehicle_cost_gp(c, game_data) if kind == "vehicle"
                        else int(cat.cost_gp) if cat else 0)
                companions.append({"kind": kind, "id": c.instance_id, "cost_gp": cost})

        # Build ammo load-options for equipped launchers (keyed by weapon instance_id)
        for inst in _spec.items:
            if inst.equip not in ("main_hand", "off_hand"):
                continue
            weapon = catalog_item(inst, game_data)
            if not isinstance(weapon, _Weapon) or not weapon.accepts_ammo:
                continue
            opts = []
            for ammo_inst in _spec.items:
                base = catalog_item(ammo_inst, game_data)
                if isinstance(base, _Ammunition) and accepts(weapon, base):
                    v = resolve_ammo(ammo_inst, game_data)
                    opts.append(AmmoOption(instance_id=ammo_inst.instance_id,
                                           name=v["name"], count=ammo_inst.count))
            if opts:
                load_options[inst.instance_id] = opts
    except Exception:
        pass

    ruleset = _ruleset_of(draft)
    from aose.engine import acquire as acquire_engine
    acquisition = acquire_engine.catalog(
        game_data, acquire_engine.wizard_context(ruleset, _class_ids(draft), game_data,
                                                 cult=_draft_cult(draft, game_data),
                                                 bar=_draft_bar(draft, game_data)))
    kit = _kit_gear(draft, game_data)
    buying = not _buying_off(draft, game_data)
    # The receipt: each purchase, what it cost and a one-press Return at full
    # price. Kit gear was never bought, so it is never on it (a kit, then
    # buying: only what was bought after the kit).
    receipt = draft.get("shop_receipt", [])
    return {
        "receipt": receipt,
        "receipt_return_url": f"/wizard/{draft_id}/acquire/return",
        "spent_gp": sum(r["paid_cp"] for r in receipt) / 100,
        "gold": _draft_purse_gp(draft, game_data),
        "purse": _draft_purse(draft),
        # A kit's coins sit in its belt pouch (DW p19); bought gold is loose.
        "purse_label": "Belt pouch" if _carried_container_coins(draft) and not (
            draft.get("gold") or draft.get("change")) else "Purse",
        "gold_locked": draft.get("gold_locked", False),
        # Where the kit's gold sits when it isn't loose (DW p19: the belt pouch).
        "purse_note": _purse_note(draft, game_data),
        "acquisition": acquisition,
        "acquire_url": f"/wizard/{draft_id}/acquire",
        # Full price back is the receipt's; with buying off (DW p19's
        # optional rule) kit gear can't be sold for shop money either.
        "remove_modes": ("drop", "sell") if buying else ("drop",),
        "ammo_load_options": load_options,
        "move_targets": _move_targets,
        "inv_move_url": f"/wizard/{draft_id}/inventory/move",
        "inventory_groups": inventory_groups,
        "companions": companions,
        "companion_remove_url": f"/wizard/{draft_id}/companion/remove",
        # Weapons a race or class change put down (_unequip_barred).
        "equipment_notices": list(draft.get("equipment_notices", [])),
    }


@router.get("/{draft_id}/equipment", response_class=HTMLResponse)
async def get_equipment(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    redirect = _gate(request, draft, "equipment", draft_id)
    if redirect:
        return redirect
    data = game_data(request, draft)
    ctx = _base_context(request, draft_id, draft, "equipment")
    ctx.update(_equipment_context(draft, data, draft_id))
    ctx["gold_rolled"] = "gold" in draft
    ctx["gold_locked"] = _gold_locked(request, draft)
    ctx["target_url_prefix"] = f"/wizard/{draft_id}/equipment"
    ctx["ammo_url_prefix"] = f"/wizard/{draft_id}"
    # Quick equipment (CC2 p16): the kit-or-buy choice, and the kit's parts.
    strict = _draft_strict(request, draft)
    class_ids = _class_ids(draft)
    ctx["gear"] = gear_view(draft, data, class_ids, strict=strict)
    ctx["kit"] = (kit_view(draft, data, draft_parts(draft, data, class_ids), strict=strict)
                  if gear_method(draft, data, class_ids) == "kit" else None)
    return page(request, "wizard", ctx)


def _gold_locked(request: Request, draft: dict[str, Any]) -> bool:
    """The starting-gold roll is locked by a purchase (stored), or — while the
    campaign is in Strict Mode — as soon as it has been rolled."""
    return bool(draft.get("gold_locked")) or ("gold" in draft and _draft_strict(request, draft))


def _kit_gear(draft: dict[str, Any], data) -> bool:
    """The draft's gear comes from the kit: it takes the kit, or has applied
    one (which stays through a class change). Kit gear is never refunded."""
    return gear_method(draft, data, _class_ids(draft)) == "kit" or kit_applied(draft)


def _buying_off(draft: dict[str, Any], data) -> bool:
    """The draft's gear comes from the kit and buying equipment is off (DW p19:
    buying is the optional rule): there is no shop at creation."""
    return not _ruleset_of(draft).buy_equipment and _kit_gear(draft, data)


BUYING_OFF = "Buying equipment isn't used for this character."


def _kit_pending(draft: dict[str, Any], data) -> bool:
    """The draft takes the starting kit and hasn't applied it yet."""
    return gear_method(draft, data, _class_ids(draft)) == "kit" and not kit_applied(draft)


@router.post("/{draft_id}/equipment/roll-gold")
async def post_equipment_roll_gold(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    class_ids = _class_ids(draft)
    if gear_method(draft, data, class_ids) == "kit":
        raise HTTPException(400, "Starting gold comes from the kit.")
    if _gold_locked(request, draft):
        raise HTTPException(400, "Starting gold is already rolled and locked.")
    gear = gear_view(draft, data, class_ids, strict=_draft_strict(request, draft))
    if gear is not None and gear["must_choose"]:
        raise HTTPException(400, "Choose quick equipment or buying first.")
    if draft.get("gear_method") == "kit":
        # A kit chosen for an earlier class isn't offered for this one: buying
        # drops it, so a change back can't add the kit to bought gear (CC2 p16:
        # the kit comes "instead of" 3d6 x 10 gp). An applied kit set
        # gold_locked, which refused above.
        draft.pop("gear_method")
        draft.pop("kit", None)
    with labelled("Starting gold (×10 gp)"):
        draft["gold"] = roll_starting_gold()
    draft.pop("change", None)
    # The first purchase locks it (buy route); Strict Mode locks a rolled
    # amount live (see _gold_locked), so nothing strict is stored here.
    draft["gold_locked"] = False
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


# ── Quick equipment: the kit-or-buy choice and the kit (CC2 p16) ───────────
# The draft state and its refusals live in aose/web/wizard_kit.py.

@router.post("/{draft_id}/gear-method")
async def post_gear_method(request: Request, draft_id: str, method: str = Form("")):
    """Choose to buy or to roll the starting kit. Outside Strict a change of
    method clears the equipment step; under Strict it locks once rolled."""
    draft = _load(request, draft_id)
    redirect = _gate(request, draft, "equipment", draft_id)
    if redirect:
        return redirect
    set_gear_method(draft, game_data(request, draft), _class_ids(draft), method,
                    strict=_draft_strict(request, draft))
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


def _kit_route(request: Request, draft_id: str):
    """``(draft, data, parts)`` for a kit route, or the step gate's redirect.
    Refuses a draft that isn't taking the kit."""
    draft = _load(request, draft_id)
    redirect = _gate(request, draft, "equipment", draft_id)
    if redirect:
        return redirect
    data = game_data(request, draft)
    class_ids = _class_ids(draft)
    if gear_method(draft, data, class_ids) != "kit":
        raise HTTPException(400, "This character isn't using quick equipment.")
    return draft, data, draft_parts(draft, data, class_ids)


def _kit_saved(request: Request, draft_id: str, draft: dict[str, Any]) -> RedirectResponse:
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/kit/roll")
async def post_kit_roll(request: Request, draft_id: str, part: str = Form(...)):
    loaded = _kit_route(request, draft_id)
    if isinstance(loaded, RedirectResponse):
        return loaded
    draft, data, parts = loaded
    target = next((p for p in parts if p.key == part), None)
    with labelled(qe.part_name(target) if target is not None else part):
        kit_roll(draft, data, parts, part, strict=_draft_strict(request, draft),
                 ruleset=_ruleset_of(draft))
    return _kit_saved(request, draft_id, draft)


@router.post("/{draft_id}/kit/choose")
async def post_kit_choose(request: Request, draft_id: str,
                          part: str = Form(...), row: int = Form(...)):
    loaded = _kit_route(request, draft_id)
    if isinstance(loaded, RedirectResponse):
        return loaded
    draft, _data, parts = loaded
    kit_choose(draft, parts, part, row)
    return _kit_saved(request, draft_id, draft)


@router.post("/{draft_id}/kit/unpick")
async def post_kit_unpick(request: Request, draft_id: str,
                          part: str = Form(...), index: int = Form(...)):
    loaded = _kit_route(request, draft_id)
    if isinstance(loaded, RedirectResponse):
        return loaded
    draft, data, parts = loaded
    kit_unpick(draft, parts, part, index, strict=_draft_strict(request, draft), data=data)
    return _kit_saved(request, draft_id, draft)


@router.post("/{draft_id}/kit/note")
async def post_kit_note(request: Request, draft_id: str,
                        part: str = Form(...), text: str = Form("")):
    loaded = _kit_route(request, draft_id)
    if isinstance(loaded, RedirectResponse):
        return loaded
    draft, _data, parts = loaded
    kit_note(draft, parts, part, text)
    return _kit_saved(request, draft_id, draft)


@router.post("/{draft_id}/kit/apply")
async def post_kit_apply(request: Request, draft_id: str):
    """Put the rolled kit on the character: its gear lands as bought gear
    does, its gp becomes the starting gold, and the kit and gold lock."""
    loaded = _kit_route(request, draft_id)
    if isinstance(loaded, RedirectResponse):
        return loaded
    draft, data, parts = loaded
    if kit_applied(draft):
        raise HTTPException(400, "The kit is already applied.")
    kit = kit_assemble(draft, data, parts)
    spec = _draft_to_spec(draft, data)
    qe.place_kit(spec, kit, data)
    _land_carried_books(spec, data, draft.get("placed_sources", ()))
    _store_inventory(draft, spec)
    if spec.spell_sources:
        draft["spell_sources"] = [src.model_dump() for src in spec.spell_sources]
    # Review needs "gold" on the draft (see _next_incomplete_step), 0 included.
    draft.setdefault("gold", 0)
    mark_applied(draft, parts, _class_ids(draft))
    draft["gold_locked"] = True
    return _kit_saved(request, draft_id, draft)


@router.post("/{draft_id}/acquire")
async def post_acquire(request: Request, draft_id: str,
                       line: str = Form(...), mode: str = Form("buy")):
    """Buy one acquisition line with the draft's carried starting gold."""
    from pydantic import ValidationError
    from aose.engine import acquire as acquire_engine
    from aose.models.acquisition import AcquisitionLine
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    if _buying_off(draft, data):
        raise HTTPException(400, BUYING_OFF)
    if _kit_pending(draft, data):
        raise HTTPException(400, "Apply the starting kit first.")
    try:
        parsed = AcquisitionLine.model_validate_json(line)
    except ValidationError as e:
        raise HTTPException(400, "; ".join(err["msg"] for err in e.errors()) or "Invalid line")
    try:
        spec = _draft_to_spec(draft, data)
        context = acquire_engine.wizard_context(_ruleset_of(draft), _class_ids(draft), data,
                                                cult=_draft_cult(draft, data),
                                                bar=_draft_bar(draft, data))
        acquire_engine.validate(parsed, data, context, mode)
        # The purse is the carried coins and those in carried containers (a
        # kit's belt pouch, DW p19), as the payload's gold shows.
        before = {i.instance_id for i in spec.items}
        receipt = acquire_engine.buy_with_receipt(spec, parsed, data, context.ruleset,
                                                  from_containers=True)
        _ready_new_gear(draft, spec, data, [i for i in spec.items if i.instance_id not in before])
    except acquire_engine.AcquisitionDisabled as e:
        raise HTTPException(403, "This item is disabled by the campaign's GM."
                            if draft.get("campaign_id") else str(e))
    except (acquire_engine.AcquisitionError, ValueError) as e:
        raise HTTPException(400, str(e))
    _store_inventory(draft, spec)
    draft.setdefault("shop_receipt", []).append(receipt.model_dump())
    draft["gold_locked"] = True  # first purchase locks the starting-gold roll
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/acquire/return")
async def post_acquire_return(request: Request, draft_id: str, line_id: str = Form(...)):
    """Return one purchase on the receipt at full price."""
    from aose.engine import acquire as acquire_engine
    from aose.models.acquisition import ShopReceiptLine
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    raw = next((r for r in draft.get("shop_receipt", []) if r.get("id") == line_id), None)
    if raw is None:
        raise HTTPException(400, "That purchase is no longer on the receipt.")
    spec = _draft_to_spec(draft, data)
    try:
        acquire_engine.return_purchase(spec, ShopReceiptLine.model_validate(raw), data)
    except (acquire_engine.AcquisitionError, ValueError) as e:
        raise HTTPException(400, str(e))
    _store_inventory(draft, spec)
    draft["shop_receipt"] = [r for r in draft["shop_receipt"] if r.get("id") != line_id]
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


def _ready_new_gear(draft: dict[str, Any], spec: CharacterSpec, data, bought) -> None:
    """A weapon, armour or shield just bought goes in hand or on, when its place
    is free and the class may use it, so the first sword bought is the one the
    sheet's Weapon in hand shows. Anything the rules refuse (a class's barred
    armour, a shield beside a two-handed weapon) simply stays carried."""
    from aose.engine import inventory_actions as _ia
    from aose.models import Armor, Weapon
    taken = {i.equip for i in spec.items if i.equip}
    classes = [data.classes[cid] for cid in _class_ids(draft) if cid in data.classes]
    ruleset = _ruleset_of(draft)
    for inst in bought:
        item = catalog_item(inst, data)
        if isinstance(item, Armor):
            slot = "off_hand" if item.is_shield else "armor"
        elif isinstance(item, Weapon):
            slot = "main_hand"
        else:
            continue
        if slot in taken:
            continue
        try:
            _ia.equip_thing(spec, "item", inst.instance_id, data=data,
                            allowed_weapons=allowed_weapon_ids(
                                _draft_weapon_classes(draft, data), data, ruleset,
                                bar=_draft_bar(draft, data)),
                            allowed_armor=allowed_armor_ids(classes, data),
                            allow_shields=shields_allowed(classes))
        except (ValueError, WieldError):
            continue
        taken = {i.equip for i in spec.items if i.equip}


def _store_inventory(draft: dict[str, Any], spec: CharacterSpec) -> None:
    """Write the spec's possessions and coins back to the draft: carried gp as
    ``gold``, any other carried coins (change from a copper-priced purchase or
    sale) as ``change`` ({denom: count}), and coins in a container (a kit's
    belt pouch) as ``stowed_coins``."""
    from aose.models.storage import StorageLocation as _SL
    draft.pop("equipment_notices", None)      # shown once; the player has moved on
    draft["items"] = [i.model_dump() for i in spec.items]
    draft["containers"] = [c.model_dump() for c in spec.containers]
    draft["magic_items"] = [m.model_dump() for m in spec.magic_items]
    draft["animals"] = [a.model_dump() for a in spec.animals]
    draft["vehicles"] = [v.model_dump() for v in spec.vehicles]
    if spec.other_possessions or "other_possessions" in draft:
        draft["other_possessions"] = list(spec.other_possessions)   # a kit's trinket line
    carried = _SL(kind="carried")
    gold = sum(c.count for c in spec.coins if c.denom == "gp" and c.location == carried)
    if gold or "gold" in draft:
        draft["gold"] = gold
    change = {c.denom: c.count for c in spec.coins
              if c.denom != "gp" and c.location == carried and c.count}
    if change or "change" in draft:
        draft["change"] = change
    # Coins that sit elsewhere, such as a kit's gold in its belt pouch (DW p19).
    stowed = [c.model_dump() for c in spec.coins if c.location != carried and c.count]
    if stowed or "stowed_coins" in draft:
        draft["stowed_coins"] = stowed


def _carried_container_coins(draft: dict[str, Any]) -> list[dict]:
    """The draft's stowed coins that sit in a carried container (a kit's belt
    pouch): the shop may spend them (``shop.spend_cp_on_person``)."""
    carried = {c["instance_id"] for c in draft.get("containers", [])
               if (c.get("location") or {}).get("kind", "carried") == "carried"}
    return [c for c in draft.get("stowed_coins", [])
            if (c.get("location") or {}).get("kind") == "container"
            and c["location"].get("id") in carried]


def _draft_purse_gp(draft: dict[str, Any], data=None) -> float:
    """Everything the draft can spend, in gp: its gold, its change, and the
    coins in its carried containers."""
    from aose.engine.currency import RATES
    change = draft.get("change") or {}
    pouch = _carried_container_coins(draft)
    if not change and not pouch:
        return draft.get("gold", 0)
    cp = (draft.get("gold", 0) * RATES["gp"] + sum(RATES[d] * n for d, n in change.items())
          + sum(RATES[c["denom"]] * c["count"] for c in pouch))
    return cp / RATES["gp"]


def _draft_purse(draft: dict[str, Any]) -> list[dict]:
    """The draft's spendable coins per denomination, highest first."""
    from aose.engine.currency import DENOMINATIONS
    totals = dict(draft.get("change") or {})
    totals["gp"] = totals.get("gp", 0) + draft.get("gold", 0)
    for c in _carried_container_coins(draft):
        totals[c["denom"]] = totals.get(c["denom"], 0) + c["count"]
    return [{"denom": d, "count": totals[d]} for d in DENOMINATIONS if totals.get(d)]


def _purse_note(draft: dict[str, Any], data) -> str | None:
    """Where the kit's coins sit, when they are in a container (DW p19: "a belt
    pouch containing 3d6 gold pieces"), e.g. "Your 12 gp is in your belt
    pouch."; None otherwise."""
    if not _kit_gear(draft, data):
        return None
    names = {c["instance_id"]: c["catalog_id"] for c in draft.get("containers", [])}
    parts = []
    for coins in draft.get("stowed_coins", []):
        where = names.get((coins.get("location") or {}).get("id"))
        item = data.items.get(where) if where else None
        if item is not None and coins.get("count"):
            parts.append(f"{coins['count']} {coins['denom']} is in your {item.name.lower()}")
    return f"Your {' and '.join(parts)}." if parts else None


@router.post("/{draft_id}/inventory/equip")
async def wiz_inventory_equip(request: Request, draft_id: str,
                              category: str = Form(...), instance_id: str = Form(...),
                              slot: str | None = Form(None)):
    from aose.engine import inventory_actions as _ia
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    classes = [data.classes[cid] for cid in _class_ids(draft) if cid in data.classes]
    ruleset = _ruleset_of(draft)
    spec = _draft_to_spec(draft, data)
    try:
        _ia.equip_thing(spec, category, instance_id, data=data, slot=slot,
                        two_weapon=ruleset.two_weapon_fighting,
                        eligible=two_weapon_eligible(classes),
                        allowed_weapons=allowed_weapon_ids(
                            _draft_weapon_classes(draft, data), data, ruleset,
                            bar=_draft_bar(draft, data)),
                        allowed_armor=allowed_armor_ids(classes, data),
                        allow_shields=shields_allowed(classes))
    except (ValueError, WieldError) as e:
        raise HTTPException(400, str(e))
    _store_inventory(draft, spec)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/inventory/unequip")
async def wiz_inventory_unequip(request: Request, draft_id: str,
                                category: str = Form(...), instance_id: str = Form(...)):
    from aose.engine import inventory_actions as _ia
    draft = _load(request, draft_id)
    spec = _draft_to_spec(draft, game_data(request, draft))
    try:
        _ia.unequip_thing(spec, category, instance_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _store_inventory(draft, spec)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/inventory/sell")
async def wiz_inventory_sell(request: Request, draft_id: str,
                             category: str = Form(...), instance_id: str = Form(...),
                             mode: str = Form(...), count: int | None = Form(None)):
    from aose.engine import inventory_actions as _ia
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    if mode in ("sell", "refund") and _buying_off(draft, data):
        raise HTTPException(400, BUYING_OFF)
    if mode == "refund" and _kit_gear(draft, data):
        raise HTTPException(400, "Kit gear can't be refunded; sell it instead.")
    spec = _draft_to_spec(draft, data)
    try:
        _ia.sell_thing(spec, category, instance_id, mode, data, count=count)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _store_inventory(draft, spec)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/inventory/consume")
async def wiz_inventory_consume(request: Request, draft_id: str,
                                category: str = Form("item"),
                                instance_id: str = Form(...),
                                count: int = Form(1)):
    from aose.engine import storage as _storage
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    spec = _draft_to_spec(draft, data)
    try:
        _storage.consume_item(spec, instance_id, count, data=data)
    except _storage.StorageError as e:
        raise HTTPException(400, str(e))
    _store_inventory(draft, spec)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/inventory/charge")
async def wiz_inventory_charge(request: Request, draft_id: str,
                               category: str = Form(...), instance_id: str = Form(...),
                               op: str = Form("use")):
    from aose.engine import inventory_actions as _ia
    draft = _load(request, draft_id)
    spec = _draft_to_spec(draft, game_data(request, draft))
    try:
        if op == "reset":
            _ia.reset_charges_thing(spec, category, instance_id)
        else:
            _ia.use_charge_thing(spec, category, instance_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _store_inventory(draft, spec)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/inventory/note")
async def wiz_inventory_note(request: Request, draft_id: str,
                             category: str = Form(...), instance_id: str = Form(...),
                             note: str = Form("")):
    from aose.engine import inventory_actions as _ia
    draft = _load(request, draft_id)
    spec = _draft_to_spec(draft, game_data(request, draft))
    try:
        _ia.set_note_thing(spec, category, instance_id, note)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _store_inventory(draft, spec)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/inventory/move")
async def wiz_inventory_move(request: Request, draft_id: str):
    """Single movement front door for every owned thing in the wizard."""
    from aose.engine import storage as _storage
    from aose.models.storage import StorageLocation
    from pydantic import ValidationError as _ValidationError
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    form = await request.form()
    category = form.get("category", "")
    ref_id = (form.get("item_id") or form.get("instance_id")
              or form.get("denom") or "")
    try:
        dest = StorageLocation(kind=form.get("dest_kind", "carried"),
                               id=form.get("dest_id") or None)
        src = (StorageLocation(kind=form.get("src_kind"),
                               id=form.get("src_id") or None)
               if form.get("src_kind") else None)
    except _ValidationError as exc:
        raise HTTPException(400, str(exc))
    raw = form.get("count")
    count = int(raw) if raw not in (None, "") else None
    spec = _draft_to_spec(draft, data)
    try:
        _storage.move_thing(spec, category, ref_id, dest,
                            count=count, src=src,
                            data=data)
    except (KeyError, _storage.StorageError) as e:
        raise HTTPException(400, str(e))
    if category == "source" and ref_id not in draft.get("placed_sources", []):
        # The player chose this book's place: landing mustn't move it again.
        draft["placed_sources"] = [*draft.get("placed_sources", []), ref_id]
    _store_inventory(draft, spec)
    draft.update({
        "coins": [s.model_dump() for s in spec.coins],
        "gems": [g.model_dump() for g in spec.gems],
        "jewellery": [j.model_dump() for j in spec.jewellery],
        "spell_sources": [s.model_dump() for s in spec.spell_sources],
    })
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/companion/remove")
async def wiz_companion_remove(request: Request, draft_id: str,
                               kind: str = Form(...), instance_id: str = Form(...),
                               mode: str = Form(...)):
    """Sell, refund or release an animal or vehicle bought at creation, priced
    as the wizard's item sell-back (half / full / nothing). What it carries
    (and an animal's worn barding) comes back to Carried."""
    from aose.engine import companions as _companions
    from aose.engine import storage as _storage
    from aose.models.storage import StorageLocation
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    if kind not in ("animal", "vehicle"):
        raise HTTPException(400, f"Unknown companion kind {kind!r}")
    if mode not in REMOVE_MODES:
        raise HTTPException(400, f"Unknown remove mode {mode!r}")
    spec = _draft_to_spec(draft, data)
    roster = spec.animals if kind == "animal" else spec.vehicles
    if not any(c.instance_id == instance_id for c in roster):
        raise HTTPException(400, f"No {kind} with id {instance_id!r}")
    gold = draft.get("gold", 0)
    try:
        _storage.unload_to_carried(spec, StorageLocation(kind=kind, id=instance_id), data)
        if kind == "animal":
            spec.items, spec.animals = _companions.clear_armor(
                spec.items, spec.animals, instance_id, data)
            spec.animals, gold = _companions.remove_animal(
                spec.animals, gold, instance_id, mode, data)
        else:
            spec.vehicles, gold = _companions.remove_vehicle(
                spec.vehicles, gold, instance_id, mode, data)
            spec.animals = _companions.unhitch_team(spec.animals, instance_id)
    except ValueError as e:  # StorageError and the companions' errors
        raise HTTPException(400, str(e))
    _store_inventory(draft, spec)
    draft["gold"] = gold
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/equipment/remove-container")
async def equipment_remove_container(request: Request, draft_id: str,
                                     instance_id: str = Form(...),
                                     mode: str = Form(...)):
    from aose.engine.shop import sell_container as _sell_container
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    if mode in ("sell", "refund") and _buying_off(draft, data):
        raise HTTPException(400, BUYING_OFF)
    if mode == "refund" and _kit_gear(draft, data):
        raise HTTPException(400, "Kit gear can't be refunded; sell it instead.")
    spec = _draft_to_spec(draft, data)
    try:
        _sell_container(spec, instance_id, mode, data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _store_inventory(draft, spec)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/inventory/use-as-container")
async def wiz_use_as_container(request: Request, draft_id: str):
    from aose.engine import storage as _storage
    from aose.models.storage import StorageLocation
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    form = await request.form()
    owner_kind = form.get("owner_kind", "carried")
    owner_id = form.get("owner_id") or None
    item_id = form.get("item_id", "")
    spec = _draft_to_spec(draft, data)
    try:
        owner = StorageLocation(kind=owner_kind, id=owner_id)
        _storage.use_as_container(spec, owner, item_id, data)
    except (ValueError, _storage.StorageError) as e:
        raise HTTPException(400, str(e))
    _store_inventory(draft, spec)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/ammo/load")
async def wiz_ammo_load(request: Request, draft_id: str,
                        weapon_key: str = Form(...), instance_id: str = Form(...)):
    """weapon_key is the weapon's instance_id; instance_id is the ammo instance_id."""
    draft = _load(request, draft_id)
    spec = _draft_to_spec(draft, game_data(request, draft))
    weapon_inst = next((i for i in spec.items if i.instance_id == weapon_key), None)
    if weapon_inst is None:
        raise HTTPException(400, f"Weapon {weapon_key!r} not found")
    weapon_inst.loaded_ammo_id = instance_id
    _store_inventory(draft, spec)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/ammo/unload")
async def wiz_ammo_unload(request: Request, draft_id: str,
                          weapon_key: str = Form(...)):
    """weapon_key is the weapon's instance_id."""
    draft = _load(request, draft_id)
    spec = _draft_to_spec(draft, game_data(request, draft))
    weapon_inst = next((i for i in spec.items if i.instance_id == weapon_key), None)
    if weapon_inst is None:
        raise HTTPException(400, f"Weapon {weapon_key!r} not found")
    weapon_inst.loaded_ammo_id = None
    _store_inventory(draft, spec)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/ammo/adjust")
async def wiz_ammo_adjust(request: Request, draft_id: str,
                          instance_id: str = Form(...), delta: int = Form(...)):
    draft = _load(request, draft_id)
    spec = _draft_to_spec(draft, game_data(request, draft))
    ammo_inst = next((i for i in spec.items if i.instance_id == instance_id), None)
    if ammo_inst is None:
        raise HTTPException(400, f"Ammo {instance_id!r} not found")
    ammo_inst.count = max(0, ammo_inst.count + delta)
    if ammo_inst.count == 0:
        for i in spec.items:
            if i.loaded_ammo_id == instance_id:
                i.loaded_ammo_id = None
        spec.items.remove(ammo_inst)
    _store_inventory(draft, spec)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/ammo/remove")
async def wiz_ammo_remove(request: Request, draft_id: str,
                          instance_id: str = Form(...)):
    draft = _load(request, draft_id)
    spec = _draft_to_spec(draft, game_data(request, draft))
    ammo_inst = next((i for i in spec.items if i.instance_id == instance_id), None)
    if ammo_inst is None:
        raise HTTPException(400, f"Ammo {instance_id!r} not found")
    for i in spec.items:
        if i.loaded_ammo_id == instance_id:
            i.loaded_ammo_id = None
    spec.items.remove(ammo_inst)
    _store_inventory(draft, spec)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/equipment")


@router.post("/{draft_id}/equipment")
async def post_equipment_continue(request: Request, draft_id: str):
    """Advance from Equipment to Review.  Locks the gold roll even if the
    user didn't buy anything — they've explicitly chosen to stop shopping."""
    draft = _load(request, draft_id)
    if _kit_pending(draft, game_data(request, draft)):
        raise HTTPException(400, "Apply the starting kit first.")
    draft.setdefault("gold_locked", True)
    save_draft(draft_id, draft, _drafts_dir(request))
    return _redirect(f"/wizard/{draft_id}/review")


def _draft_to_spec(draft: dict[str, Any], data) -> CharacterSpec:
    ruleset = RuleSet(**draft.get("ruleset", {}))
    ids = _class_ids(draft)
    if not _has_hp(draft):
        raise HTTPException(400, "Roll hit points first.")
    if "hp_rolls" in draft:
        hp_rolls = draft["hp_rolls"]
    else:
        hp_rolls = [draft["hp_roll"]]  # single-class storage

    if len(ids) != len(hp_rolls):
        raise RuntimeError(
            f"Draft inconsistency: {len(ids)} class(es) vs {len(hp_rolls)} HP roll(s)"
        )

    books = draft.get("spellbooks", {})
    classes = [
        ClassEntry(class_id=cid, level=1, hp_rolls=[hp_rolls[i]],
                   spellbook=list(books.get(cid, [])))
        for i, cid in enumerate(ids)
    ]
    from aose.models import CoinStack
    from aose.models.storage import StorageLocation as _SLdts
    _carried_dts = _SLdts(kind="carried")
    gold = draft.get("gold", 0)
    return CharacterSpec(
        name=draft["name"],
        abilities=_creation_abilities(draft, data),
        race_id=draft["race_id"],
        classes=classes,
        alignment=draft["alignment"],
        secondary_skills=list(draft.get("secondary_skill") or []),
        age=draft.get("age"),
        languages=list(draft.get("languages", [])),
        weapon_proficiencies=list((draft.get("proficiencies") or {}).get("weapons", [])),
        weapon_specialisations=list((draft.get("proficiencies") or {}).get("specialisations", [])),
        feature_choices=dict(draft.get("feature_choices", {})),
        choice_params=_draft_choice_params(draft),
        items=[ItemInstance.model_validate(i) for i in draft.get("items", [])],
        containers=[
            ContainerInstance.model_validate(c) for c in draft.get("containers", [])
        ],
        magic_items=[
            MagicItemInstance.model_validate(m) for m in draft.get("magic_items", [])
        ],
        animals=[AnimalInstance.model_validate(a) for a in draft.get("animals", [])],
        vehicles=[VehicleInstance.model_validate(v) for v in draft.get("vehicles", [])],
        other_possessions=list(draft.get("other_possessions", [])),
        coins=([CoinStack(denom="gp", count=gold, location=_carried_dts)] if gold else [])
              + [CoinStack(denom=d, count=n, location=_carried_dts)
                 for d, n in (draft.get("change") or {}).items() if n]
              + [CoinStack.model_validate(c) for c in draft.get("stowed_coins", [])],
        spell_sources=_draft_spell_sources(draft),
        ruleset=ruleset,
        race_method=_race_method(draft),
        cult=_draft_cult(draft, data).id if _draft_cult(draft, data) else None,
        portrait=_draft_portrait(draft),
    )


def _set_draft_portrait(draft: dict[str, Any], data, picked) -> None:
    """Store the identity step's portrait pick, tied to the race it was picked
    for; the race's default (or no pick) stores nothing."""
    picked = str(picked or "") or None
    if picked is not None and picked not in data.portraits:
        raise HTTPException(400, "That portrait isn't in this game's library.")
    default = default_portrait(data, draft["race_id"])
    if picked is None or (default is not None and picked == default.id):
        draft.pop("portrait", None)
        draft.pop("portrait_race", None)
    else:
        draft["portrait"] = picked
        draft["portrait_race"] = draft["race_id"]


def _draft_portrait(draft: dict[str, Any]) -> str | None:
    """The portrait picked at the identity step, while the race it was picked
    for is still the draft's (a race change brings back the new race's default)."""
    if draft.get("portrait_race") != draft.get("race_id"):
        return None
    return draft.get("portrait")


def _draft_choice_params(draft: dict[str, Any]) -> dict[str, str]:
    """The draft's pick texts (a Slayer's foe) for the options still picked:
    a text typed for an option since swapped out is left behind. The wizard
    keys the first pick by the option id, which is ``param_key(id, 1)``."""
    picked = {o for chosen in draft.get("feature_choices", {}).values() for o in chosen}
    return {k: v for k, v in draft.get("choice_params", {}).items()
            if k.partition("#")[0] in picked}


def _draft_spell_sources(draft: dict[str, Any]) -> list[SpellSource]:
    """The draft's spell books (a starting book). One left inside a container
    or companion the equipment step has since sold or dropped is carried."""
    holders = {(kind, x.get("instance_id"))
               for kind, key in (("container", "containers"), ("animal", "animals"),
                                 ("vehicle", "vehicles"))
               for x in draft.get(key, [])}
    sources = []
    for raw in draft.get("spell_sources", []):
        source = SpellSource.model_validate(raw)
        at = source.location
        if at.kind in ("container", "animal", "vehicle") and (at.kind, at.id) not in holders:
            source.location = StorageLocation(kind="carried")
        sources.append(source)
    return sources


def _land_carried_books(spec: CharacterSpec, data, placed=()) -> None:
    """Stow each carried spell book as newly acquired gear lands (a backpack
    in slot mode, DPB p149), as the kit's own gear is placed. A book the
    player moved (its instance id in ``placed``) stays where they put it."""
    from aose.engine.storage import landing_location_for
    for index, source in enumerate(list(spec.spell_sources)):
        if source.location.kind != "carried" or source.instance_id in placed:
            continue
        del spec.spell_sources[index]
        source.location = landing_location_for(spec, "spell_sources", source, data)
        spec.spell_sources.insert(index, source)


def _roll_lifespan(spec: CharacterSpec, draft: dict[str, Any], data) -> None:
    """Settle the Age and Lifespan rule's lifespan as the character is made:
    the one the player rolled on the Identity step, or — under Strict Mode,
    where it is never in the draft — a secret roll now."""
    from aose.engine.age import age_table, roll_lifespan
    table = age_table(data.races[spec.race_id], spec.ruleset)
    if table is None or table.lifespan is None:     # no rule, or immortal
        return
    rolled = _draft_lifespan(draft)
    if rolled is not None:
        spec.lifespan = rolled
    else:
        spec.lifespan = roll_lifespan(table)


@router.get("/{draft_id}/review", response_class=HTMLResponse)
async def get_review(request: Request, draft_id: str):
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    redirect = _gate(request, draft, "review", draft_id)
    if redirect:
        return redirect
    from aose.sheet.view import build_sheet
    spec = _draft_to_spec(draft, data)
    sheet = build_sheet(spec, data, strict=_draft_strict(request, draft))
    ctx = _base_context(request, draft_id, draft, "review")
    ctx["sheet"] = sheet
    return page(request, "wizard", ctx)


@router.post("/{draft_id}/finalize")
async def post_finalize(request: Request, draft_id: str):
    from aose.characters.database import HostedCharacters
    characters_dir = _characters_dir(request)
    if isinstance(characters_dir, HostedCharacters):
        # Persist the result before removing the file. A failed commit keeps
        # the draft; a failed cleanup or response retry reuses the same UUID.
        with characters_dir.database.transaction() as conn:
            previous = conn.execute("""SELECT f.character_id, c.id AS live
                FROM hosted_finalizations f LEFT JOIN characters c ON c.id = f.character_id
                WHERE f.owner_uid = ? AND f.draft_id = ?""",
                (characters_dir.uid, draft_id)).fetchone()
            if previous:
                if previous["live"] is None:
                    raise HTTPException(409, "The character created from this draft has been deleted.")
                char_id = previous["character_id"]
            else:
                draft = _load(request, draft_id)
                data = game_data(request, draft)
                spec = _draft_to_spec(draft, data)
                _land_carried_books(spec, data, draft.get("placed_sources", ()))
                _roll_lifespan(spec, draft, data)
                if draft.get("campaign_id"):
                    from aose.campaigns.content import CampaignContentError, validate_campaign_creation
                    try:
                        validate_campaign_creation(spec, _ruleset_of(draft), data)
                    except CampaignContentError as exc:
                        raise HTTPException(403, str(exc))
                if draft.get("retainer"):
                    # A referee's retainer: their own character, on offer in
                    # the campaign rather than assigned to it (Training off).
                    from aose.campaigns.retainer_pool import offer_rules
                    spec.ruleset = offer_rules(spec.ruleset)
                await _apply_for_hire(request, draft, spec)
                char_id = new_character_id()
                immutable_id = save_character(char_id, spec, characters_dir)
                if draft.get("campaign_id"):
                    from aose.campaigns.retainer_pool import RetainerPoolService
                    from aose.campaigns.service import CampaignError, CampaignService
                    try:
                        if draft.get("retainer"):
                            RetainerPoolService(characters_dir.database, data).add_built(
                                conn, draft["campaign_id"], characters_dir.uid, immutable_id,
                                draft["campaign_rules_revision"])
                        else:
                            CampaignService(characters_dir.database, request_games(request)).complete_creation(
                                conn, draft["campaign_id"], characters_dir.uid, immutable_id,
                                draft["campaign_rules_revision"])
                    except CampaignError as exc:
                        raise HTTPException(exc.status, exc.message)
                conn.execute("""INSERT INTO hosted_finalizations(owner_uid, draft_id, character_id)
                    VALUES (?, ?, ?)""", (characters_dir.uid, draft_id, immutable_id))
            drafts_dir = _drafts_dir(request)
            characters_dir.database.after_commit(lambda: delete_draft(draft_id, drafts_dir))
        return _redirect(f"/character/{char_id}")
    draft = _load(request, draft_id)
    data = game_data(request, draft)
    spec = _draft_to_spec(draft, data)
    _land_carried_books(spec, data, draft.get("placed_sources", ()))
    _roll_lifespan(spec, draft, data)
    await _apply_for_hire(request, draft, spec)
    char_id = new_character_id()
    save_character(char_id, spec, characters_dir)
    delete_draft(draft_id, _drafts_dir(request))
    return _redirect(f"/character/{char_id}")


async def _apply_for_hire(request: Request, draft: dict, spec) -> None:
    """Review's *Create as a retainer for hire* (spec
    2026-12-11-hireable-characters): not for a campaign's player character; a
    referee's retainer draft is always for hire. Refused with several classes
    or companions bought at creation."""
    if draft.get("retainer"):
        wanted = True
    elif draft.get("campaign_id"):
        return
    else:
        form = await request.form()
        wanted = str(form.get("for_hire", "")).strip() in ("1", "on", "true")
    if not wanted:
        return
    from aose.engine.retainers import flag_refusal
    reason = flag_refusal(spec)
    if reason:
        raise HTTPException(400, reason)
    spec.for_hire = True


@router.post("/{draft_id}/cancel")
async def post_cancel(request: Request, draft_id: str):
    try:
        draft = load_draft(draft_id, _drafts_dir(request))
    except FileNotFoundError:
        draft = {}
    delete_draft(draft_id, _drafts_dir(request))
    if draft.get("retainer") and draft.get("campaign_id"):
        return _redirect(f"/campaigns/{draft['campaign_id']}/retainers")
    return _redirect("/")
