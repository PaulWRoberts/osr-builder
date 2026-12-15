import json
import re
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from aose.engine.items import catalog_item
from aose.web.csrf import csrf_or_none
from aose.web.spa import page

from aose.characters import hiring, shares
from aose.engine.names import random_name
from aose.characters.storage import NOT_IN_VIEW_MESSAGE, NotInView, check_view
from aose.characters.storage import InvalidCharacterId, delete_character, list_character_ids, load_character, new_character_id, save_character
from aose.web.auth.workspace import current_uid
from aose.web.share_routes import gone
from aose.models import CharacterSpec
from aose.models.upgrade import upgrade_spec_dict
from aose.data.games import Games, UnknownGameError, mapping_game_id, pinned_spec
from aose.web.sites import CrossSiteRedirect, other_site_url
from aose.data.loader import GameData
from aose.web.game_context import (NO_GAME_MESSAGE, game_choices, game_data, request_games,
                                   unoffered_message)
from aose.engine import currency as _currency, death, dice, spells as spell_engine
from aose.sheet.companions_view import bond_catalogue
from aose.engine.currency import CurrencyError
from aose.engine.cults import active_cult
from aose.engine.equip import WieldError
from aose.engine.energy_drain import energy_drain as _energy_drain
from aose.engine.leveling import (
    grant_xp as _grant_xp,
    level_up as _level_up,
    roll_pending_hp as _roll_pending_hp,
    confirm_level_up as _confirm_level_up,
    cancel_pending_level_up as _cancel_pending_level_up,
)
from aose.engine.magic import effective_abilities, set_temp_ability_modifier as _set_temp_ability_modifier
from aose.engine.shop import REMOVE_MODES, sell_container as shop_sell_container
from aose.engine.proficiency import (
    allowed_weapon_ids,
    base_weapon_id,
    equip_gates,
    equipment_profiles,
    MAX_SPECIALISATIONS,
    gear_blocks_magic,
    gear_magic_refusal,
    specialisation_allowed,
    specialisation_in_force,
)
from aose.engine.feature_choices import ChoiceError, roll_choice, taken_options
from aose.engine.level_choices import (choice_group, choice_owners, proficiency_capacity,
                                       talent_capacities)
from aose.engine.proficiency import (
    resolve_weapon_choice, retainer_equip_gates, specialisable_weapons)
from aose.engine.features import kindred_bar, option_param, param_key
from aose.engine.skills import spend_point, spread_unspent
from aose.engine import spell_sources as spell_source_engine
from aose.engine.spell_sources import SpellSourceError
from aose.engine import valuables as valuables_engine
from aose.engine import states as state_engine
from aose.engine import grant_rolls as grant_roll_engine
from aose.engine.valuables import ValuableError
from aose.engine import possessions as possessions_engine
from aose.engine.possessions import PossessionError
from aose.engine import companions as companions_engine
from aose.engine.innate import (
    InnateError, is_magical, reset_innate, restore_innate, spend_innate,
)
from aose.models import Ability, Weapon
from aose.sheet.view import build_sheet
from aose.sheet.research_view import research_panel
from aose.web.print_render import render_print_sheet
from aose.web.portrait_routes import sheet_portrait_context

router = APIRouter()


# ---------------------------------------------------------------------------
# Carried-gp shims: bridge the old single-int gold API until all call sites
# are migrated to the CoinStack model.  Both helpers operate on the "carried"
# gp stack only — the shop-spendable balance.
# ---------------------------------------------------------------------------
from aose.models import CoinStack as _CoinStack
from aose.models.storage import StorageLocation as _SL
from pydantic import ValidationError as _ValidationError


def _loc(kind: str | None, id_: str | None) -> _SL:
    """Build a StorageLocation from form fields, mapping an invalid/empty kind to
    an HTTP 400 instead of letting Pydantic's ValidationError bubble up as a 500."""
    try:
        return _SL(kind=kind, id=id_)  # type: ignore[arg-type]
    except _ValidationError:
        raise HTTPException(400, f"invalid storage location {kind!r}")


def _get_gold(spec) -> int:
    """Return the count of carried gp (0 if none)."""
    for s in spec.coins:
        if s.denom == "gp" and s.location.kind == "carried":
            return s.count
    return 0


def _set_gold(spec, amount: int) -> None:
    """Replace (or create) the carried gp stack with ``amount``.
    Passing 0 removes the stack entirely."""
    carried = _SL(kind="carried")
    spec.coins = [s for s in spec.coins
                  if not (s.denom == "gp" and s.location == carried)]
    if amount > 0:
        spec.coins.append(_CoinStack(denom="gp", count=amount))



def _skills_allowed(policy, block) -> bool:
    """Whether a campaign's canonical rules allow new expertise points in a
    class's skills ``block``: every rule the block and its expertise need is on."""
    if block is None:
        return True
    rules = (block.requires_rule, block.expertise.requires_rule if block.expertise else None)
    return all(getattr(policy, rule, False) for rule in rules if rule)


def _campaign_assignments(request):
    """Owner-only assignment labels for the character index and sheet."""
    uid = current_uid(request)
    if uid is None:
        return {}
    from aose.campaigns.service import CampaignService
    CampaignService(request.app.state.database)
    with request.app.state.database.connect() as conn:
        rows = conn.execute(
            'SELECT ch.id AS character_id,a.id,a.campaign_id,a.peer_shared,c.name,c.ruleset AS campaign_ruleset,'
            'c.players_hire_own FROM assignments a '
            'JOIN characters ch ON ch.id=a.character_id JOIN campaigns c ON c.id=a.campaign_id '
            "WHERE ch.owner_uid=? AND c.status='active'", (uid,),
        ).fetchall()
    return {r['character_id']: dict(r) for r in rows}


def character_strict(request, character_id) -> bool:
    """Whether the character's active campaign is in Strict Mode, read live.

    Strict Mode is a referee's restriction on a campaign, not a rule the
    character carries: local (auth-off) mode and characters outside an active
    campaign are never strict."""
    if request.app.state.auth_config is None:
        return False
    database = getattr(request.app.state, "database", None)
    if database is None:
        return False
    from aose.campaigns.service import CampaignService
    return CampaignService(database).strict_for_character(character_id)


def character_grant_roll_modifier(request, character_id) -> int:
    """The referee's grant-roll modifier for the character's active campaign
    (A83): what a Strict Mode roll uses. 0 locally or outside a campaign."""
    if request.app.state.auth_config is None:
        return 0
    database = getattr(request.app.state, "database", None)
    if database is None:
        return 0
    from aose.campaigns.service import CampaignService
    return CampaignService(database).grant_roll_modifier_for_character(character_id)


def character_magic_shop_open(request, character_id) -> bool:
    """Whether the character's sheet shop may offer magic, read live.

    False only for a character in an active campaign whose GM keeps magic out
    of the players' shop; local mode and non-campaign characters get it all."""
    if request.app.state.auth_config is None:
        return True
    database = getattr(request.app.state, "database", None)
    if database is None:
        return True
    from aose.campaigns.service import CampaignService
    return not CampaignService(database).magic_shop_closed_for_character(character_id)


def character_in_campaign(request, character_id) -> bool:
    """Whether the character is in an active campaign, read live (False in
    local, auth-off mode): its new spells then wait for the referee."""
    if request.app.state.auth_config is None:
        return False
    database = getattr(request.app.state, "database", None)
    if database is None:
        return False
    from aose.campaigns.service import CampaignService
    return CampaignService(database).in_campaign_for_character(character_id)


def character_offered_retainer(request, character_id) -> bool:
    """Whether the character is a referee's retainer on offer (an NPC, not a
    player character): False in local mode."""
    if request.app.state.auth_config is None:
        return False
    database = getattr(request.app.state, "database", None)
    if database is None:
        return False
    from aose.campaigns.retainer_pool import RetainerPoolService
    return RetainerPoolService(database).offer_for_character(character_id) is not None


LOCAL_PLAYER = "Local player"


def sheet_identity(request, character_id, spec, owner_uid):
    """Player/Campaign header values; one source for the live sheet and print views."""
    player = LOCAL_PLAYER if owner_uid is None else ""
    found = None
    if owner_uid is not None:
        from aose.campaigns.service import CampaignService, campaign_identity
        from aose.web.auth.usernames import username_for
        db = request.app.state.database
        CampaignService(db)
        player = username_for(db, owner_uid) or ""
        with db.connect() as conn:
            found = campaign_identity(conn, character_id, current_uid(request))
    return {
        "assigned": found is not None,
        "player": player,
        "campaign": found["campaign"] if found else spec.campaign,
        "campaign_id": found["campaign_id"] if found else None,
        "is_referee": found["is_referee"] if found else False,
    }


def download_name(spec, character_id):
    """A header-safe download stem from the character's name (id if nothing survives)."""
    stem = re.sub(r"[^A-Za-z0-9_-]+", "-", spec.name or "")
    stem = re.sub(r"-{2,}", "-", stem)[:60].strip("-_")
    return stem or character_id


def _resolve_spec(request: Request, spec: CharacterSpec) -> tuple[CharacterSpec, GameData]:
    """``spec``'s game pack (404 when this site has none) and ``spec`` with
    that game's pins applied. The pack carries the character's own spells
    (``with_custom_spells``), so spell routes see them like any other."""
    from aose.engine.custom_spells import with_custom_spells
    try:
        data = game_data(request, spec)
    except UnknownGameError:
        url = other_site_url(request, spec.ruleset.game)
        if url is not None:
            raise CrossSiteRedirect(url)
        raise HTTPException(status_code=404, detail=NO_GAME_MESSAGE)
    return pinned_spec(spec, data), with_custom_spells(data, spec)


def spec_and_game(request: Request, character_id: str) -> tuple[CharacterSpec, GameData]:
    """Load the character and resolve its own game: the one way character
    routes get both. The spec comes back with its game's pins applied."""
    try:
        spec = load_character(character_id, request.state.characters_dir)
    except (FileNotFoundError, InvalidCharacterId):
        raise HTTPException(status_code=404, detail=f"Character '{character_id}' not found")
    return _resolve_spec(request, spec)


def _character_summaries(characters_dir: Path, games: Games, shared_ids=frozenset(),
                         site_only: bool = False):
    """One card per character. A card names its game (``game_label``) when the
    site offers more than one game, or when its game isn't the site's default
    (a stored Dolmenwood character on an OSE-only site)."""
    several_games = len(games.available_ids) > 1
    summaries = []
    for cid in list_character_ids(characters_dir):
        try:
            spec = load_character(cid, characters_dir)
        except NotInView as exc:
            # Kept on the list, so the player knows it's there, but not opened.
            summaries.append({"id": cid, "name": exc.name, "class_name": NOT_IN_VIEW_MESSAGE,
                              "race_name": "", "race_method": None, "shared": cid in shared_ids,
                              "for_hire": False, "employed_by": None, "unavailable": True})
            continue
        except Exception:
            continue
        summary = {"id": cid, "name": spec.name, "class_name": "", "race_name": "",
                   "race_method": spec.race_method, "shared": cid in shared_ids,
                   "for_hire": spec.for_hire,
                   "employed_by": spec.employment.employer_name if spec.employment else None}
        try:
            data = games.for_ruleset(spec.ruleset)
        except UnknownGameError:
            if site_only:  # another site's game: listed on that site
                continue
            summary["class_name"] = "Game not available on this site"
            summary["race_method"] = None
        else:
            summary["class_name"] = "/".join(
                data.classes[e.class_id].name for e in spec.classes if e.class_id in data.classes)
            race = data.races.get(spec.race_id)
            summary["race_name"] = race.name if race else ""
            if several_games or data.game.id != games.default_id:
                summary["game_label"] = data.game.name
        summaries.append(summary)
    summaries.sort(key=lambda s: (s["name"].casefold(), s["id"]))
    return summaries


# ── Index ──────────────────────────────────────────────────────────────────

@router.get("/", response_class=HTMLResponse)
async def index(request: Request):
    uid = current_uid(request)
    shared_ids = (
        shares.shared_character_ids(request.app.state.database, uid)
        if uid is not None
        else frozenset()
    )
    characters = _character_summaries(
        request.state.characters_dir, request_games(request), shared_ids,
        site_only=getattr(request.state, "site_game", None) is not None,
    )
    if uid is not None:
        # Retainers a referee has on offer live on the campaign's page.
        from aose.campaigns.retainer_pool import RetainerPoolService
        offered = RetainerPoolService(request.app.state.database).offered_character_ids(uid)
        characters = [c for c in characters if c["id"] not in offered]
    assignments = _campaign_assignments(request)
    for character in characters:
        character['campaign_assignment'] = assignments.get(character['id'])
    if uid is not None:
        from aose.web.csrf import csrf_token
        campaign_csrf = csrf_token(request)
    else:
        campaign_csrf = None
    context = {"characters": characters, "campaign_csrf": campaign_csrf}
    games = game_choices(request)
    if games is not None:
        context["games"] = games
    return page(request, "index", context)


# ── Character sheet ────────────────────────────────────────────────────────

@router.get("/character/{character_id}", response_class=HTMLResponse)
async def character_sheet(request: Request, character_id: str):
    # Anonymous requests reach this route only for a bare /character/<id> GET
    # (see the auth middleware) and never get an owner workspace.
    owner = getattr(request.state, "characters_dir", None)
    try:
        if owner is None:
            raise FileNotFoundError(character_id)
        spec = load_character(character_id, owner)
    except (FileNotFoundError, InvalidCharacterId):
        if request.app.state.auth_config is None:
            raise HTTPException(status_code=404, detail=f"Character '{character_id}' not found")
        return _shared_sheet(request, character_id, signed_in=owner is not None)
    spec, data = _resolve_spec(request, spec)
    strict = character_strict(request, character_id)
    sheet = build_sheet(spec, data, strict=strict,
                        grant_roll_modifier=(character_grant_roll_modifier(request, character_id)
                                             if strict else 0))
    campaign_assignment = _campaign_assignments(request).get(character_id)
    if campaign_assignment:
        from aose.models import RuleSet
        policy = RuleSet.model_validate_json(campaign_assignment['campaign_ruleset'])
        # Effective rules keep prior choices playable. New-choice pickers use
        # the GM's canonical policy; the repository (talents, proficiencies)
        # or the spend route (skill points, Ruling A54) independently enforces it.
        groups = {group.id: group for owner in choice_owners(spec, data)
                  for group in owner.feature_choices}
        sheet.level_choices = [cap for cap in sheet.level_choices
            if (cap.kind != 'proficiency' or policy.weapon_proficiency)
            and (cap.kind != 'talent' or not groups.get(cap.group_id)
                 or not groups[cap.group_id].requires_rule
                 or getattr(policy, groups[cap.group_id].requires_rule, False))
            and (cap.kind != 'skills' or _skills_allowed(policy, data.classes[cap.group_id].skills))]
        for group_id, options in sheet.talent_options.items():
            group = groups.get(group_id)
            if group is not None:
                allowed = {option.id for option in group.options
                           if not (option.excluded_when_rule and getattr(policy, option.excluded_when_rule, False))}
                sheet.talent_options[group_id] = [option for option in options if option['id'] in allowed]
        if not specialisation_in_force(policy):
            sheet.proficiency_can_specialise = False
        for block in sheet.spells:
            if not policy.cantrips:
                block.learnable = [spell for spell in block.learnable if spell.level != 0]
    uid = current_uid(request)
    shared = (
        shares.is_shared(request.app.state.database, uid, character_id)
        if uid is not None
        else False
    )
    from aose.engine import storage as _storage
    move_targets = _storage.move_targets(spec, data)
    from aose.engine import acquire as acquire_engine
    acquisition = acquire_engine.catalog(data, acquire_engine.sheet_context(
        spec, data, strict_shop=not character_magic_shop_open(request, character_id)))
    party_stash = None
    retainer_offer = None
    if uid is not None:
        from aose.campaigns.retainer_pool import RetainerPoolService
        retainer_offer = RetainerPoolService(
            request.app.state.database, data).offer_for_character(character_id)
        if retainer_offer is not None:
            # A retainer on offer is an NPC: it hires no retainers of its own.
            sheet.retainer_class_options = []
            sheet.retainer_race_options = []
    # Hireable characters (spec 2026-12-11-hireable-characters).
    if spec.for_hire:
        # A retainer for hire hires no retainers of its own.
        sheet.retainer_class_options = []
        sheet.retainer_race_options = []
    employment = None
    if spec.employment is not None:
        employment = spec.employment.model_dump(mode="json")
        employment["own"] = spec.employment.employer_id in set(
            list_character_ids(request.state.characters_dir))
    hire = {
        "for_hire": spec.for_hire,
        "employment": employment,
        "flag_refusal": (None if spec.for_hire or retainer_offer is not None
                         else _for_hire_refusal(request, character_id, spec)),
        "candidates": ([] if spec.for_hire or retainer_offer is not None
                       else _hire_candidates(request, character_id, spec, data)),
    }
    if uid is not None:
        from aose.campaigns.party_stash import PartyStashService
        from aose.sheet.view import party_stash_group
        stash_service = PartyStashService(request.app.state.database, data)
        party_campaign = stash_service.campaign_for(uid, character_id)
        if party_campaign is not None:
            contents, _ = stash_service.stash(party_campaign["campaign_id"])
            group, meta = party_stash_group(contents, data, ruleset=party_campaign["ruleset"])
            party_stash = {"group": group, "meta": meta, "campaign": party_campaign["name"],
                           "possessions": list(contents.other_possessions),
                           "campaign_id": party_campaign["campaign_id"]}
            from aose.campaigns.retainer_pool import RetainerPoolService
            party_stash["retainers_for_hire"] = RetainerPoolService(
                request.app.state.database, data).offered_count(party_campaign["campaign_id"])
            move_targets.append({"kind": "party", "id": None, "label": "Party stash"})
    # On-sheet dice (aose/web/roll_routes.py): in an active campaign the
    # player picks who sees a roll; outside one every roll is their own.
    roll_campaign = None
    if uid is not None:
        from aose.campaigns.rolls import RollLogService
        found = RollLogService(request.app.state.database).campaign_for(uid, character_id)
        if found is not None:
            roll_campaign = {"id": found["id"], "name": found["name"]}
    return page(
        request, "sheet", {
            "sheet": sheet,
            "character_id": character_id,
            "sharing_available": uid is not None,
            "shared": shared,
            "campaign_assignment": campaign_assignment,
            "identity": sheet_identity(request, character_id, spec, uid),
            "campaign_csrf": csrf_or_none(request),
            # Equipment partial context (sheet-side: no starting-gold reroll).
            # What the shop can spend: the coins on the person (loose and in
            # carried containers such as a belt pouch), in gp and per coin.
            "gold": sum(s.count * _currency.RATES[s.denom]
                        for s in _currency.on_person_coins(spec)) / _currency.RATES["gp"],
            "purse": _currency.purse(_currency.on_person_coins(spec)),
            "gold_locked": True,
            "acquisition": acquisition,
            "acquire_url": f"/character/{character_id}/acquire",
            # Full price back is the receipt's (acquire/return), not a card's.
            "remove_modes": ("drop", "sell"),
            "purse_label": "Carried",
            "shop_visit": [r.model_dump() for r in spec.shop_visit],
            "target_url_prefix": f"/character/{character_id}/equipment",
            "ammo_load_options": sheet.ammo_load_options,
            "ammo_url_prefix": f"/character/{character_id}",
            # Attack rolls spend ammo unless the player keeps the permissive
            # way; Strict Mode always tracks (aose/engine/ammo.py ``fire``).
            "ammo_tracking": {"tracked": sheet.strict_mode or not spec.ammo_untracked,
                              "strict": sheet.strict_mode},
            "show_gold_reroll": False,
            "coins": sheet.coins,
            "coins_url_prefix": f"/character/{character_id}",
            "move_targets": move_targets,
            "party_stash": party_stash,
            "roll_campaign": roll_campaign,
            "retainer_offer": retainer_offer,
            "hire": hire,
            # What a bonded companion may be chosen from (engine/bonds.py):
            # None unless a grant with an open choice has room.
            "bond_catalogue": None if retainer_offer is not None else bond_catalogue(spec, data),
            "inv_move_url": f"/character/{character_id}/inventory/move",
            # Magical research (3r): None for a character with no research,
            # and for a retainer on offer (an NPC).
            "research": None if retainer_offer is not None else research_panel(
                spec, data, in_campaign=character_in_campaign(request, character_id)),
            **sheet_portrait_context(spec, data),
        },
    )


def _shared_sheet(request: Request, character_id: str, *, signed_in: bool):
    """Read-only render of someone else's shared character, by its one address.

    Loads by id only through ``shares.load_shared``: no owner handle is built,
    and the print template has no form, link or script to act with.
    """
    spec = shares.load_shared(request.app.state.database, character_id)
    if spec is not None:
        check_view(spec, request_games(request))
    if spec is None:
        if not signed_in:
            return RedirectResponse("/login", status_code=303)
        return gone()
    spec, data = _resolve_spec(request, spec)
    sheet = build_sheet(spec, data,
                        strict=character_strict(request, character_id))
    identity = sheet_identity(request, character_id, spec,
                              shares.owner_uid(request.app.state.database, character_id))
    response = HTMLResponse(render_print_sheet(sheet, game=data.game, auto_print=False,
                                               shared_view=True, identity=identity))
    # A look via a public address, not something an intermediate cache or a
    # shared computer's browser should keep after the viewer leaves.
    response.headers["Cache-Control"] = "private, no-store"
    return response


# ── Delete character ───────────────────────────────────────────────────────

def _game_or_none(request: Request, spec: CharacterSpec):
    """``spec``'s game pack, or None when this site doesn't load it (a
    character of a switched-off game can still be deleted)."""
    try:
        return game_data(request, spec)
    except UnknownGameError:
        return None


@router.post("/character/{character_id}/delete")
async def character_delete(request: Request, character_id: str):
    try:
        storage = request.state.characters_dir
        try:
            spec = load_character(character_id, storage)
        except FileNotFoundError:
            spec = None
        if spec is not None and spec.retainers and spec.employment is None:
            # Retainers go home first (spec 2026-12-11-hireable-characters).
            hiring.dismiss_all(character_id, spec, storage, _game_or_none(request, spec),
                               database=request.app.state.database)
            save_character(character_id, spec, storage)
        delete_character(character_id, storage)
    except InvalidCharacterId:
        raise HTTPException(status_code=404, detail=f"Character '{character_id}' not found")
    return RedirectResponse("/", status_code=303)


# ── Print preview (browser print / Save as PDF) ────────────────────────────

@router.get("/character/{character_id}/print", response_class=HTMLResponse)
async def character_print(request: Request, character_id: str):
    """Return a standalone print-optimised HTML page.

    The page has ``onload="window.print()"`` so opening it in a browser
    immediately triggers the print dialog — choose *Save as PDF* there.
    """
    spec, data = spec_and_game(request, character_id)
    sheet = build_sheet(spec, data,
                        strict=character_strict(request, character_id))
    identity = sheet_identity(request, character_id, spec, current_uid(request))
    return HTMLResponse(content=render_print_sheet(sheet, game=data.game, auto_print=True,
                                                     identity=identity))


# ── Server-side PDF (WeasyPrint, needs GTK3 on Windows) ───────────────────

@router.get("/character/{character_id}/pdf")
async def character_pdf(request: Request, character_id: str):
    """Download a server-generated PDF via WeasyPrint.

    Requires GTK3 native libraries on Windows — see ``aose/web/pdf.py`` for
    installation instructions.  Falls back gracefully with a 503 if
    WeasyPrint is unavailable.
    """
    from aose.web.pdf import import_error, is_available, render_pdf

    spec, data = spec_and_game(request, character_id)

    if not is_available():
        raise HTTPException(
            status_code=503,
            detail=(
                "Server-side PDF is unavailable: WeasyPrint could not load GTK3 "
                f"native libraries ({import_error()}). "
                f"Use /character/{character_id}/print instead and choose "
                "'Save as PDF' in your browser's print dialog, OR install the "
                "GTK3 runtime from https://github.com/tschoonj/GTK-for-Windows-Runtime-Environment-Installer/releases"
            ),
        )

    sheet = build_sheet(spec, data,
                        strict=character_strict(request, character_id))
    identity = sheet_identity(request, character_id, spec, current_uid(request))
    pdf_bytes = render_pdf(render_print_sheet(sheet, game=data.game, auto_print=False,
                                              identity=identity))
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{download_name(spec, character_id)}.pdf"'},
    )


# ── Advancement: grant XP and level up ────────────────────────────────────

def _load_spec_or_404(request: Request, character_id: str):
    return spec_and_game(request, character_id)[0]


@router.post("/character/{character_id}/age")
async def sheet_age_set(request: Request, character_id: str, age: str = Form("")):
    """Set the current age (blank clears it). The lifespan is never edited."""
    spec = _load_spec_or_404(request, character_id)
    text = age.strip()
    if not text:
        spec.age = None
    else:
        try:
            value = int(text)
        except ValueError:
            raise HTTPException(400, "Age must be a whole number of years.")
        if not 1 <= value <= 9999:
            raise HTTPException(400, "Age must be between 1 and 9999.")
        spec.age = value
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Character export ───────────────────────────────────────────────────────

@router.get("/character/{character_id}/export")
async def character_export(request: Request, character_id: str):
    """Download character as JSON."""
    from aose.engine.identify import export_spec
    spec, data = spec_and_game(request, character_id)
    headers = {"Content-Disposition": f'attachment; filename="{download_name(spec, character_id)}.json"'}
    exported = export_spec(spec, data)
    if character_strict(request, character_id):
        exported.lifespan = None     # the referee's secret under Strict Mode
    return Response(
        content=json.dumps(exported.model_dump(mode="json"), indent=2),
        media_type="application/json",
        headers=headers,
    )


# ── Character import ──────────────────────────────────────────────────────

@router.post("/import")
async def character_import(request: Request, file: UploadFile = File(...)):
    """Upload and import a character from a JSON file."""
    raw = await file.read()
    try:
        loaded = json.loads(raw)
        if not isinstance(loaded, dict):
            raise ValueError("expected a JSON object")
        # Refuse a game this site cannot serve before anything else (and
        # before the request records a game). A game id outside GameId would
        # fail validation below, so the raw dict is checked first.
        game_id = mapping_game_id(loaded)
        if not isinstance(game_id, str) or not request_games(request).is_available(game_id):
            raise HTTPException(status_code=400, detail=NO_GAME_MESSAGE)
        # Exports from before the 2026 rules shape still import.
        spec = hiring.strip_links(CharacterSpec.model_validate(upgrade_spec_dict(loaded)))
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        # TypeError: an object whose old-shape fields have the wrong types
        # (the converter walks them before validation).
        raise HTTPException(status_code=400, detail=f"Invalid character file: {exc}")
    # Content the user's public view lacks is refused before its pins could
    # quietly drop it.
    check_view(spec, request_games(request))
    data = game_data(request, spec)
    spec = pinned_spec(spec, data)
    # A ruleset holding a value the pack doesn't offer (Dolmenwood has no
    # "no encumbrance") would play under rules the game lacks.
    unoffered = [v for rs in [spec.ruleset, *(r.spec.ruleset for r in spec.retainers)]
                 for v in data.optional_rules.unoffered_values(rs)]
    if unoffered:
        raise HTTPException(status_code=400,
                            detail=unoffered_message(data, list(dict.fromkeys(unoffered))))
    characters_dir = request.state.characters_dir
    cid = new_character_id()
    save_character(cid, spec, characters_dir)
    return RedirectResponse(url=f"/character/{cid}", status_code=303)


@router.post("/character/{character_id}/xp")
async def grant_xp(request: Request, character_id: str, amount: int = Form(...)):
    """Add or subtract XP.  Total XP is clamped at zero — leveling down is
    not modelled, so reducing XP below a class's threshold doesn't strip the
    level (the user can edit the JSON if they really need to)."""
    spec, data = spec_and_game(request, character_id)
    _grant_xp(spec, data, amount)
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/gold")
async def grant_gold(request: Request, character_id: str, amount: int = Form(...)):
    """Add or subtract gold.  Clamped at zero — negative balances aren't a
    thing in OSE, even if the GM claws back some treasure."""
    spec = _load_spec_or_404(request, character_id)
    _set_gold(spec, max(0, _get_gold(spec) + amount))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


def _require_coin_of(data: GameData, denom: str) -> None:
    """400 unless ``denom`` is one of the character's game's coins. Used where a
    coin is *made* (a positive add, a convert to it); removing or converting
    away a stray stack of a coin the game lacks is never refused."""
    if denom not in {d.id for d in data.game.currency}:
        raise HTTPException(
            400, f"{data.game.name} has no {denom!r} coin")


@router.post("/character/{character_id}/coins/add")
async def add_coins(request: Request, character_id: str):
    """Add coins of one denomination at a location, clamped at zero."""
    from aose.engine import storage as _storage
    spec, data = spec_and_game(request, character_id)
    form = await request.form()
    denom = form.get("denom", "")
    if denom not in _currency.RATES:
        raise HTTPException(400, f"unknown denomination {denom!r}")
    loc_kind = form.get("loc_kind", "carried") or "carried"
    loc_id = form.get("loc_id") or None
    try:
        count = int(form.get("count", 0))
    except (ValueError, TypeError):
        raise HTTPException(400, "count must be an integer")
    loc = _loc(loc_kind, loc_id)
    if count > 0 and not character_magic_shop_open(request, character_id):
        from aose.engine.acquire import STRICT_SHOP
        raise HTTPException(403, STRICT_SHOP)
    if count > 0:
        _require_coin_of(data, denom)   # making one; clearing a stray stack stays allowed
        try:
            _storage.add_coins(spec, denom, count, loc)
        except _storage.StorageError as e:
            raise HTTPException(400, str(e))
    elif count < 0:
        # Clamped removal: remove as many as available, never below 0
        try:
            _storage.drop_coins(spec, denom, -count, loc)
        except _storage.StorageError as e:
            raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/coins/convert")
async def convert_coins(request: Request, character_id: str):
    """Make change between two denominations at a specific location."""
    from aose.engine import storage as _storage
    spec, data = spec_and_game(request, character_id)
    form = await request.form()
    loc_kind = form.get("loc_kind", "carried") or "carried"
    loc_id = form.get("loc_id") or None
    frm = form.get("frm") or form.get("from_denom", "")
    to = form.get("to") or form.get("to_denom", "")
    if to in _currency.RATES:
        _require_coin_of(data, to)      # only *to* a coin the game lacks; *from* one clears a stray stack
    try:
        count = int(form.get("count", 0))
    except (ValueError, TypeError):
        raise HTTPException(400, "count must be an integer")
    loc = _loc(loc_kind, loc_id)
    try:
        _storage.convert_coins(spec, loc, frm, to, count)
    except (CurrencyError, _storage.StorageError) as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/inventory/use-as-container")
async def inventory_use_as_container(request: Request, character_id: str):
    """Promote a loose Container item in the inventory to a ContainerInstance."""
    from aose.engine import storage as _storage
    spec, data = spec_and_game(request, character_id)
    form = await request.form()
    owner = _loc(form.get("owner_kind", "carried"), form.get("owner_id") or None)
    try:
        _storage.use_as_container(spec, owner, form["item_id"], data)
    except (KeyError, _storage.StorageError) as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/inventory/move")
async def inventory_move(request: Request, character_id: str):
    """Single movement front door for every owned thing."""
    from aose.engine import storage as _storage
    form = await request.form()
    spec, data = spec_and_game(request, character_id)
    if "party" in (form.get("dest_kind"), form.get("src_kind")):
        return _party_move(request, character_id, form, data)
    category = form.get("category", "")
    ref_id = (form.get("item_id") or form.get("instance_id")
              or form.get("denom") or "")
    dest = _loc(form.get("dest_kind", "carried"), form.get("dest_id") or None)
    src = (_loc(form.get("src_kind"), form.get("src_id") or None)
           if form.get("src_kind") else None)
    raw = form.get("count")
    count = int(raw) if raw not in (None, "") else None
    try:
        _storage.move_thing(spec, category, ref_id, dest,
                            count=count, src=src,
                            data=data)
    except (KeyError, _storage.StorageError) as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


def _party_move(request: Request, character_id: str, form, data: GameData):
    """Deposit into (``dest_kind=party``) or withdraw from (``src_kind=party``)
    the character's campaign Party stash.  Only a hosted character in an active
    campaign has one; ``PartyStashService.move`` resolves which, re-reads both
    records under the request's write lock and saves them together."""
    from aose.campaigns.party_stash import PartyStashService
    from aose.campaigns.service import CampaignError
    from aose.engine.party_stash import TOP
    owner = request.state.characters_dir
    if current_uid(request) is None or not hasattr(owner, "uid"):
        raise HTTPException(400, "The party stash is only available in a campaign.")
    deposit = form.get("dest_kind") == "party"
    if deposit and form.get("src_kind") == "party":
        raise HTTPException(400, "That is already in the party stash.")
    category = form.get("category", "")
    ref_id = form.get("item_id") or form.get("instance_id") or form.get("denom") or ""
    raw = form.get("count")
    try:
        count = int(raw) if raw not in (None, "") else None
    except ValueError:
        raise HTTPException(400, "count must be an integer")
    if deposit:
        dest = None
        src = (_loc(form.get("src_kind"), form.get("src_id") or None)
               if category == "coin" and form.get("src_kind") else None)
    else:
        dest = _loc(form.get("dest_kind", "carried"), form.get("dest_id") or None)
        src_id = form.get("src_id") or None
        src = _SL(kind="container", id=src_id) if src_id else TOP
    try:
        PartyStashService(request.app.state.database, data).move(
            owner, character_id, deposit=deposit, category=category, ref_id=ref_id,
            dest=dest, src=src, count=count,
            text=form.get("text") if category == "possession" else None)
    except CampaignError as error:
        raise HTTPException(error.status, error.message)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


from aose.engine import inventory_actions as _ia


@router.post("/character/{character_id}/inventory/equip")
async def inventory_equip(request: Request, character_id: str,
                          category: str = Form(...), instance_id: str = Form(...),
                          slot: str | None = Form(None)):
    spec, data = spec_and_game(request, character_id)
    try:
        _ia.equip_thing(spec, category, instance_id, data=data, slot=slot,
                        **equip_gates(spec, data))
    except (ValueError, WieldError) as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/inventory/unequip")
async def inventory_unequip(request: Request, character_id: str,
                            category: str = Form(...), instance_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    try:
        _ia.unequip_thing(spec, category, instance_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/loadout/{n}/apply")
async def loadout_apply(request: Request, character_id: str, n: int):
    """Put weapon set ``n`` (1 = I, 2 = II) in hand, all or nothing."""
    from aose.engine import loadouts
    if n not in loadouts.SLOTS:
        raise HTTPException(404)
    spec, data = spec_and_game(request, character_id)
    try:
        loadouts.apply(spec, data, n)
    except ValueError as e:              # WieldError is a ValueError
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/loadout/{n}/save")
async def loadout_save(request: Request, character_id: str, n: int):
    """Record what is in hand now as weapon set ``n``."""
    from aose.engine import loadouts
    if n not in loadouts.SLOTS:
        raise HTTPException(404)
    spec = _load_spec_or_404(request, character_id)
    loadouts.save(spec, n)
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/inventory/sell")
async def inventory_sell(request: Request, character_id: str,
                         category: str = Form(...), instance_id: str = Form(...),
                         mode: str = Form(...), count: int | None = Form(None)):
    _no_sheet_refund(mode)
    spec, data = spec_and_game(request, character_id)
    try:
        _ia.sell_thing(spec, category, instance_id, mode, data, count=count)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/inventory/consume")
async def inventory_consume(request: Request, character_id: str,
                            category: str = Form("item"),
                            instance_id: str = Form(...),
                            count: int = Form(1)):
    """Remove ``count`` units (default one) of a stacking item (torch, ration,
    arrow, a power cell's charges)."""
    from aose.engine import storage as _storage
    spec, data = spec_and_game(request, character_id)
    try:
        _storage.consume_item(spec, instance_id, count, data=data)
    except _storage.StorageError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/inventory/charge")
async def inventory_charge(request: Request, character_id: str,
                           category: str = Form(...), instance_id: str = Form(...),
                           op: str = Form("use")):
    spec = _load_spec_or_404(request, character_id)
    try:
        if op == "reset":
            _ia.reset_charges_thing(spec, category, instance_id)
        else:
            _ia.use_charge_thing(spec, category, instance_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/inventory/note")
async def inventory_note(request: Request, character_id: str,
                         category: str = Form(...), instance_id: str = Form(...),
                         note: str = Form("")):
    spec = _load_spec_or_404(request, character_id)
    try:
        _ia.set_note_thing(spec, category, instance_id, note)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/carrying-treasure")
async def set_carrying_treasure(request: Request, character_id: str,
                                value: str = Form(...)):
    """Flip the basic-encumbrance carrying-treasure toggle."""
    spec = _load_spec_or_404(request, character_id)
    spec.carrying_treasure = value.lower() in ("true", "1", "on", "yes")
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/equipment/tailored")
async def set_armor_tailored(request: Request, character_id: str,
                             value: str = Form(...)):
    """Flip whether the equipped tailorable body armour is fitted to the wearer."""
    spec = _load_spec_or_404(request, character_id)
    armor_inst = next((i for i in spec.items if i.equip == "armor"), None)
    if armor_inst is not None:
        armor_inst.tailored = value.lower() in ("true", "1", "on", "yes")
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/hp/damage")
@router.post("/character/{character_id}/retainer/{retainer_id}/hp/damage")
async def hp_damage(request: Request, character_id: str, retainer_id: str | None = None,
                    amount: int = Form(...), subdual: bool = Form(False)):
    """Real damage, or with ``subdual`` a hit tallied apart (Subduing, PB p241)."""
    spec, data = spec_and_game(request, character_id)
    try:
        (death.take_subdual if subdual else death.take_damage)(
            _caster(spec, retainer_id), data, amount)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/hp/subdual/clear")
@router.post("/character/{character_id}/retainer/{retainer_id}/hp/subdual/clear")
async def hp_subdual_clear(request: Request, character_id: str, retainer_id: str | None = None):
    spec = _load_spec_or_404(request, character_id)
    death.clear_subdual(_caster(spec, retainer_id))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/hp/subdual/recover")
@router.post("/character/{character_id}/retainer/{retainer_id}/hp/subdual/recover")
async def hp_subdual_recover(request: Request, character_id: str, retainer_id: str | None = None,
                             hours: int = Form(...)):
    """Hours of rest recover non-lethal damage at the game's rate (DPB p168)."""
    spec, data = spec_and_game(request, character_id)
    try:
        death.recover_subdual(_caster(spec, retainer_id), data, hours)
    except death.DeathError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/hp/heal")
@router.post("/character/{character_id}/retainer/{retainer_id}/hp/heal")
async def hp_heal(request: Request, character_id: str, retainer_id: str | None = None,
                  amount: int = Form(...), magical: bool = Form(False)):
    spec, data = spec_and_game(request, character_id)
    try:
        death.heal(_caster(spec, retainer_id), data, amount, magical=magical)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/hp/set")
async def hp_set(request: Request, character_id: str, value: int = Form(...)):
    spec, data = spec_and_game(request, character_id)
    try:
        death.set_hp(spec, data, value)
    except death.DeathError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Death (aose/engine/death.py): death's door, Undo, Resurrect, bed rest ──
# Each answers for the PC and, under _RET, for one of their retainers.

# Retainer twin of a sheet route: the same action on that retainer's own spec
# (embedded in the PC's), saved with the PC and redirected to the PC's sheet.
_RET = "/character/{character_id}/retainer/{retainer_id}"


def _death_op(request: Request, character_id: str, retainer_id: str | None, op):
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    try:
        op(who, data)
    except death.DeathError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/death/next-round")
@router.post(_RET + "/death/next-round")
async def death_next_round(request: Request, character_id: str, retainer_id: str | None = None):
    return _death_op(request, character_id, retainer_id, death.next_round)


@router.post("/character/{character_id}/death/bind")
@router.post(_RET + "/death/bind")
async def death_bind(request: Request, character_id: str, retainer_id: str | None = None):
    return _death_op(request, character_id, retainer_id, death.bind_wounds)


@router.post("/character/{character_id}/death/undo")
@router.post(_RET + "/death/undo")
async def death_undo(request: Request, character_id: str, retainer_id: str | None = None):
    """Undo a death entered by mistake. In a Strict Mode campaign only the
    referee may (through the campaign health action)."""
    if character_strict(request, character_id):
        raise HTTPException(400, "Ask your referee to undo this death")
    return _death_op(request, character_id, retainer_id, death.undo_death)


@router.post("/character/{character_id}/death/resurrect")
@router.post(_RET + "/death/resurrect")
async def death_resurrect(request: Request, character_id: str, retainer_id: str | None = None):
    return _death_op(request, character_id, retainer_id, death.resurrect)


@router.post("/character/{character_id}/death/bed-rest")
@router.post(_RET + "/death/bed-rest")
async def death_bed_rest(request: Request, character_id: str, retainer_id: str | None = None):
    return _death_op(request, character_id, retainer_id, death.finish_bed_rest)


@router.post("/character/{character_id}/abilities/temp-modifier")
async def abilities_temp_modifier(request: Request, character_id: str,
                                  ability: str = Form(...), value: int = Form(...)):
    """Set (or clear, when value is 0) a temporary modifier on one ability.
    Replaces any prior modifier for that ability; never touches the real score."""
    from aose.models import Ability
    spec = _load_spec_or_404(request, character_id)
    try:
        ab = Ability(ability)
    except ValueError:
        raise HTTPException(400, f"Unknown ability {ability!r}")
    spec.temp_ability_modifiers = _set_temp_ability_modifier(
        spec.temp_ability_modifiers, ab, value,
    )
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/level-up/{class_id}")
async def level_up_class(request: Request, character_id: str, class_id: str):
    """Advance one class by a single level, rolling its hit die for the
    new HP.  Returns 400 if the character can't level (cap reached or XP
    short of the next threshold)."""
    spec, data = spec_and_game(request, character_id)
    try:
        _level_up(spec, data, class_id,
                  strict=character_strict(request, character_id))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/proficiency/add")
async def add_proficiency(request: Request, character_id: str,
                          weapon_id: str = Form(...),
                          specialise: bool = Form(False)):
    spec, data = spec_and_game(request, character_id)
    cap = proficiency_capacity(spec, data)
    if cap is None or cap.remaining <= 0:
        raise HTTPException(400, "No weapon-proficiency slots remaining.")
    classes = equipment_profiles(spec, data)
    allowed = allowed_weapon_ids(classes, data, spec.ruleset, bar=kindred_bar(spec, data))
    item = data.items.get(weapon_id)
    if not isinstance(item, Weapon) or base_weapon_id(item) != weapon_id:
        raise HTTPException(400, "Pick a base weapon type.")
    if not allowed.allows(item):
        raise HTTPException(400, allowed.bar.reason(item) or "Weapon not allowed for this class.")
    if not rule_allows(item, spec.ruleset):
        raise HTTPException(400, "That weapon is not in play under this character's rules.")
    if specialise:
        if not specialisation_allowed(classes, spec.ruleset):
            raise HTTPException(400, "This character cannot specialise.")
        if (weapon_id not in spec.weapon_specialisations
                and len(spec.weapon_specialisations) >= MAX_SPECIALISATIONS):
            raise HTTPException(400, "A character may specialise in only one weapon.")
        if cap.remaining < 2 and weapon_id not in spec.weapon_proficiencies:
            raise HTTPException(400, "Specialising a new weapon needs 2 slots.")
    if weapon_id not in spec.weapon_proficiencies:
        spec.weapon_proficiencies.append(weapon_id)
    if specialise and weapon_id not in spec.weapon_specialisations:
        spec.weapon_specialisations.append(weapon_id)
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/talent/add")
@router.post(_RET + "/talent/add")
async def add_talent(request: Request, character_id: str, retainer_id: str | None = None,
                     group_id: str = Form(...), option_id: str = Form(...),
                     param: str = Form("")):
    """Pick a talent (or any option) in a group with picks left; the retainer
    twin picks for that retainer (the employer chooses for a hireling)."""
    pc, data = spec_and_game(request, character_id)
    spec = _caster(pc, retainer_id)
    caps = {c.group_id: c for c in talent_capacities(spec, data)}
    cap = caps.get(group_id)
    if cap is None or cap.remaining <= 0:
        raise HTTPException(400, "No talent selections remaining.")
    group = choice_group(spec, data, group_id)
    if group is None:
        raise HTTPException(400, "Unknown talent group.")
    # Strict Mode locks a rolled table to the dice, as the wizard does.
    if group.roll_dice and character_strict(request, character_id):
        raise HTTPException(400, f"Roll for {group.name} (Strict Mode).")
    opt = next((o for o in group.options if o.id == option_id), None)
    if opt is None:
        raise HTTPException(400, "Unknown talent.")
    if opt.excluded_when_rule and getattr(spec.ruleset, opt.excluded_when_rule, False):
        raise HTTPException(400, "That talent is unavailable under the current rules.")
    chosen = list(spec.feature_choices.get(group_id, []))
    # A repeatable talent (DW p64) may be taken again, each time for a
    # different foe or weapon; its n-th text param is keyed "{id}#{n}".
    n = chosen.count(option_id) + 1
    if n > 1 and not opt.repeatable:
        raise HTTPException(400, "Talent already taken.")
    # A shared table is drawn without repeats across kindred and class.
    if option_id in taken_options(group, choice_owners(spec, data), spec.feature_choices):
        raise HTTPException(400, f"{opt.name} is already known.")
    raw = (param or "").strip()
    if opt.param is not None and not raw:
        raise HTTPException(400, f"{opt.name}: choose {opt.param.label}.")
    if opt.param is not None and opt.param.kind == "weapon":
        # An id or a name, in any case, as the base weapon it names: a pick
        # that names no weapon (or one already specialised) would spend the
        # talent on nothing.
        raw = resolve_weapon_choice(raw, data) or ""
        if raw not in {w["id"] for w in specialisable_weapons(spec, data)}:
            if raw in spec.weapon_specialisations:
                raise HTTPException(400, f"{opt.name}: already taken for that weapon.")
            raise HTTPException(400, f"{opt.name}: choose a weapon.")
    elif opt.repeatable and opt.param is not None:
        earlier = {(option_param(spec, option_id, k) or "").casefold() for k in range(1, n)}
        if raw.casefold() in earlier:
            raise HTTPException(400, f"{opt.name}: already taken for {raw}.")
    chosen.append(option_id)
    spec.feature_choices[group_id] = chosen
    if opt.param is not None:
        if opt.param.kind == "weapon":
            spec.weapon_specialisations.append(raw)
        else:
            spec.choice_params[param_key(option_id, n)] = raw
    save_character(character_id, pc, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/talent/roll")
@router.post(_RET + "/talent/roll")
async def roll_talent(request: Request, character_id: str, retainer_id: str | None = None,
                      group_id: str = Form(...)):
    """Roll one more option of a level-up group with a roll table (glamours,
    runes): off the table go the options already chosen from it, by this
    group or another sharing its table."""
    pc, data = spec_and_game(request, character_id)
    spec = _caster(pc, retainer_id)
    cap = next((c for c in talent_capacities(spec, data) if c.group_id == group_id), None)
    if cap is None or cap.remaining <= 0:
        raise HTTPException(400, "No talent selections remaining.")
    group = choice_group(spec, data, group_id)
    if group is None or not group.roll_dice:
        raise HTTPException(400, "Unknown talent group.")
    taken = taken_options(group, choice_owners(spec, data), spec.feature_choices)
    try:
        with dice.labelled(group.name):
            rolled = roll_choice(group, pick=1, taken=taken)
    except ChoiceError as e:
        raise HTTPException(400, str(e))
    spec.feature_choices[group_id] = [*spec.feature_choices.get(group_id, []), *rolled]
    save_character(character_id, pc, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/grant-roll")
@router.post(_RET + "/grant-roll")
async def post_grant_roll(request: Request, character_id: str, retainer_id: str | None = None,
                          roll_id: str = Form(...), modifier: int = Form(0)):
    """Make the lowest pending Level's grant roll (a rune granted, perhaps),
    with the referee's modifier (-2 to +2). The result's pick, if any, shows up
    as one more to choose in its group. Under Strict Mode the referee sets the
    modifier (DPB p92): the player posts 0 and the roll uses the one stored on
    the campaign assignment (A83); a retainer's roll is at 0."""
    if character_strict(request, character_id):
        if modifier:
            raise HTTPException(400, "The referee sets the modifier (Strict Mode).")
        if retainer_id is None:
            modifier = character_grant_roll_modifier(request, character_id)
    pc, data = spec_and_game(request, character_id)
    spec = _caster(pc, retainer_id)
    gr = next((r for e in spec.classes if (cls := data.classes.get(e.class_id))
               for r in cls.grant_rolls if r.id == roll_id), None)
    try:
        with dice.labelled(gr.name if gr else roll_id):
            grant_roll_engine.roll_grant(spec, data, roll_id, modifier=modifier)
    except grant_roll_engine.GrantRollError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, pc, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/skills/spend")
async def spend_skill_point(request: Request, character_id: str,
                            class_id: str = Form(...), skill_id: str = Form(...)):
    """Put one of a class's expertise points into a skill. 400, storing
    nothing, when the class has no points left, the skill is unknown, or the
    skill is already at its best (a stale or forged POST), or the character's
    campaign has the class's skill rules off (Ruling A54: the GM's policy
    freezes new points, as it does talents and proficiencies)."""
    spec, data = spec_and_game(request, character_id)
    assignment = _campaign_assignments(request).get(character_id)
    cls = data.classes.get(class_id)
    if assignment and cls is not None:
        from aose.models import RuleSet
        policy = RuleSet.model_validate_json(assignment['campaign_ruleset'])
        if not _skills_allowed(policy, cls.skills):
            raise HTTPException(status_code=400,
                                detail="The campaign's rules don't allow new skill points.")
    try:
        spend_point(spec, data, class_id, skill_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/level-up/{class_id}/roll")
async def level_up_roll(request: Request, character_id: str, class_id: str):
    """Roll the new level's hit die into ``spec.pending_level_up[class_id]``
    without advancing the class.  400 if the roll is rejected (XP short, at
    max, at/beyond name level, or Strict-Mode lock)."""
    spec, data = spec_and_game(request, character_id)
    try:
        with dice.labelled("Hit points"):
            _roll_pending_hp(spec, data, class_id,
                             strict=character_strict(request, character_id))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}#modal-levelup-{class_id}", status_code=303)


@router.post("/character/{character_id}/level-up/{class_id}/confirm")
async def level_up_confirm(request: Request, character_id: str, class_id: str):
    """Commit a pending level-up: apply the pending HP roll (sub-name-level)
    or just bump the level (at/beyond name level)."""
    spec, data = spec_and_game(request, character_id)
    try:
        _confirm_level_up(spec, data, class_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/level-up/{class_id}/cancel")
async def level_up_cancel(request: Request, character_id: str, class_id: str):
    """Idempotently clear any pending HP roll for this class. Under Strict
    Mode a rolled hit die is locked: 400, so roll → cancel → roll can't re-roll."""
    spec = _load_spec_or_404(request, character_id)
    try:
        _cancel_pending_level_up(spec, class_id,
                                 strict=character_strict(request, character_id))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Training (optional rule, PB p91) ────────────────────────────────────────

def _training_op(request: Request, character_id: str, op) -> RedirectResponse:
    from aose.engine.training import TrainingError
    spec, data = spec_and_game(request, character_id)
    try:
        op(spec, data)
    except TrainingError as e:
        raise HTTPException(status_code=400, detail=str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


def _no_strict_training(request: Request, character_id: str, what: str) -> None:
    if character_strict(request, character_id):
        raise HTTPException(status_code=400,
                            detail=f"Strict Mode: only the referee can {what}.")


@router.post("/character/{character_id}/training/{class_id}/start")
async def training_start(request: Request, character_id: str, class_id: str,
                         method: str = Form("mentor"), mentor_name: str = Form(""),
                         weeks: str = Form("")):
    """Start training a class that has the XP for its next level. ``weeks``
    blank rolls 1d4; a chosen number is refused under Strict Mode (the
    referee sets the time from the campaign page)."""
    from aose.engine import training
    if method not in ("mentor", "alone"):
        raise HTTPException(status_code=400, detail="Train with a mentor or alone.")
    chosen = None
    if weeks.strip():
        _no_strict_training(request, character_id, "set the training time")
        try:
            chosen = int(weeks)
        except ValueError:
            raise HTTPException(status_code=400, detail="Weeks must be a number.")

    def op(spec, data):
        training.start_training(spec, data, class_id, mentor=method == "mentor",
                                mentor_name=mentor_name, weeks=chosen)
    return _training_op(request, character_id, op)


@router.post("/character/{character_id}/training/{class_id}/week")
async def training_week(request: Request, character_id: str, class_id: str):
    """Train one week, paying it from carried coins."""
    from aose.engine import training
    return _training_op(request, character_id,
                        lambda spec, data: training.train_week(spec, data, class_id))


@router.post("/character/{character_id}/training/{class_id}/weeks")
async def training_weeks(request: Request, character_id: str, class_id: str,
                         weeks: int = Form(...)):
    """Change the base training time (the referee's call; referee-only under
    Strict Mode, where it lives on the campaign page)."""
    from aose.engine import training
    _no_strict_training(request, character_id, "change the training time")
    return _training_op(request, character_id,
                        lambda spec, data: training.set_weeks(spec, data, class_id, weeks))


@router.post("/character/{character_id}/training/{class_id}/abandon")
async def training_abandon(request: Request, character_id: str, class_id: str):
    """Give up training (gold already paid is spent). Refused under Strict Mode."""
    from aose.engine import training
    _no_strict_training(request, character_id, "cancel training")
    return _training_op(request, character_id,
                        lambda spec, data: training.abandon_training(spec, data, class_id))


@router.post("/character/{character_id}/energy-drain")
async def energy_drain_route(request: Request, character_id: str,
                             levels: int = Form(...),
                             xp_mode: str = Form("new_min")):
    """Permanently drain experience levels LIFO (GM action). Removes the
    matching Hit Dice and now-inaccessible spells, resets XP per ``xp_mode``,
    and kills the character if the loss would drop them below level 1.
    Returns 400 on invalid input (levels < 1, unknown xp_mode, or midpoint
    with more than one level)."""
    spec, data = spec_and_game(request, character_id)
    try:
        _energy_drain(spec, data, levels, xp_mode)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Equipment management on the live sheet ────────────────────────────────

@router.post("/character/{character_id}/acquire")
async def sheet_acquire(request: Request, character_id: str,
                        line: str = Form(...), mode: str = Form("add")):
    """Take on one acquisition line: bought with carried coins or added free."""
    from pydantic import ValidationError
    from aose.engine import acquire as acquire_engine
    from aose.models.acquisition import AcquisitionLine
    spec, data = spec_and_game(request, character_id)
    try:
        parsed = AcquisitionLine.model_validate_json(line)
    except ValidationError as e:
        raise HTTPException(400, "; ".join(err["msg"] for err in e.errors()) or "Invalid line")
    try:
        context = acquire_engine.sheet_context(
            spec, data, strict_shop=not character_magic_shop_open(request, character_id))
        acquire_engine.validate(parsed, data, context, mode)
        if mode == "buy":
            # On this visit's receipt, returnable at full price until Done.
            spec.shop_visit.append(acquire_engine.buy_with_receipt(
                spec, parsed, data, context.ruleset, from_containers=True))
        else:
            acquire_engine.apply(spec, parsed, data)
    except acquire_engine.AcquisitionDisabled as e:
        raise HTTPException(403, str(e))
    except (acquire_engine.AcquisitionError, ValueError) as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/acquire/return")
async def sheet_acquire_return(request: Request, character_id: str, line_id: str = Form(...)):
    """Return one purchase on this visit's receipt, at full price."""
    from aose.engine import acquire as acquire_engine
    spec, data = spec_and_game(request, character_id)
    receipt = next((r for r in spec.shop_visit if r.id == line_id), None)
    if receipt is None:
        raise HTTPException(400, "That purchase is no longer on the receipt.")
    try:
        acquire_engine.return_purchase(spec, receipt, data)
    except (acquire_engine.AcquisitionError, ValueError) as e:
        raise HTTPException(400, str(e))
    spec.shop_visit = [r for r in spec.shop_visit if r.id != line_id]
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/acquire/done")
async def sheet_acquire_done(request: Request, character_id: str):
    """End the shop visit: what was bought stays, and leaves from its own card
    from now on (Sell or Drop)."""
    spec, _ = spec_and_game(request, character_id)
    if spec.shop_visit:
        spec.shop_visit = []
        save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


def _no_sheet_refund(mode: str) -> None:
    """Full price back is for this visit's receipt only; on the sheet an item
    leaves by Sell (half price) or Drop."""
    if mode == "refund":
        raise HTTPException(400, "Return a purchase from the shop's receipt while the shop is "
                                 "open; after that, sell it or drop it.")


@router.post("/character/{character_id}/equipment/remove-container")
async def equipment_remove_container(request: Request, character_id: str,
                                     instance_id: str = Form(...),
                                     mode: str = Form(...)):
    _no_sheet_refund(mode)
    spec, data = spec_and_game(request, character_id)
    try:
        shop_sell_container(spec, instance_id, mode, data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Spell management on the live sheet ─────────────────────────────────────

def _find_class_entry(spec, class_id: str) -> int:
    for i, e in enumerate(spec.classes):
        if e.class_id == class_id:
            return i
    raise HTTPException(400, f"Character has no class {class_id!r}")


# Each spell / power / innate / spell-source route below also answers under
# /character/{id}/retainer/{rid}/…: the same action on that retainer's own spec
# (embedded in the PC's), saved with the PC and redirected to the PC's sheet.
# (_RET is defined with the death routes above.)


def _require_able(who, data) -> None:
    """Down (dying or dead) or weakened characters can't cast spells or use
    powers and class abilities (PB p224)."""
    if death.is_down(who, data):
        raise HTTPException(400, "A character who is down can't do that")
    if who.weakened:
        raise HTTPException(400, "Weakened: can't cast spells or use abilities")


def _require_magic_allowed(who, data) -> None:
    """Disallowed armour or a disallowed shield worn: no spell casting and no
    capability of a magical nature (DPB p119)."""
    if gear_blocks_magic(who, data):
        raise HTTPException(400, gear_magic_refusal(data))


def _caster(spec, retainer_id: str | None):
    """The spec a spell action acts on: the PC's, or one of their retainers'."""
    if retainer_id is None:
        return spec
    for r in spec.retainers:
        if r.id == retainer_id:
            return r.spec
    raise HTTPException(404, "No such retainer")


@router.post("/character/{character_id}/inventory/condition")
@router.post(_RET + "/inventory/condition")
async def inventory_condition(request: Request, character_id: str,
                              retainer_id: str | None = None,
                              instance_id: str = Form(...), op: str = Form(...)):
    """Damage a weaker-material weapon one step, or pay to repair it.  An owner
    action on the PC's or a retainer's own gear; creates no campaign facts."""
    from aose.engine import items as _items
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    try:
        if op == "damage":
            _items.damage_weapon(who, instance_id, data)
        elif op == "repair":
            _items.repair_weapon(who, instance_id, data, who.ruleset)
        else:
            raise ValueError(f"Unknown condition op {op!r}")
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/spells/learn")
@router.post(_RET + "/spells/learn")
async def sheet_spell_learn(request: Request, character_id: str, retainer_id: str | None = None,
                            class_id: str = Form(...), spell_id: str = Form(...),
                            book: str = Form(""), book_name: str = Form(""),
                            language: str = Form("")):
    """Learn a spell freely: OSE's "Learn a spell", Dolmenwood's Mentor. Where
    the game caps its spell books, the spell is also written into ``book`` (a
    to-hand book with room, or "new": an on-person blank book that becomes a
    book named ``book_name`` in ``language``), checked before anything changes
    (A74, DPB p78)."""
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    idx = _find_class_entry(who, class_id)
    cls = data.classes[class_id]
    try:
        target = (spell_source_engine.book_target(who, data, book, spell_id, language=language)
                  if spell_source_engine.learning_writes_book(cls, data, who.ruleset) else None)
        who.classes[idx] = spell_engine.learn(
            who.classes[idx], cls, data, who.ruleset, spell_id,
            int_score=int(effective_abilities(who, data)[Ability.INT]),
        )
        if target is not None:
            spell_source_engine.write_into_book(who, data, spell_id, target,
                                                name=book_name, language=language)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/spells/forget")
@router.post(_RET + "/spells/forget")
async def sheet_spell_forget(request: Request, character_id: str, retainer_id: str | None = None,
                             class_id: str = Form(...), spell_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    if character_strict(request, character_id):
        raise HTTPException(400, "Spells can't be removed from a spell book (Strict Mode)")
    who = _caster(spec, retainer_id)
    idx = _find_class_entry(who, class_id)
    try:
        who.classes[idx] = spell_engine.forget(who.classes[idx], spell_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/spells/assign")
@router.post(_RET + "/spells/assign")
async def sheet_spell_assign(request: Request, character_id: str, retainer_id: str | None = None,
                             class_id: str = Form(...), level: int = Form(...),
                             spell_id: str = Form(...), reversed: str = Form("false")):
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    idx = _find_class_entry(who, class_id)
    rev = reversed.lower() in ("true", "1", "on", "yes")
    try:
        who.classes[idx] = spell_engine.assign_slot(
            who.classes[idx], data.classes[class_id], data, level, spell_id, rev,
            ruleset=who.ruleset, cult=active_cult(who, data),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/spells/cast")
@router.post(_RET + "/spells/cast")
async def sheet_spell_cast(request: Request, character_id: str, retainer_id: str | None = None,
                           class_id: str = Form(...), slot_index: int = Form(...)):
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    _require_able(who, data)
    _require_magic_allowed(who, data)
    idx = _find_class_entry(who, class_id)
    try:
        who.classes[idx] = spell_engine.cast_slot(who.classes[idx], slot_index)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/spells/restore")
@router.post(_RET + "/spells/restore")
async def sheet_spell_restore(request: Request, character_id: str, retainer_id: str | None = None,
                              class_id: str = Form(...), slot_index: int = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    who = _caster(spec, retainer_id)
    idx = _find_class_entry(who, class_id)
    try:
        who.classes[idx] = spell_engine.restore_slot(who.classes[idx], slot_index)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/spells/clear")
@router.post(_RET + "/spells/clear")
async def sheet_spell_clear(request: Request, character_id: str, retainer_id: str | None = None,
                            class_id: str = Form(...), slot_index: int = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    who = _caster(spec, retainer_id)
    idx = _find_class_entry(who, class_id)
    try:
        who.classes[idx] = spell_engine.clear_slot(who.classes[idx], slot_index)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Mental powers on the live sheet ────────────────────────────────────────

@router.post("/character/{character_id}/powers/learn")
@router.post(_RET + "/powers/learn")
async def sheet_power_learn(request: Request, character_id: str, retainer_id: str | None = None,
                            class_id: str = Form(...), power_id: str = Form(...)):
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    idx = _find_class_entry(who, class_id)
    try:
        who.classes[idx] = spell_engine.learn(
            who.classes[idx], data.classes[class_id], data, who.ruleset, power_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/powers/forget")
@router.post(_RET + "/powers/forget")
async def sheet_power_forget(request: Request, character_id: str, retainer_id: str | None = None,
                             class_id: str = Form(...), power_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    who = _caster(spec, retainer_id)
    idx = _find_class_entry(who, class_id)
    try:
        who.classes[idx] = spell_engine.forget(who.classes[idx], power_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


def _power_pool_op(request: Request, character_id: str, retainer_id, class_id: str, op,
                   needs_able: bool = False):
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    if needs_able:
        _require_able(who, data)
    idx = _find_class_entry(who, class_id)
    try:
        who.classes[idx] = op(who.classes[idx])
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/powers/spend")
@router.post(_RET + "/powers/spend")
async def sheet_power_spend(request: Request, character_id: str, retainer_id: str | None = None,
                            class_id: str = Form(...)):
    return _power_pool_op(request, character_id, retainer_id, class_id, spell_engine.spend_power,
                          needs_able=True)


@router.post("/character/{character_id}/powers/restore")
@router.post(_RET + "/powers/restore")
async def sheet_power_restore(request: Request, character_id: str, retainer_id: str | None = None,
                              class_id: str = Form(...)):
    return _power_pool_op(request, character_id, retainer_id, class_id, spell_engine.restore_power)


@router.post("/character/{character_id}/powers/reset")
@router.post(_RET + "/powers/reset")
async def sheet_power_reset(request: Request, character_id: str, retainer_id: str | None = None,
                            class_id: str = Form(...)):
    return _power_pool_op(request, character_id, retainer_id, class_id, spell_engine.reset_powers)


# ── Innate daily-use abilities ─────────────────────────────────────────────

@router.post("/character/{character_id}/innate/spend")
@router.post(_RET + "/innate/spend")
async def sheet_innate_spend(request: Request, character_id: str, retainer_id: str | None = None,
                             ability_id: str = Form(...)):
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    _require_able(who, data)
    if is_magical(who, data, ability_id):
        _require_magic_allowed(who, data)
    try:
        who.innate_uses = spend_innate(who, ability_id, data).innate_uses
    except InnateError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/innate/restore")
@router.post(_RET + "/innate/restore")
async def sheet_innate_restore(request: Request, character_id: str, retainer_id: str | None = None,
                               ability_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    who = _caster(spec, retainer_id)
    who.innate_uses = restore_innate(who, ability_id).innate_uses
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/innate/reset")
@router.post(_RET + "/innate/reset")
async def sheet_innate_reset(request: Request, character_id: str, retainer_id: str | None = None):
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    who.innate_uses = reset_innate(who, data).innate_uses
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Switchable feature states (drunk, mounted, in bright light) ────────────

@router.post("/character/{character_id}/state")
@router.post(_RET + "/state")
async def sheet_state(request: Request, character_id: str, retainer_id: str | None = None,
                      state_id: str = Form(...), value: str = Form(...)):
    """Switch a feature state on or off (aose/engine/states.py). Switching on
    rolls its bonus hit points, if it has any."""
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    on = value.lower() in ("true", "1", "on", "yes")
    if on and death.is_down(who, data):
        raise HTTPException(400, "A character who is down can't do that")
    try:
        state_engine.set_state(who, data, state_id, on)
    except state_engine.StateError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Spell books & scrolls on the live sheet ────────────────────────────────

@router.post("/character/{character_id}/spell-sources/remove")
@router.post(_RET + "/spell-sources/remove")
async def sheet_spell_source_remove(request: Request, character_id: str, retainer_id: str | None = None,
                                    instance_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    who = _caster(spec, retainer_id)
    try:
        who.spell_sources = spell_source_engine.remove_spell_source(
            who.spell_sources, instance_id)
    except SpellSourceError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/spell-sources/cast")
@router.post(_RET + "/spell-sources/cast")
async def sheet_spell_source_cast(request: Request, character_id: str, retainer_id: str | None = None,
                                  instance_id: str = Form(...),
                                  spell_id: str = Form(...),
                                  reversed: str = Form("false")):
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    _require_able(who, data)
    _require_magic_allowed(who, data)
    source = next((s for s in who.spell_sources if s.instance_id == instance_id), None)
    if source is None:
        raise HTTPException(400, f"No spell document with id {instance_id!r}")
    if not spell_source_engine.can_cast_scroll(source, who, data):
        raise HTTPException(400, "This character cannot cast from that scroll")
    try:
        who.spell_sources = spell_source_engine.cast_from_scroll(
            who.spell_sources, instance_id, spell_id,
            reversed.lower() in ("true", "1", "on", "yes"))
    except SpellSourceError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/spell-sources/copy")
@router.post(_RET + "/spell-sources/copy")
async def sheet_spell_source_copy(request: Request, character_id: str, retainer_id: str | None = None,
                                  instance_id: str = Form(...),
                                  class_id: str = Form(...),
                                  spell_id: str = Form(...)):
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    idx = _find_class_entry(who, class_id)
    try:
        spell_source_engine.study_spell(who, data, idx, instance_id, spell_id)
    except SpellSourceError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/spell-sources/read")
@router.post(_RET + "/spell-sources/read")
async def sheet_spell_source_read(request: Request, character_id: str, retainer_id: str | None = None,
                                  instance_id: str = Form(...)):
    spec, data = spec_and_game(request, character_id)
    who = _caster(spec, retainer_id)
    try:
        classes, sources = spell_source_engine.decipher_source(who, data, instance_id)
    except SpellSourceError as e:
        raise HTTPException(400, str(e))
    who.classes = classes
    who.spell_sources = sources
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Rest ──────────────────────────────────────────────────────────────────

def _apply_rest_mode(entry, mode: str):
    """Apply a rest spell-option to one class entry, and refresh the mental-power
    daily pool (a new day).  Non-casters/non-mental: pool reset is a no-op."""
    entry = spell_engine.reset_powers(entry)
    if mode == "restore":
        return spell_engine.restore_all_slots(entry)
    if mode == "clear":
        return spell_engine.clear_all_slots(entry)
    if mode == "keep":
        return entry
    raise HTTPException(400, f"Unknown rest mode {mode!r}")


def _rest_spells(spec, data, mode: str, hours: int = 8):
    """A new day's spells, powers and innate uses for the PC and every living
    retainer (the company rests together). Healing stays the PC's own: a
    retainer's hit points are kept by hand on their sheet. The rest's hours
    pass for timed effects (aose/engine/effects.py): a night 8, a full day 24."""
    from aose.engine import effects as effect_engine
    rounds = effect_engine.to_rounds(hours, "hours")
    spec.classes = [_apply_rest_mode(e, mode) for e in spec.classes]
    spec = reset_innate(spec, data)
    state_engine.end_states_on_rest(spec, data)
    effect_engine.advance(spec, rounds)
    for r in spec.retainers:
        if not death.is_down(r.spec, data):
            r.spec.classes = [_apply_rest_mode(e, mode) for e in r.spec.classes]
            r.spec.innate_uses = reset_innate(r.spec, data).innate_uses
            state_engine.end_states_on_rest(r.spec, data)
            effect_engine.advance(r.spec, rounds)
    return spec


@router.post("/character/{character_id}/rest/night")
async def rest_night(request: Request, character_id: str, mode: str = Form("restore")):
    spec, data = spec_and_game(request, character_id)
    if death.is_down(spec, data):
        raise HTTPException(400, "A character who is down can't rest")
    spec = _rest_spells(spec, data, mode)
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/rest/full-day/roll")
async def rest_full_day_roll(request: Request, character_id: str):
    spec, data = spec_and_game(request, character_id)
    if death.is_down(spec, data):
        raise HTTPException(400, "A character who is down can't rest")
    if spec.pending_rest_heal is not None and character_strict(request, character_id):
        raise HTTPException(400, "Healing roll is already locked (Strict Mode)")
    with dice.labelled("Rest healing"):
        spec.pending_rest_heal = dice.roll("1d3")
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}#modal-rest", status_code=303)


@router.post("/character/{character_id}/rest/full-day")
async def rest_full_day(request: Request, character_id: str,
                        mode: str = Form("restore")):
    spec, data = spec_and_game(request, character_id)
    if death.is_down(spec, data):
        raise HTTPException(400, "A character who is down can't rest")
    if spec.pending_rest_heal is None:
        raise HTTPException(400, "Roll the healing die first")
    spec = _rest_spells(spec, data, mode, hours=24)
    if not spec.weakened:  # weakness lifts only with bed rest: no natural healing
        try:
            death.heal(spec, data, spec.pending_rest_heal)
        except ValueError as e:
            raise HTTPException(400, str(e))
    spec.pending_rest_heal = None
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Ammunition management on the live sheet ───────────────────────────────

@router.post("/character/{character_id}/ammo/adjust")
async def ammo_adjust(request: Request, character_id: str,
                      instance_id: str = Form(...), delta: int = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    inst = next((i for i in spec.items if i.instance_id == instance_id), None)
    if inst is None:
        raise HTTPException(400, f"No item {instance_id!r}")
    new_count = inst.count + delta
    if new_count <= 0:
        spec.items = [i for i in spec.items if i.instance_id != instance_id]
        for wi in spec.items:
            if wi.loaded_ammo_id == instance_id:
                wi.loaded_ammo_id = None
    else:
        inst.count = new_count
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/ammo/remove")
async def ammo_remove(request: Request, character_id: str,
                      instance_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    if not any(i.instance_id == instance_id for i in spec.items):
        raise HTTPException(400, f"No item {instance_id!r}")
    spec.items = [i for i in spec.items if i.instance_id != instance_id]
    for wi in spec.items:
        if wi.loaded_ammo_id == instance_id:
            wi.loaded_ammo_id = None
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/ammo/load")
async def ammo_load(request: Request, character_id: str,
                    weapon_instance_id: str = Form(...),
                    ammo_instance_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    weapon_inst = next((i for i in spec.items if i.instance_id == weapon_instance_id), None)
    if weapon_inst is None:
        raise HTTPException(400, f"No weapon {weapon_instance_id!r}")
    ammo_inst = next((i for i in spec.items
                      if i.instance_id == ammo_instance_id and i.count > 0), None)
    if ammo_inst is None:
        raise HTTPException(400, f"No ammo {ammo_instance_id!r}")
    weapon_inst.loaded_ammo_id = ammo_instance_id
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/ammo/unload")
async def ammo_unload(request: Request, character_id: str,
                      weapon_instance_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    weapon_inst = next((i for i in spec.items if i.instance_id == weapon_instance_id), None)
    if weapon_inst is None:
        raise HTTPException(400, f"No weapon {weapon_instance_id!r}")
    weapon_inst.loaded_ammo_id = None
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/ammo/tracking")
async def ammo_tracking(request: Request, character_id: str, tracked: str = Form("")):
    """Whether attack rolls spend the loaded ammo and need some
    (``CharacterSpec.ammo_untracked``). Strict Mode always tracks."""
    spec = _load_spec_or_404(request, character_id)
    untracked = not _truthy(tracked)
    if untracked and character_strict(request, character_id):
        raise HTTPException(400, "Strict Mode always tracks ammunition.")
    if spec.ammo_untracked != untracked:
        spec.ammo_untracked = untracked
        save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


def _truthy(value: str) -> bool:
    return str(value).lower() in ("1", "true", "on", "yes")


def _treasure_world(spec, instance_id: str):
    """The record (PC or retainer) holding gem/jewellery ``instance_id``: a
    retainer's treasure is theirs, so selling it pays them."""
    from aose.engine.storage import StorageError, treasure_world
    try:
        return treasure_world(spec, instance_id)
    except StorageError as e:
        raise ValuableError(str(e))


@router.post("/character/{character_id}/gems/adjust")
async def sheet_gem_adjust(request: Request, character_id: str,
                           instance_id: str = Form(...), delta: int = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    try:
        w = _treasure_world(spec, instance_id)
        w.gems = valuables_engine.adjust_gem_count(w.gems, instance_id, delta)
    except ValuableError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/gems/sell")
async def sheet_gem_sell(request: Request, character_id: str,
                         instance_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    try:
        w = _treasure_world(spec, instance_id)
        w.gems, new_gold = valuables_engine.sell_gem(
            w.gems, _get_gold(w), instance_id)
        _set_gold(w, new_gold)
    except ValuableError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/gems/sell-all")
async def sheet_gem_sell_all(request: Request, character_id: str,
                             instance_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    try:
        w = _treasure_world(spec, instance_id)
        w.gems, new_gold = valuables_engine.sell_gem_all(
            w.gems, _get_gold(w), instance_id)
        _set_gold(w, new_gold)
    except ValuableError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/gems/remove")
async def sheet_gem_remove(request: Request, character_id: str,
                           instance_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    try:
        w = _treasure_world(spec, instance_id)
        w.gems = valuables_engine.remove_gem(w.gems, instance_id)
    except ValuableError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/jewellery/toggle-damaged")
async def sheet_jewellery_toggle_damaged(request: Request, character_id: str,
                                         instance_id: str = Form(...),
                                         damaged: str = Form("")):
    spec = _load_spec_or_404(request, character_id)
    try:
        w = _treasure_world(spec, instance_id)
        w.jewellery = valuables_engine.set_jewellery_damaged(
            w.jewellery, instance_id, _truthy(damaged))
    except ValuableError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/jewellery/sell")
async def sheet_jewellery_sell(request: Request, character_id: str,
                               instance_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    try:
        w = _treasure_world(spec, instance_id)
        w.jewellery, new_gold = valuables_engine.sell_jewellery(
            w.jewellery, _get_gold(w), instance_id)
        _set_gold(w, new_gold)
    except ValuableError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/jewellery/remove")
async def sheet_jewellery_remove(request: Request, character_id: str,
                                 instance_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    try:
        w = _treasure_world(spec, instance_id)
        w.jewellery = valuables_engine.remove_jewellery(
            w.jewellery, instance_id)
    except ValuableError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/possessions/remove")
async def sheet_possession_remove(request: Request, character_id: str,
                                  index: int = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    try:
        spec.other_possessions = possessions_engine.remove_possession(
            spec.other_possessions, index)
    except PossessionError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/notes/set")
async def sheet_notes_set(request: Request, character_id: str,
                          notes: str = Form("")):
    spec = _load_spec_or_404(request, character_id)
    spec.notes = notes
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/cult")
async def sheet_cult_set(request: Request, character_id: str, cult_id: str = Form("")):
    """Join, change or leave a cult in play (CC4 p10, CC6 p10, DG p15). Under
    Strict Mode a faith once taken is kept. Prepared slots are left alone: a
    cult spell no longer known simply stops being offered."""
    from aose.engine.cults import cult_eligible
    spec, data = spec_and_game(request, character_id)
    cult_id = cult_id.strip()
    if spec.cult and cult_id != spec.cult and character_strict(request, character_id):
        raise HTTPException(400, "Strict Mode: a faith once taken cannot be changed.")
    if cult_id:
        cult = data.cults.get(cult_id)
        classes = [data.classes[e.class_id] for e in spec.classes if e.class_id in data.classes]
        if cult is None or not cult_eligible(cult, classes, spec.ruleset, data, spec.alignment):
            raise HTTPException(400, "That cult cannot be chosen for this character.")
    spec.cult = cult_id or None
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


NAME_MAX = 80


@router.post("/character/{character_id}/name")
async def sheet_name_set(request: Request, character_id: str, name: str = Form("")):
    spec = _load_spec_or_404(request, character_id)
    name = name.strip()
    if not name or len(name) > NAME_MAX:
        raise HTTPException(400, f"A name must contain between 1 and {NAME_MAX} characters.")
    spec.name = name
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/campaign")
async def sheet_campaign_set(request: Request, character_id: str, campaign: str = Form("")):
    spec = _load_spec_or_404(request, character_id)
    campaign = campaign.strip()
    if len(campaign) > NAME_MAX:
        raise HTTPException(400, f"A campaign name may be at most {NAME_MAX} characters.")
    if sheet_identity(request, character_id, spec, current_uid(request))["assigned"]:
        raise HTTPException(409, "This character is in a campaign; its campaign name comes from there.")
    spec.campaign = campaign
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Companions & Holdings: animals ─────────────────────────────────────────

def _refuse_loaded_carrier(spec: CharacterSpec, kind: str, instance_id: str, data) -> None:
    """Selling or releasing an animal/vehicle that still holds things would strand
    them at a location that no longer exists: refuse, naming what to do."""
    from aose.engine.storage import holdings_count
    n = holdings_count(spec, _SL(kind=kind, id=instance_id))
    if n:
        roster = spec.animals if kind == "animal" else spec.vehicles
        inst = next((x for x in roster if x.instance_id == instance_id), None)
        cat = catalog_item(inst, data) if inst else None
        label = (inst.name if inst and inst.name else (cat.name if cat else kind))
        raise HTTPException(
            400, f"{label} still carries {n} thing{'s' if n != 1 else ''} — "
                 f"move them off{' and unmount its weapons' if getattr(inst, 'weapons', None) else ''} first.")


@router.post("/character/{character_id}/animal/buy")
async def animal_buy(request: Request, character_id: str, item_id: str = Form(...)):
    spec, data = spec_and_game(request, character_id)
    try:
        spec.animals, new_gold = companions_engine.buy_animal(
            spec.animals, _get_gold(spec), item_id, data)
        _set_gold(spec, new_gold)
    except (ValueError,) as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/animal/remove")
async def animal_remove(request: Request, character_id: str,
                        instance_id: str = Form(...), mode: str = Form(...)):
    _no_sheet_refund(mode)
    spec, data = spec_and_game(request, character_id)
    if any(a.instance_id == instance_id and a.bond for a in spec.animals):
        raise HTTPException(400, "A companion isn't sold: release it instead.")
    _refuse_loaded_carrier(spec, "animal", instance_id, data)
    try:
        # Worn barding comes back to the PC rather than leaving with the animal.
        spec.items, spec.animals = companions_engine.clear_armor(
            spec.items, spec.animals, instance_id, data)
        spec.animals, new_gold = companions_engine.remove_animal(
            spec.animals, _get_gold(spec), instance_id, mode, data)
        _set_gold(spec, new_gold)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/animal/{instance_id}/rename")
async def animal_rename(request: Request, character_id: str, instance_id: str,
                        name: str = Form("")):
    spec = _load_spec_or_404(request, character_id)
    for i, a in enumerate(spec.animals):
        if a.instance_id == instance_id:
            spec.animals[i] = a.model_copy(update={"name": name})
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/animal/{instance_id}/hp")
async def animal_hp(request: Request, character_id: str, instance_id: str,
                    delta: int = Form(...)):
    spec, data = spec_and_game(request, character_id)
    for i, a in enumerate(spec.animals):
        if a.instance_id == instance_id:
            catalog = catalog_item(a, data)
            cap = catalog.hp if catalog else 0
            new_dmg = min(max(0, a.hp_damage - delta), cap)
            spec.animals[i] = a.model_copy(update={"hp_damage": new_dmg})
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/animal/{instance_id}/armor")
async def animal_armor(request: Request, character_id: str, instance_id: str,
                       armor_id: str = Form(...)):
    spec, data = spec_and_game(request, character_id)
    try:
        if armor_id == "":
            spec.items, spec.animals = companions_engine.clear_armor(
                spec.items, spec.animals, instance_id, data)
        else:
            spec.items, spec.animals = companions_engine.assign_armor(
                spec.items, spec.animals, instance_id, armor_id, data,
                containers=spec.containers)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/animal/{instance_id}/unequip")
async def animal_unequip(request: Request, character_id: str, instance_id: str):
    spec, data = spec_and_game(request, character_id)
    try:
        spec.items, spec.animals = companions_engine.clear_armor(
            spec.items, spec.animals, instance_id, data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Companions & Holdings: bonded companions (engine/bonds.py) ─────────────

def _whole(value: str, label: str) -> int:
    try:
        return int(str(value).strip())
    except ValueError:
        raise HTTPException(400, f"{label} must be a whole number.")


@router.post("/character/{character_id}/companion/bond")
async def companion_bond(request: Request, character_id: str, grant: str = Form(...),
                         monster_id: str = Form(""), variant: str = Form(""),
                         animal_id: str = Form(""), name: str = Form(""),
                         custom_name: str = Form(""), custom_hd: str = Form(""),
                         custom_ac: str = Form(""), custom_movement: str = Form(""),
                         custom_morale: str = Form(""), custom_attack: str = Form(""),
                         custom_damage: str = Form("")):
    """Bond a companion under one of the character's grants (a beast master's
    animal, a hunter's companion, a summoned steed, a familiar): its hit
    points are rolled in the dice tray."""
    from aose.engine import bonds
    spec, data = spec_and_game(request, character_id)
    try:
        typed = None
        if not monster_id and not animal_id and custom_name.strip():
            typed = bonds.custom(custom_name, custom_hd, _whole(custom_ac or "7", "Armour Class"),
                                 custom_movement, _whole(custom_morale or "7", "Morale"), data,
                                 attack=custom_attack, damage=custom_damage)
        with dice.labelled("Companion hit points"):
            bonds.bond(spec, data, grant, monster_id=monster_id or None,
                       variant=_whole(variant, "Size") if variant else None,
                       animal_id=animal_id or None, custom_stats=typed, name=name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/companion/{instance_id}/release")
async def companion_release(request: Request, character_id: str, instance_id: str,
                            died: str = Form("")):
    """Dismiss a bonded companion, or record its death (``died=1``), which
    costs the owner a level when its grant says so (a familiar, DG p143)."""
    from aose.engine import bonds
    spec, data = spec_and_game(request, character_id)
    _refuse_loaded_carrier(spec, "animal", instance_id, data)
    try:
        spec.items, spec.animals = companions_engine.clear_armor(
            spec.items, spec.animals, instance_id, data)
        bonds.release(spec, data, instance_id, died=died in ("1", "true", "on"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Companions & Holdings: vehicles ────────────────────────────────────────

@router.post("/character/{character_id}/vehicle/buy")
async def vehicle_buy(request: Request, character_id: str, item_id: str = Form(...)):
    spec, data = spec_and_game(request, character_id)
    try:
        spec.vehicles, new_gold = companions_engine.buy_vehicle(
            spec.vehicles, _get_gold(spec), item_id, data)
        _set_gold(spec, new_gold)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/vehicle/remove")
async def vehicle_remove(request: Request, character_id: str,
                         instance_id: str = Form(...), mode: str = Form(...)):
    _no_sheet_refund(mode)
    spec, data = spec_and_game(request, character_id)
    _refuse_loaded_carrier(spec, "vehicle", instance_id, data)
    try:
        spec.vehicles, new_gold = companions_engine.remove_vehicle(
            spec.vehicles, _get_gold(spec), instance_id, mode, data)
        _set_gold(spec, new_gold)
        # Its team stays owned, unhitched.
        spec.animals = companions_engine.unhitch_team(spec.animals, instance_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/vehicle/{instance_id}/rename")
async def vehicle_rename(request: Request, character_id: str, instance_id: str,
                         name: str = Form("")):
    spec = _load_spec_or_404(request, character_id)
    for i, v in enumerate(spec.vehicles):
        if v.instance_id == instance_id:
            spec.vehicles[i] = v.model_copy(update={"name": name})
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/vehicle/{instance_id}/hull")
async def vehicle_hull(request: Request, character_id: str, instance_id: str,
                       delta: int = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    for i, v in enumerate(spec.vehicles):
        if v.instance_id == instance_id:
            new_dmg = min(max(0, v.hull_damage - delta), v.hull_max)
            spec.vehicles[i] = v.model_copy(update={"hull_damage": new_dmg})
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/vehicle/{instance_id}/hitch")
async def vehicle_hitch(request: Request, character_id: str, instance_id: str,
                        animal_id: str = Form(...)):
    """Hitch an owned draft animal to this land vehicle (it leaves any other
    team). Refused for a barded or loaded animal, or past a full team."""
    spec, data = spec_and_game(request, character_id)
    try:
        companions_engine.hitch(spec, animal_id, instance_id,
                                data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/vehicle/{instance_id}/unhitch")
async def vehicle_unhitch(request: Request, character_id: str, instance_id: str,
                          animal_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    animal = next((a for a in spec.animals if a.instance_id == animal_id), None)
    if animal is None or animal.hitched_to != instance_id:
        raise HTTPException(400, "That animal is not hitched to this vehicle.")
    companions_engine.unhitch(spec, animal_id)
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/vehicle/{instance_id}/weapon")
async def vehicle_weapon_mount(request: Request, character_id: str, instance_id: str,
                               item_instance_id: str = Form(..., alias="instance_id")):
    """Mount the ship weapon ``instance_id`` (in the pack or this vessel's
    hold) on the vessel — barding's counterpart for ships."""
    spec, data = spec_and_game(request, character_id)
    try:
        companions_engine.mount_weapon(spec, instance_id, item_instance_id,
                                       data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/vehicle/{instance_id}/unequip")
async def vehicle_weapon_unmount(request: Request, character_id: str, instance_id: str,
                                 row_id: str = Form(..., alias="instance_id")):
    """Unmount a removable weapon into the vessel's hold. ``row_id`` is the
    sheet's equipped-row id for it (``companions.weapon_row_id``)."""
    spec, data = spec_and_game(request, character_id)
    try:
        index, weapon_id = companions_engine.parse_weapon_row_id(instance_id, row_id)
        companions_engine.unmount_weapon(spec, instance_id, index,
                                         data, expected=weapon_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/vehicle/{instance_id}/sections")
async def vehicle_sections(request: Request, character_id: str, instance_id: str,
                           sections: int = Form(...)):
    """Resize a raft (10' x 10' sections); added sections are paid for."""
    spec, data = spec_and_game(request, character_id)
    try:
        companions_engine.set_sections(spec, instance_id, sections,
                                       data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


# ── Retainer routes ────────────────────────────────────────────────────────

from aose.engine import retainers as retainers_engine
from aose.engine import retainer_pay
from aose.engine.sources import class_allowed_for_race, class_level_cap, race_for_class, rule_allows, separate_race


@router.post("/character/{character_id}/retainer/add")
async def retainer_add(request: Request, character_id: str,
                       name: str = Form(""), class_id: str = Form(...),
                       level: int = Form(1), race_id: str | None = Form(None),
                       alignment: str = Form("neutral"), wage_gp: str = Form(""),
                       share: str = Form(""), offer: str = Form("")):
    """Hire a retainer. ``class_id`` names a class, or a hireable monster (a
    0-level normal human), which takes no level and is its own race.

    ``class_id``, ``race_id`` and ``alignment`` may each be ``random``: the
    class and race are drawn from what this character may hire (a random race
    keeps the level within its cap). A blank name is the race and class.

    ``wage_gp`` (gp a day) and ``share`` (of treasure) are the negotiated
    terms; under Strict Mode the referee sets them, so the owner hires on the
    defaults (no fee, a half share). A game with wage offers (DPB p135) takes
    ``offer`` instead (blank: the default offer; Strict Mode: only that)."""
    import random as _random
    spec, data = spec_and_game(request, character_id)
    terms = _retainer_terms(request, character_id, wage_gp, share, data, offer)
    rs = spec.ruleset
    rng = _random.Random()
    RANDOM = retainers_engine.RANDOM
    from aose.engine.alignment import allowed_alignments
    if class_id in retainers_engine.retainer_monster_ids(data):
        monster = data.monsters[class_id]
        if alignment == RANDOM:
            from aose.engine.alignment import ORDER
            alignment = rng.choice(ORDER)
        try:
            npc = retainers_engine.build_monster_spec(
                name=name.strip() or random_name(monster.race_id, data, rng) or monster.name,
                monster_id=class_id, alignment=alignment,
                ruleset=rs.model_copy(deep=True), race_method=spec.race_method,
                data=data, rng=rng)
        except (KeyError, ValueError) as e:
            raise HTTPException(400, str(e))
        _quick_hire(request, character_id, spec, npc, terms, data)
        return RedirectResponse(f"/character/{character_id}", status_code=303)

    race_random = race_id == RANDOM
    if class_id == RANDOM or race_random:
        try:
            class_id, race_id = retainers_engine.random_class_and_race(
                class_id=class_id, race_id=race_id if separate_race(spec) else None,
                candidates=retainers_engine.retainer_class_ids(spec, data),
                ruleset=rs, race_method=spec.race_method, data=data, rng=rng)
        except (KeyError, ValueError) as e:
            raise HTTPException(400, str(e))
    pc_level = max((e.level for e in spec.classes), default=1)
    if level > pc_level:
        raise HTTPException(400, "A retainer may not exceed your level")
    # A96: the game's applicants are of one Level (DPB p134); under Strict
    # Mode the player's quick maker keeps to it (the referee's pool may not).
    hire_level = data.game.retainer_terms.hire_level
    if hire_level is not None and level > hire_level and character_strict(request, character_id):
        raise HTTPException(400, f"Strict Mode: a hired adventurer is Level {hire_level}.")

    if class_id not in retainers_engine.retainer_class_ids(spec, data):
        raise HTTPException(400, f"{class_id!r} is not available to hire")
    if separate_race(spec):
        race_id = race_id or data.default_race_id
    else:
        # Race-as-class: the class gives the race; a posted race is never trusted.
        race_id = race_for_class(data.classes[class_id], data.default_race_id)
    if alignment == RANDOM:
        alignment = retainers_engine.random_alignment(class_id, data, rng)
    if alignment not in allowed_alignments([data.classes[class_id]]):
        raise HTTPException(
            400, f"A {data.classes[class_id].name} may not be of {alignment} alignment")

    if separate_race(spec):
        race = data.races.get(race_id)
        if race is None:
            raise HTTPException(400, f"Unknown {data.game.terms.race.lower()} {race_id!r}")
        if not class_allowed_for_race(class_id, race, rs):
            raise HTTPException(
                400, f"{race.name} may not be a {data.classes[class_id].name}")
        cap = class_level_cap(race, class_id, rs)
        if cap is not None and level > cap:
            if not race_random:
                raise HTTPException(
                    400, f"{race.name} {data.classes[class_id].name} is capped at level {cap}")
            level = cap

    if not name.strip():
        lineage = data.classes[class_id].race_locked or race_id
        name = (random_name(lineage, data, rng)
                or retainers_engine.default_name(class_id, race_id, data, separate_race(spec)))
    try:
        npc = retainers_engine.build_retainer_spec(
            name=name.strip(), class_id=class_id, level=level, race_id=race_id,
            alignment=alignment, ruleset=rs.model_copy(deep=True),
            race_method=spec.race_method, data=data, rng=rng)
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))
    _quick_hire(request, character_id, spec, npc, terms, data)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


def _quick_hire(request, character_id: str, spec, npc, terms: dict, data) -> None:
    """The quick maker's retainer is a real character: saved for hire in the
    owner's roster (noting the campaign it was rolled for), then checked out
    into ``spec``'s service (spec 2026-12-11-hireable-characters) on the
    posted terms, the same path as hiring any for-hire character (A92). The
    NPC was rolled by the employer's game, so a caster already carries its
    book and its rolled tables."""
    storage = request.state.characters_dir
    npc.for_hire = True
    assignment = _campaign_assignments(request).get(character_id)
    if assignment:
        npc.hire_campaign_id = assignment["campaign_id"]
    reason = retainers_engine.hire_refusal(spec, npc, data)
    if reason:
        raise HTTPException(400, reason)
    record_id = new_character_id()
    save_character(record_id, npc, storage)
    try:
        hiring.check_out(character_id, spec, record_id, storage, data, terms=terms)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, storage)


@router.post("/character/{character_id}/retainer/hire")
async def retainer_hire(request: Request, character_id: str, record_id: str = Form(...),
                        wage_gp: str = Form(""), share: str = Form(""),
                        offer: str = Form("")):
    """Hire one of the owner's own characters that is for hire (spec
    2026-12-11-hireable-characters). In a campaign, only when its referee
    lets players hire their own, or the character was rolled for it.

    The terms are posted as for the quick maker (:func:`_retainer_terms`):
    a fee and share, or in a game with wage offers the ``offer`` (A92). A
    character of another game is refused with the reason (A91)."""
    spec, data = spec_and_game(request, character_id)
    storage = request.state.characters_dir
    terms = _retainer_terms(request, character_id, wage_gp, share, data, offer)
    candidate = next((c for c in _hire_candidates(request, character_id, spec, data)
                      if c["source"] == hiring.ROSTER and c["id"] == record_id), None)
    if candidate is None:
        # Another game's character is never listed; say why it can't be hired.
        reason = hiring.game_refusal(spec, record_id, storage, data)
        if reason:
            raise HTTPException(400, reason)
        raise HTTPException(404, "That character is not for hire here.")
    try:
        hiring.check_out(character_id, spec, record_id, storage, data, terms=terms)
    except (FileNotFoundError, InvalidCharacterId):
        raise HTTPException(404, "That character is not for hire here.")
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, storage)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


def _hire_candidates(request, character_id: str, spec, data) -> list[dict]:
    """Who this character could hire: the owner's own for-hire characters of
    its own game (in a campaign, per its setting) and, in a campaign, the
    referee's offers. Each carries ``refusal`` (None when it may be hired
    now). ``data`` is the employer's game (a campaign's is the same)."""
    if spec.for_hire:
        return []
    assignment = _campaign_assignments(request).get(character_id)
    exclude: set[str] = set()
    offers: list[dict] = []
    campaign_id, players_hire_own = None, True
    uid = current_uid(request)
    if uid is not None:
        from aose.campaigns.retainer_pool import RetainerPoolService
        pool = RetainerPoolService(request.app.state.database, data)
        exclude = pool.offered_character_ids(uid)
        if assignment:
            campaign_id = assignment["campaign_id"]
            players_hire_own = bool(assignment.get("players_hire_own"))
            offers = pool.offers_for(campaign_id, spec)
    return hiring.roster_candidates(character_id, spec, request.state.characters_dir, data,
                                    exclude=exclude, campaign_id=campaign_id,
                                    players_hire_own=players_hire_own) + offers


@router.post("/character/{character_id}/for-hire")
async def character_for_hire(request: Request, character_id: str, on: str = Form("")):
    """Flag a character for hire as a retainer, or make them a regular
    character again (not while employed: the storage lock refuses)."""
    spec = _load_spec_or_404(request, character_id)
    want = on.strip().lower() in ("1", "on", "true", "yes")
    if want and not spec.for_hire:
        reason = _for_hire_refusal(request, character_id, spec)
        if reason:
            raise HTTPException(400, reason)
    spec.for_hire = want
    if not want:
        spec.hire_campaign_id = None
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


def _for_hire_refusal(request, character_id: str, spec) -> str | None:
    if _campaign_assignments(request).get(character_id):
        return "A character in a campaign is a player character, not a retainer for hire."
    return retainers_engine.flag_refusal(spec)


def _retainer_terms(request, character_id, wage_raw: str, share_raw: str, data,
                    offer_raw: str = "", *, require_offer: bool = False) -> dict:
    """A posted fee (whole gp a day, stored as ``wage_cp``) and share (one the
    game offers) as ``Retainer`` fields; blanks are left out. Under Strict
    Mode the referee sets them: the owner may post only the defaults (no
    fee, a half share).

    A game with wage offers (DPB p135) takes ``offer`` alone, as
    ``{"offer": Offer}`` (:func:`retainer_pay.with_terms` turns it into the
    retainer's terms by kind); a blank one is left out unless
    ``require_offer``. Under Strict Mode only the default offer may be
    posted. Every hire takes its terms here: the quick maker, a for-hire
    character, and (by its own row) the campaign pool."""
    terms: dict = {}
    wage_raw, share_raw = str(wage_raw or "").strip(), str(share_raw or "").strip()
    rt = data.game.retainer_terms
    if rt.offers:
        offer_raw = str(offer_raw or "").strip()
        if wage_raw or share_raw or (require_offer and not offer_raw):
            raise HTTPException(400, "Choose an offer.")
        if not offer_raw:
            return terms
        chosen = rt.offer(offer_raw)
        if chosen is None:
            raise HTTPException(400, "Choose an offer.")
        if chosen.id != rt.default_offer and character_strict(request, character_id):
            raise HTTPException(400, "Strict Mode: the referee sets a retainer's pay.")
        return {"offer": chosen}
    if wage_raw:
        try:
            wage_gp = int(wage_raw)
        except ValueError:
            raise HTTPException(400, "The fee must be a whole number of gp a day.")
        if not 0 <= wage_gp <= 1_000_000:
            raise HTTPException(400, "The fee must be between 0 and 1,000,000gp a day.")
        terms["wage_cp"] = wage_gp * 100
    if share_raw:
        offered = retainer_pay.offered_shares(data)
        if share_raw not in offered:
            raise HTTPException(400, retainer_pay.choose_share_text(offered))
        terms["share"] = share_raw
    if (terms.get("wage_cp", 0), terms.get("share", "half")) != (0, "half") \
            and character_strict(request, character_id):
        raise HTTPException(400, "Strict Mode: the referee sets a retainer's pay.")
    return terms


@router.post("/character/{character_id}/retainer/{retainer_id}/terms")
async def retainer_set_terms(request: Request, character_id: str, retainer_id: str,
                            wage_gp: str = Form(""), share: str = Form(""),
                            offer: str = Form("")):
    """Change a retainer's negotiated fee (gp a day) and share of treasure,
    or, in a game with wage offers, its ``offer`` (DPB p135). Under Strict
    Mode only the referee may (from the campaign character page)."""
    if character_strict(request, character_id):
        raise HTTPException(400, "Strict Mode: the referee sets a retainer's pay.")
    spec, data = spec_and_game(request, character_id)
    terms = _retainer_terms(request, character_id, wage_gp, share, data, offer, require_offer=True)
    try:
        if "offer" in terms:
            wage_cp, share_id = retainer_pay.offer_terms(retainer_pay.get(spec, retainer_id).spec,
                                                         terms["offer"])
            terms = {"wage_cp": wage_cp, "share": share_id}
        retainer_pay.set_terms(spec, retainer_id, **terms, offered=retainer_pay.offered_shares(data))
    except retainer_pay.RetainerPayError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


def _ticked_retainers(form) -> list[str] | None:
    """The ticked ``retainer_id``s; None (everyone) when the form lists none
    and is not a ``subset`` form."""
    ids = [str(i) for i in form.getlist("retainer_id")]
    if not ids and "subset" in form:
        raise HTTPException(400, "Tick at least one retainer to pay.")
    return ids or None


def _form_int(form, name: str, label: str, default: int | None = None) -> int:
    text = str(form.get(name, "") or "").strip()
    if not text:
        if default is None:
            raise HTTPException(400, f"Say how many {label}.")
        return default
    try:
        return int(text)
    except ValueError:
        raise HTTPException(400, f"{label.capitalize()} must be a whole number.")


@router.post("/character/{character_id}/retainer/pay-days")
async def retainer_pay_days(request: Request, character_id: str):
    """Pay the retainers' daily fee for ``days`` days (all, or the ticked
    ``retainer_id``s with ``subset``), from Stashed then Carried into each
    retainer's purse."""
    form = await request.form()
    spec = _load_spec_or_404(request, character_id)
    days = _form_int(form, "days", "days", 1)
    try:
        retainer_pay.pay_days(spec, _ticked_retainers(form), days)
    except retainer_pay.RetainerPayError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/retainer/pay-shares")
async def retainer_pay_shares(request: Request, character_id: str):
    """Pay the ticked retainers their shares of ``treasure_gp``: divided by
    ``party_pcs`` full shares, plus ``party_other`` shares (other employers'
    retainers, in the game's share unit: OSE halves), plus each ticked retainer's own share. ``source``
    is ``treasure`` (out of the treasure itself) or ``purse`` (from Stashed
    then Carried). Under Strict Mode treasure comes from the referee's
    awards, so the owner pays from the purse only."""
    form = await request.form()
    spec, data = spec_and_game(request, character_id)
    unit = retainer_pay.share_unit(data)
    treasure = _form_int(form, "treasure_gp", "gp of treasure")
    pcs = _form_int(form, "party_pcs", "player characters", 1)
    if pcs < 0:
        raise HTTPException(400, "Player characters can't be negative.")
    other = str(form.get("party_other", "") or "").strip() or "0"
    source = str(form.get("source", "treasure"))
    if source not in ("treasure", "purse"):
        raise HTTPException(400, "Pay out of the treasure or from your coins.")
    if source == "treasure" and character_strict(request, character_id):
        raise HTTPException(400, "Strict Mode: the referee hands out treasure. "
                                 "Pay shares from your coins, or ask for them in an award.")
    try:
        party = retainer_pay._shares(other, unit) + pcs
        retainer_pay.pay_shares(spec, treasure, party, _ticked_retainers(form),
                                from_purse=source == "purse", unit=unit)
    except retainer_pay.RetainerPayError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/retainer/{retainer_id}/remove")
async def retainer_remove(request: Request, character_id: str, retainer_id: str):
    """Dismiss: the retainer goes back where they came from, with everything
    they carry (spec 2026-12-11-hireable-characters)."""
    spec, data = spec_and_game(request, character_id)
    hiring.dismiss(character_id, spec, retainer_id, request.state.characters_dir,
                   data, database=request.app.state.database)
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/retainer/{retainer_id}/hp")
async def retainer_hp(request: Request, character_id: str, retainer_id: str,
                      delta: int = Form(...)):
    spec, data = spec_and_game(request, character_id)
    for r in spec.retainers:
        if r.id == retainer_id:
            try:
                if delta < 0:
                    death.take_damage(r.spec, data, -delta)
                elif delta > 0:
                    death.heal(r.spec, data, delta)
            except death.DeathError as e:
                raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/retainer/{retainer_id}/loyalty")
async def retainer_loyalty(request: Request, character_id: str, retainer_id: str,
                           value: int = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    for r in spec.retainers:
        if r.id == retainer_id:
            r.loyalty = value
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/retainer/{retainer_id}/role")
async def retainer_role(request: Request, character_id: str, retainer_id: str,
                        role: str = Form("")):
    spec = _load_spec_or_404(request, character_id)
    for r in spec.retainers:
        if r.id == retainer_id:
            r.role = role
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/retainer/{retainer_id}/xp")
async def retainer_xp(request: Request, character_id: str, retainer_id: str,
                      amount: int = Form(...)):
    spec, data = spec_and_game(request, character_id)
    for r in spec.retainers:
        if r.id == retainer_id:
            try:
                retainers_engine.grant_retainer_xp(r, data, amount)
            except ValueError as e:
                raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/retainer/{retainer_id}/levelup")
async def retainer_levelup(request: Request, character_id: str, retainer_id: str,
                           class_id: str = Form(...)):
    spec, data = spec_and_game(request, character_id)
    for r in spec.retainers:
        if r.id == retainer_id:
            try:
                _level_up(r.spec, data, class_id)
                spread_unspent(r.spec, data)
            except ValueError as e:
                raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/retainer/{retainer_id}/promote")
async def retainer_promote(request: Request, character_id: str, retainer_id: str,
                           class_id: str = Form(...)):
    spec, data = spec_and_game(request, character_id)
    for r in spec.retainers:
        if r.id == retainer_id:
            # A97: under Strict Mode the referee promotes a townsfolk (DPB p135),
            # from the campaign page, and sets its new terms there.
            if (retainers_engine.referee_promotes(r, data)
                    and character_strict(request, character_id)):
                monster = data.monsters[r.spec.monster.monster_id]
                raise HTTPException(400, f"Strict Mode: the referee promotes "
                                         f"{monster.name.lower()}.")
            if class_id not in retainers_engine.promotion_class_ids(r, spec, data):
                raise HTTPException(400, f"{r.spec.name} cannot become a {class_id!r}")
            try:
                retainers_engine.promote_to_class(r, class_id, data)
            except ValueError as e:
                raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/retainer/{retainer_id}/unequip")
async def retainer_unequip(request: Request, character_id: str, retainer_id: str,
                           category: str = Form("item"), instance_id: str = Form(...)):
    spec = _load_spec_or_404(request, character_id)
    owner = _SL(kind="retainer", id=retainer_id)
    try:
        _ia.unequip_thing(spec, category, instance_id, owner=owner)
    except ValueError as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)


@router.post("/character/{character_id}/retainer/{retainer_id}/equip")
async def retainer_equip(request: Request, character_id: str, retainer_id: str,
                         category: str = Form("item"), instance_id: str = Form(...),
                         slot: str | None = Form(None)):
    spec, data = spec_and_game(request, character_id)
    ret = next((r for r in spec.retainers if r.id == retainer_id), None)
    if ret is None:
        raise HTTPException(404, "No such retainer")
    owner = _SL(kind="retainer", id=retainer_id)
    try:
        # The PC's own gates: class allowance, kindred bar, armour, shields.
        _ia.equip_thing(spec, category, instance_id, data=data, owner=owner, slot=slot,
                        **retainer_equip_gates(ret.spec, data))
    except (ValueError, WieldError) as e:
        raise HTTPException(400, str(e))
    save_character(character_id, spec, request.state.characters_dir)
    return RedirectResponse(f"/character/{character_id}", status_code=303)
