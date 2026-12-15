"""Hosted campaign forms. Destination ownership is always resolved by services."""
from __future__ import annotations

import json
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.routing import APIRoute
from pydantic import ValidationError

from aose.campaigns.awards import AwardsService
from aose.campaigns.service import (
    UNAVAILABLE_GAME_MESSAGE, UNLOADED_GAME_MESSAGE, CampaignError, CampaignService)
from aose.characters import all_presets, default_ruleset
from aose.characters.settings import load_user_settings
from aose.data.games import UnknownGameError, pinned_spec
from aose.engine import acquire, death, proficiency, shop
from aose.engine.hp import current_hp, max_hp
from aose.models import RuleSet
from aose.models.omit import full_dump
from aose.models.acquisition import AcquisitionLine
from aose.sheet.view import build_sheet
from aose.web.auth.workspace import current_uid
from aose.web.csrf import check_csrf, csrf_token
from aose.web.game_context import (
    game_data, game_url, query_game, request_game_id, request_games)
from aose.web.print_render import render_print_sheet
from aose.web.spa import page
from aose.web.settings_routes import (
    _ruleset_view_context, ruleset_from_request_form, ruleset_summary_view)

MAX_AMOUNT = 1_000_000_000


async def _access(request: Request):
    if current_uid(request) is None:
        raise HTTPException(404, 'Campaign not found')
    if request.method == 'POST':
        check_csrf(request, await request.form())


class CampaignRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request):
            try:
                response = await original(request)
            except CampaignError as exc:
                response = render(request, 'campaigns/error',
                                  {'message': str(exc)}, status_code=exc.status)
            response.headers['Cache-Control'] = 'private, no-store'
            return response
        return handler


router = APIRouter(prefix='/campaigns', route_class=CampaignRoute, dependencies=[Depends(_access)])


def _campaign_service(request):
    """The request's one campaign service (building one checks the schema).
    It needs no game data, so the lifecycle routes (leave, withdraw, archive,
    remove a member) use it alone: a member can always get out of a campaign,
    even one whose game has no pack here."""
    service = getattr(request.state, 'campaign_service', None)
    if service is None:
        service = CampaignService(request.app.state.database, request_games(request))
        request.state.campaign_service = service
    return service


def campaign_data(request, campaign_id):
    """The data pack of the campaign's game, recorded as this request's game.
    Members only (anyone else gets the campaign's 404); a campaign whose game
    has no pack here is a 404 too. The first call per campaign checks
    membership and looks the pack up; later calls in the request reuse it."""
    uid = current_uid(request)
    memo = getattr(request.state, 'campaign_data', None)
    if memo is None:
        memo = request.state.campaign_data = {}
    key = (campaign_id, uid)
    if key not in memo:
        game_id = _campaign_service(request).game_of(campaign_id, uid)
        try:
            memo[key] = game_data(request, game_id)
        except UnknownGameError:
            raise CampaignError(404, UNLOADED_GAME_MESSAGE) from None
    return memo[key]


def services(request, campaign_id):
    """The campaign and awards services. With a ``campaign_id`` the awards
    service works on that campaign's game (recorded as the request's game).
    The routes with no campaign (the index and create, receipts, invitations)
    pass None and get no data: ``receipt`` and ``personal_history`` never read it."""
    data = None if campaign_id is None else campaign_data(request, campaign_id)
    return _campaign_service(request), AwardsService(request.app.state.database, data)


def _denoms(data):
    """The game's coin ids, in its order (OSE: pp, gp, ep, sp, cp)."""
    return tuple(d.id for d in data.game.currency)


# Keys the campaign templates never displayed. Jinja could hold them and print
# nothing; a JSON page payload would ship them to the browser, so strip them.
_PRIVATE_KEYS = frozenset({'spec', 'owner_uid', 'referee_uid', 'nominee_uid', 'uid'})


def _public(value):
    if isinstance(value, dict):
        return {k: _public(v) for k, v in value.items() if k not in _PRIVATE_KEYS}
    if isinstance(value, (list, tuple)):
        return [_public(v) for v in value]
    return value


def render(request, name, context=None, status_code=200):
    # The coins of the game this request recorded (the default game's until
    # one is). They are read from the registry directly, not through
    # game_data(), so this lookup is never recorded or checked for mixing.
    data = request_games(request).get(request_game_id(request))
    return page(request, name, _public({
        'csrf': csrf_token(request), 'denoms': _denoms(data), **(context or {}),
    }), status_code=status_code)


def redirect(path):
    return RedirectResponse(path, status_code=303)


def integer(value, label, *, minimum=0, maximum=MAX_AMOUNT):
    try:
        result = int(str(value or '0'))
    except (ValueError, TypeError):
        raise CampaignError(400, f'{label} must be a whole number.')
    if not minimum <= result <= maximum:
        raise CampaignError(400, f'{label} must be between {minimum} and {maximum}.')
    return result


def _roster(request, campaign_id):
    """The campaign's detail, each visible character's ``spec`` with its
    game's pins applied (``spec`` never leaves the server)."""
    service, _ = services(request, campaign_id)
    detail = service.detail(campaign_id, current_uid(request))
    data = campaign_data(request, campaign_id)
    for row in detail['assignments']:
        if row.get('spec') is not None:
            row['spec'] = pinned_spec(row['spec'], data)
            row['hp'] = current_hp(row['spec'], data)
            row['max_hp'] = max_hp(row['spec'], data)
            row['death_state'] = death.effective_state(row['spec'], data)
            row['can_undo_death'] = death.can_undo(row['spec'], data)
            row['subduing'] = row['spec'].ruleset.subduing
            row['subdual'] = row['spec'].subdual_taken
        row['operation_id'] = uuid.uuid4().hex
    return detail


def _default_ruleset(request, data):
    """A new campaign starts from the GM's default preset for ``data``'s game."""
    return default_ruleset(data, request.state.settings_path)


def _gm_presets(request, data):
    """Built-in presets, then the GM's own, for ``data``'s game: buttons
    that fill the rule form."""
    from aose.web.settings_routes import ruleset_for_form
    user = load_user_settings(request.state.settings_path)
    # Full dumps: the form merges a preset over its values, so every rule must
    # be there to reset (OmitWhen leaves some out while off).
    return [{'id': p.id, 'name': p.name, 'builtin': p.builtin,
             'ruleset': ruleset_for_form(p.ruleset, data)}
            for p in all_presets(data, user)]


@router.get('', response_class=HTMLResponse)
async def index(request: Request):
    """The GM's campaigns and the create form for ``?game=`` (default: the
    default game), which posts back to that game's create URL."""
    game_id = query_game(request)
    data = game_data(request, game_id)
    service, _ = services(request, None)
    return render(request, 'campaigns/index', {
        'campaigns': service.list_for(current_uid(request)),
        **_ruleset_view_context(request, _default_ruleset(request, data)),
        'presets': _gm_presets(request, data),
        'create_action': game_url(request, '/campaigns', game_id),
        'magic_item_xp_offered': data.game.xp_awards.magic_item_xp,
    })


@router.post('')
async def create(request: Request):
    """A new campaign in the ``?game=`` game (default: the default game)."""
    game_id = query_game(request)
    data = game_data(request, game_id)
    form = await request.form()
    service, _ = services(request, None)
    ruleset = (ruleset_from_request_form(request, form, data)
               if form.get('ruleset_form') == '1' else _default_ruleset(request, data))
    # Strict Mode and the magic shop are campaign restrictions, posted beside
    # the rule form.
    campaign = service.create(current_uid(request), str(form.get('name', '')), ruleset,
                              strict='strict_mode' in form,
                              no_magic_shop='no_magic_shop' in form,
                              magic_item_xp='magic_item_xp' in form, game=game_id,
                              players_hire_own='players_hire_own' in form)
    return redirect('/campaigns/' + campaign['id'])


@router.get('/events')
async def live_events(request: Request):
    """This tab's live event stream (Server-Sent Events). 204 — which tells
    EventSource to stop retrying — unless the user is in an active campaign."""
    from fastapi.responses import Response, StreamingResponse
    from starlette.concurrency import run_in_threadpool
    from aose.web import live
    uid = current_uid(request)
    if not await run_in_threadpool(live.in_active_campaign, request.app.state.database, uid):
        return Response(status_code=204)
    from aose.characters.access import resolve_access
    database = request.app.state.database
    email = request.session.get('email', '')
    admins = request.app.state.auth_config.admin_emails
    open_public = request.app.state.auth_config.public_open
    games = request_games(request)
    seen: dict[str, bool] = {}

    first = getattr(request.state, 'access', None)
    tier = first.tier if first is not None else None

    def still_allowed() -> bool:
        # Closes on a revoke, a narrower grant or a change of tier (the view
        # the page was built from).
        access = resolve_access(database, email, uid, admin_emails=admins,
                                open_public=open_public)
        return (access is not None and access.tier == tier
                and all(access.covers(g) for g in games.available_ids))

    def shows(item: dict) -> bool:
        # Only this site's (and this grant's) games' campaigns.
        campaign_id = item.get('campaign')
        if not campaign_id:
            return True
        if campaign_id not in seen:
            with database.connect() as conn:
                row = conn.execute('SELECT game FROM campaigns WHERE id = ?', (campaign_id,)).fetchone()
                visible = row is None or games.is_available(row['game'])
                if visible and row is not None and games.is_public_view:
                    from aose.campaigns.footprint import campaign_lacks
                    visible = not campaign_lacks(conn, campaign_id, games)
            seen[campaign_id] = visible
        return seen[campaign_id]

    sub = live.hub_of(request.app).subscribe(uid)
    return StreamingResponse(live.stream(request, sub, still_allowed=still_allowed, shows=shows),
                             media_type='text/event-stream',
                             headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})


@router.get('/receipts', response_class=HTMLResponse)
async def personal_receipts(request: Request):
    _, awards = services(request, None)
    return render(request, 'campaigns/activity', {'entries': awards.personal_history(current_uid(request)),
                                                       'personal': True})


@router.get('/receipts/{operation_id}', response_class=HTMLResponse)
async def receipt(request: Request, operation_id: str):
    service, awards = services(request, None)
    result = awards.receipt(operation_id, current_uid(request))
    can_reverse = False
    try:
        campaign = service.detail(result['campaign_id'], current_uid(request))['campaign']
    except CampaignError:
        pass
    else:
        # A member reads the receipt in its campaign's game (labels, coins).
        campaign_data(request, result['campaign_id'])
        can_reverse = campaign['is_referee'] and campaign['status'] == 'active' and result['kind'] == 'award'
    return render(request, 'campaigns/receipt', {'receipt': result, 'can_reverse': can_reverse,
                                                    'reversal_id': uuid.uuid4().hex})


@router.get('/join/{token}', response_class=HTMLResponse)
async def invitation(request: Request, token: str):
    service, _ = services(request, None)
    return render(request, 'campaigns/join', {**service.invitation(token, current_uid(request)), 'token': token})


@router.post('/join/{token}')
async def join(request: Request, token: str):
    service, _ = services(request, None)
    service.request_join(token, current_uid(request))
    return redirect('/campaigns/join/' + token)


@router.get('/{campaign_id}', response_class=HTMLResponse)
async def campaign(request: Request, campaign_id: str):
    detail = _roster(request, campaign_id)
    if detail['campaign']['status'] == 'active':
        detail['party_stash'] = _party_stash(request, campaign_id).view(campaign_id, current_uid(request))
        detail['retainers_for_hire'] = _retainer_pool(request, campaign_id).offered_count(campaign_id)
        if detail['campaign']['is_referee']:
            # Referee only: pending XP leaks unidentified item values and gem
            # appraisals, so no player payload carries it (spec 7).
            detail.update(_sessions(request, campaign_id).summary(campaign_id, current_uid(request)))
    return render(request, 'campaigns/roster', detail)


def _sessions(request, campaign_id):
    from aose.campaigns.sessions import SessionService
    return SessionService(request.app.state.database, campaign_data(request, campaign_id))


def _open_session_label(request, campaign_id):
    """The open play session's label ("Session 3"), or ''."""
    from aose.campaigns.sessions import open_session
    with request.app.state.database.connect() as conn:
        row = open_session(conn, campaign_id)
    return row['label'] if row is not None else ''


def _party_stash(request, campaign_id):
    from aose.campaigns.party_stash import PartyStashService
    return PartyStashService(request.app.state.database, campaign_data(request, campaign_id))


@router.post('/{campaign_id}/party-stash/identify')
async def party_stash_identify(request: Request, campaign_id: str):
    """Referee only: identify an unidentified thing in the party stash."""
    form = await request.form()
    _party_stash(request, campaign_id).identify(campaign_id, current_uid(request),
                                   str(form.get('instance_id', '')),
                                   integer(form.get('stash_revision'), 'Revision'))
    return redirect(f'/campaigns/{campaign_id}#party-stash')


@router.get('/{campaign_id}/rules', response_class=HTMLResponse)
async def campaign_rules(request: Request, campaign_id: str):
    from aose.models import RuleSet
    from aose.campaigns.policy import grandfather_reasons
    service, _ = services(request, campaign_id)
    detail = service.detail(campaign_id, current_uid(request))
    data = campaign_data(request, campaign_id)
    canonical = RuleSet.model_validate(detail['campaign']['ruleset'])
    for row in detail['assignments']:
        if row.get('rules_overrides') and row.get('spec') is not None:
            spec = pinned_spec(row['spec'], data)
            row['grandfather_reasons'] = grandfather_reasons(spec, spec.ruleset, canonical, data)
    return render(request, 'campaigns/rules', {**detail,
        **_ruleset_view_context(request, canonical),
        'saved': bool(request.query_params.get('saved')),
        'magic_item_xp_offered': data.game.xp_awards.magic_item_xp,
        'rules_summary': ruleset_summary_view(canonical, data,
                                              strict=bool(detail['campaign']['strict_mode']),
                                              no_magic_shop=bool(detail['campaign']['no_magic_shop'])),
        # Only the GM edits the policy, so only the GM gets preset buttons.
        **({'presets': _gm_presets(request, data)} if detail['campaign']['is_referee'] else {}),
    })


@router.post('/{campaign_id}/rules')
async def campaign_rules_save(request: Request, campaign_id: str):
    service, _ = services(request, campaign_id)
    campaign = service.detail(campaign_id, current_uid(request))['campaign']
    if not campaign['is_referee']:
        raise CampaignError(403, 'Only the GM can change campaign rules.')
    form = await request.form()
    data = campaign_data(request, campaign_id)
    # One unit of work: the rule form and the restrictions posted with it.
    # Only the rules can bump rules_revision; restrictions never do.
    with request.app.state.database.transaction():
        service.update_rules(campaign_id, current_uid(request),
            ruleset_from_request_form(request, form, data),
            expected_revision=integer(form.get('rules_revision'), 'Rules revision', minimum=1))
        service.set_strict(campaign_id, current_uid(request), 'strict_mode' in form)
        service.set_no_magic_shop(campaign_id, current_uid(request), 'no_magic_shop' in form)
        service.set_magic_item_xp(campaign_id, current_uid(request), 'magic_item_xp' in form)
        service.set_players_hire_own(campaign_id, current_uid(request), 'players_hire_own' in form)
        # The session flow's settings, when the form carries them.
        if 'xp_division' in form:
            service.set_xp_division(campaign_id, current_uid(request), str(form.get('xp_division')))
        if 'monster_xp_timing' in form:
            service.set_monster_xp_timing(campaign_id, current_uid(request), str(form.get('monster_xp_timing')))
    return redirect(f'/campaigns/{campaign_id}/rules?saved=1')


@router.post('/{campaign_id}/characters/new')
async def new_character(request: Request, campaign_id: str):
    service, _ = services(request, campaign_id)
    policy = service.creation_rules(campaign_id, current_uid(request))
    if not request_games(request).is_available(policy['game']):
        raise CampaignError(404, UNAVAILABLE_GAME_MESSAGE)
    request.session['campaign_wizard_start'] = campaign_id
    return redirect(f'/wizard/new?campaign_id={campaign_id}')


@router.post('/{campaign_id}/invitations')
async def invite(request: Request, campaign_id: str):
    service, _ = services(request, campaign_id)
    result = service.invite(campaign_id, current_uid(request))
    return render(request, 'campaigns/invitation', {'campaign_id': campaign_id,
        'invitation': result, 'invitation_path': '/campaigns/join/' + result['token'],
        'invitation_url': str(request.url_for('invitation', token=result['token']))})


@router.post('/{campaign_id}/invitations/{invitation_id}/revoke')
async def revoke(request: Request, campaign_id: str, invitation_id: str):
    service, _ = services(request, campaign_id)
    service.revoke_invitation(campaign_id, current_uid(request), invitation_id)
    return redirect('/campaigns/' + campaign_id)


@router.post('/{campaign_id}/requests/{request_id}/{decision}')
async def review_join(request: Request, campaign_id: str, request_id: str, decision: str):
    if decision not in ('approve', 'decline'):
        raise HTTPException(404)
    service, _ = services(request, campaign_id)
    service.review_join(campaign_id, current_uid(request), request_id, decision == 'approve')
    return redirect('/campaigns/' + campaign_id)


@router.post('/{campaign_id}/characters/{assignment_id}/sharing')
async def sharing(request: Request, campaign_id: str, assignment_id: str):
    service, _ = services(request, campaign_id)
    form = await request.form()
    service.set_sharing(campaign_id, current_uid(request), assignment_id, form.get('shared') == '1')
    return redirect('/campaigns/' + campaign_id)


@router.post('/{campaign_id}/characters/{assignment_id}/grant-roll-modifier')
async def grant_roll_modifier(request: Request, campaign_id: str, assignment_id: str):
    """Referee only: the modifier on the character's grant rolls (a Rune
    Granted roll, DPB p92) that Strict Mode applies (A83)."""
    service, _ = services(request, campaign_id)
    form = await request.form()
    try:
        modifier = int(str(form.get('modifier', '')).strip())
    except ValueError:
        raise CampaignError(400, 'The modifier runs from −2 to +2.')
    service.set_grant_roll_modifier(campaign_id, current_uid(request), assignment_id, modifier)
    return redirect(f'/campaigns/{campaign_id}/characters/{assignment_id}')


@router.post('/{campaign_id}/characters/{assignment_id}/withdraw')
async def withdraw(request: Request, campaign_id: str, assignment_id: str):
    # No game data: a character can leave a campaign whose game isn't loaded.
    service = _campaign_service(request)
    _withdraw_target(service.detail(campaign_id, current_uid(request)), assignment_id)
    form = await request.form()
    if form.get('confirm_exit') != 'yes':
        raise CampaignError(400, 'Confirm this danger action before removing the character from its campaign.')
    service.withdraw(campaign_id, current_uid(request), assignment_id)
    return redirect('/campaigns/' + campaign_id)


@router.get('/{campaign_id}/characters/{assignment_id}/withdraw', response_class=HTMLResponse)
async def withdraw_confirmation(request: Request, campaign_id: str, assignment_id: str):
    detail = _roster(request, campaign_id)
    target = _withdraw_target(detail, assignment_id)
    return render(request, 'campaigns/leave', {'campaign': detail['campaign'],
        'character': target, 'action': f'/campaigns/{campaign_id}/characters/{assignment_id}/withdraw'})


def _withdraw_target(detail, assignment_id):
    """The assignment in a campaign ``detail`` that the viewer may withdraw."""
    target = next((r for r in detail['assignments'] if r['id'] == assignment_id), None)
    if target is None:
        raise CampaignError(404, 'Character not found.')
    if not (target['is_owner'] or detail['campaign']['is_referee']):
        raise CampaignError(403, 'Only the character owner or GM can remove this assignment.')
    return target


@router.get('/{campaign_id}/characters/{assignment_id}', response_class=HTMLResponse)
async def character(request: Request, campaign_id: str, assignment_id: str):
    service, awards = services(request, campaign_id)
    result = service.sheet(campaign_id, current_uid(request), assignment_id)
    referee = result['assignment']['can_manage']
    # The character's own game, its pins applied (as on its own sheet).
    data = game_data(request, result['spec'])
    spec = pinned_spec(result['spec'], data)
    # Build only from the allowlisted projection; private fields never reach Jinja.
    # Only the referee sees unidentified magic items for what they are.
    sheet = build_sheet(spec, data, reveal=referee,
                        strict=service.strict_for_campaign(campaign_id))
    projected = spec
    if not referee:
        from aose.engine.identify import disguise
        projected, _ = disguise(projected, data)
    if request.query_params.get('print') == '1':
        return HTMLResponse(render_print_sheet(sheet, game=data.game, auto_print=False,
                                              campaign_view=True, projected_spec=projected))
    readonly_html = render_print_sheet(sheet, game=data.game, auto_print=False,
                                      campaign_view=True, projected_spec=projected)
    unidentified = (awards.unidentified(campaign_id, current_uid(request), assignment_id)
                    if referee else [])
    for item in unidentified:   # one single-use operation per Identify form
        item['operation_id'] = uuid.uuid4().hex
    # Training rule: classes awaiting training, with one operation id per form.
    training = ([{**adv.model_dump(mode='json'), 'operation_id': uuid.uuid4().hex,
                  'abandon_id': uuid.uuid4().hex}
                 for adv in sheet.advancement if adv.training_required] if referee else [])
    # Strongholds (PB p123-127): the referee records, removes or waives
    # engineers; one operation id per form. Notes are never sent.
    ops = ('record', 'remove', 'waive', 'approve', 'withdraw', 'advance', 'delivery', 'abandon')
    strongholds = ([{'instance_id': c.instance_id, 'name': c.name, 'status': c.status,
                     'site': c.site, 'engineers_waived': c.engineers_waived,
                     'value_gp': c.estimate.value_gp, 'price_gp': c.estimate.price_gp,
                     'engineers': c.estimate.engineers, 'days': c.estimate.days,
                     'approval': c.approval.model_dump(mode='json') if c.approval else None,
                     'progress': c.progress.model_dump(mode='json') if c.progress else None,
                     'construction': c.construction.model_dump(mode='json') if c.construction else None,
                     **{f'{op}_id': uuid.uuid4().hex for op in ops}}
                    for c in (sheet.strongholds.cards if sheet.strongholds else [])]
                   if referee else [])
    below_level = (sheet.strongholds.below_level if referee and sheet.strongholds else '')
    # Hired specialists (PB p120): the referee sets a negotiated wage; one
    # operation id per form. Notes are never sent.
    specialists = ([{'instance_id': r.instance_id, 'label': r.label, 'count': r.count,
                     'per': r.per, 'wage_gp': r.wage_gp, 'book_wage_gp': r.book_wage_gp,
                     'negotiated': r.negotiated, 'project_name': r.project_name,
                     'operation_id': uuid.uuid4().hex, 'clear_id': uuid.uuid4().hex}
                    for r in (sheet.specialists.rows if sheet.specialists else []) if r.known]
                   if referee else [])
    # Retainers (OSE Advanced, Wages and Upkeep): the referee sets their fee a
    # day and share of treasure; one operation id per form.
    # The referee alone promotes a townsfolk (A97; DPB p135), setting its new
    # terms in the same act: the classes it may take, one operation id.
    from aose.engine import retainers as retainers_engine
    hired = {r.id: r for r in spec.retainers}

    def promote_options(rid):
        r = hired.get(rid)
        if r is None or not retainers_engine.referee_promotes(r, data):
            return []
        return [{'id': cid, 'name': data.classes[cid].name}
                for cid in sorted(retainers_engine.promotion_class_ids(r, spec, data),
                                  key=lambda c: data.classes[c].name)]
    retainers = ([{'id': r.id, 'name': r.name, 'descriptor': r.descriptor, 'wage_gp': r.wage_gp,
                   'share': r.share, 'terms_text': r.terms_text, 'offer': r.offer, 'monster': r.monster,
                   'operation_id': uuid.uuid4().hex,
                   'promote_options': promote_options(r.id), 'promote_id': uuid.uuid4().hex}
                  for r in (sheet.companions.retainers if sheet.companions else [])]
                 if referee else [])
    # The referee's grant-roll modifier (A83), for a character whose classes
    # make grant rolls; the label is the roll's name, from data.
    roll_names = list(dict.fromkeys(gr.name for e in spec.classes
                                    if (cls := data.classes.get(e.class_id))
                                    for gr in cls.grant_rolls))
    grant_roll = ({'label': ' / '.join(roll_names),
                   'modifier': service.grant_roll_modifier_for_character(result['character']['id'])}
                  if referee and roll_names else None)
    return render(request, 'campaigns/character', {'campaign_id': campaign_id,
        'character': result['character'], 'assignment_id': assignment_id,
        'grant_roll': grant_roll,
        'sheet_html': readonly_html, 'is_referee': referee, 'unidentified': unidentified,
        'training': training, 'strongholds': strongholds, 'stronghold_below_level': below_level,
        'specialists': specialists, 'retainers': retainers,
        **(_research_page(spec, data) if referee else
           {'custom_spells': [], 'research_failure': None, 'research_project': None}),
        'strict': service.strict_for_campaign(campaign_id)})


def _research_page(spec, data) -> dict:
    """The referee's "Spell research" data (3r): the player's own spells with
    one operation id per ruling form (the projection never carries the
    referee's note), the game's failure die and minimum, and the project
    under way."""
    from aose.engine import research as _research
    from aose.engine.custom_spells import in_research, learned, max_level, written
    custom = []
    for cs in spec.custom_spells:
        cls = data.classes.get(cs.class_id)
        custom.append({**full_dump(cs, mode='json', exclude={'referee_note'}),
                       'class_name': cls.name if cls else cs.class_id,
                       'max_level': max_level(cls) if cls else cs.level,
                       'learned': learned(spec, cs), 'researching': in_research(spec, cs.id),
                       'written': written(spec, cs),
                       'approve_id': uuid.uuid4().hex, 'decline_id': uuid.uuid4().hex})
    failure = data.game.research.failure
    project = _research.active(spec)
    project_view = None
    if project is not None:
        from aose.sheet.research_view import research_panel
        panel = research_panel(spec, data, in_campaign=True)
        view = panel.project if panel else None
        project_view = {'title': view.title if view else project.spell_ids[0],
                        'class_name': view.class_name if view else project.class_id,
                        'weeks_done': project.weeks_done, 'weeks': project.weeks,
                        'gp_paid': project.gp_paid, 'gp': project.gp}
    return {'custom_spells': custom,
            'research_failure': {'die': failure.die, 'minimum': failure.fail_at_or_below},
            'research_project': project_view}


@router.post('/{campaign_id}/characters/{assignment_id}/research')
async def research(request: Request, campaign_id: str, assignment_id: str):
    """Referee only: approve a player's new spell (its level, failure chance
    and a note) or decline it (with a note)."""
    _, awards = services(request, campaign_id)
    form = await request.form()
    raw_level = str(form.get('level', '')).strip()
    raw_failure = str(form.get('failure', '')).strip()
    result = awards.research(campaign_id, current_uid(request), assignment_id,
        str(form.get('custom_id', '')), str(form.get('action', '')),
        integer(form.get('revision'), 'Revision', minimum=1), str(form.get('operation_id', '')),
        level=None if raw_level == '' else integer(raw_level, 'Level', minimum=1, maximum=9),
        fail_at_or_below=None if raw_failure == '' else integer(
            raw_failure, 'Failure', minimum=1, maximum=1000),
        note=str(form.get('note', '')), reason=str(form.get('reason', '')))
    return redirect('/campaigns/receipts/' + result['id'])


@router.post('/{campaign_id}/characters/{assignment_id}/identify')
async def identify(request: Request, campaign_id: str, assignment_id: str):
    _, awards = services(request, campaign_id)
    form = await request.form()
    result = awards.identify(campaign_id, current_uid(request), assignment_id,
        str(form.get('instance_id', '')), integer(form.get('revision'), 'Revision', minimum=1),
        str(form.get('operation_id', '')), reason=str(form.get('reason', '')))
    return redirect('/campaigns/receipts/' + result['id'])


@router.post('/{campaign_id}/characters/{assignment_id}/training')
async def training(request: Request, campaign_id: str, assignment_id: str):
    """Referee only: start, re-time or abandon a character's training."""
    _, awards = services(request, campaign_id)
    form = await request.form()
    raw_weeks = str(form.get('weeks', '')).strip()
    weeks = integer(raw_weeks, 'Weeks', minimum=1, maximum=52) if raw_weeks else None
    result = awards.training(campaign_id, current_uid(request), assignment_id,
        str(form.get('class_id', '')), str(form.get('action', '')),
        integer(form.get('revision'), 'Revision', minimum=1), str(form.get('operation_id', '')),
        weeks=weeks, mentor=str(form.get('method', 'mentor')) != 'alone',
        mentor_name=str(form.get('mentor_name', '')), reason=str(form.get('reason', '')))
    return redirect('/campaigns/receipts/' + result['id'])


@router.post('/{campaign_id}/characters/{assignment_id}/stronghold')
async def stronghold(request: Request, campaign_id: str, assignment_id: str):
    """Referee only: approve or withdraw a plan, advance, re-time or abandon
    building, record a stronghold as built, remove it, or waive its engineers."""
    _, awards = services(request, campaign_id)
    form = await request.form()
    raw = str(form.get('waived', '')).strip().lower()
    waived = None if raw == '' else raw in ('1', 'true', 'on', 'yes')
    months = str(form.get('delivery_months', '')).strip()
    result = awards.stronghold(campaign_id, current_uid(request), assignment_id,
        str(form.get('stronghold_id', '')), str(form.get('action', '')),
        integer(form.get('revision'), 'Revision', minimum=1), str(form.get('operation_id', '')),
        waived=waived, reason=str(form.get('reason', '')),
        delivery_months=None if months == '' else integer(months, 'Delivery months', maximum=60),
        buy=str(form.get('buy', '')).strip().lower() in ('1', 'true', 'on', 'yes'))
    return redirect('/campaigns/receipts/' + result['id'])


@router.post('/{campaign_id}/characters/{assignment_id}/specialist')
async def specialist(request: Request, campaign_id: str, assignment_id: str):
    """Referee only: set a hire's negotiated wage, or clear it (blank) back
    to the book's."""
    _, awards = services(request, campaign_id)
    form = await request.form()
    raw = str(form.get('wage_gp', '')).strip()
    wage = None if raw == '' else integer(raw, 'Wage')
    result = awards.specialist(campaign_id, current_uid(request), assignment_id,
        str(form.get('instance_id', '')), integer(form.get('revision'), 'Revision', minimum=1),
        str(form.get('operation_id', '')), wage_gp=wage, reason=str(form.get('reason', '')))
    return redirect('/campaigns/receipts/' + result['id'])


@router.post('/{campaign_id}/characters/{assignment_id}/retainer-terms')
async def retainer_terms(request: Request, campaign_id: str, assignment_id: str):
    """Referee only: set a retainer's fee (gp a day) and share of treasure,
    or, in a game with wage offers (DPB p135), its ``offer``."""
    _, awards = services(request, campaign_id)
    form = await request.form()
    by_offer = 'offer' in form
    result = awards.retainer_terms(campaign_id, current_uid(request), assignment_id,
        str(form.get('retainer_id', '')), integer(form.get('revision'), 'Revision', minimum=1),
        str(form.get('operation_id', '')),
        wage_gp=None if by_offer else integer(form.get('wage_gp'), 'Fee'),
        share=str(form.get('share', '')), reason=str(form.get('reason', '')),
        offer=str(form.get('offer', '')) if by_offer else None)
    return redirect('/campaigns/receipts/' + result['id'])


@router.post('/{campaign_id}/characters/{assignment_id}/retainer-promote')
async def retainer_promote(request: Request, campaign_id: str, assignment_id: str):
    """Referee only (A97): promote a townsfolk to a class and set its new
    terms, by ``offer`` in a game with wage offers, else fee and share."""
    _, awards = services(request, campaign_id)
    form = await request.form()
    by_offer = 'offer' in form
    result = awards.retainer_promote(campaign_id, current_uid(request), assignment_id,
        str(form.get('retainer_id', '')), integer(form.get('revision'), 'Revision', minimum=1),
        str(form.get('operation_id', '')), class_id=str(form.get('class_id', '')),
        offer=str(form.get('offer', '')) if by_offer else None,
        wage_gp=None if by_offer else integer(form.get('wage_gp'), 'Fee'),
        share=str(form.get('share', '')), reason=str(form.get('reason', '')))
    return redirect('/campaigns/receipts/' + result['id'])


@router.post('/{campaign_id}/characters/{assignment_id}/hp')
async def health(request: Request, campaign_id: str, assignment_id: str):
    _, awards = services(request, campaign_id)
    form = await request.form()
    result = awards.health(campaign_id, current_uid(request), assignment_id,
        str(form.get('action', '')), integer(form.get('amount'), 'HP'),
        integer(form.get('revision'), 'Revision', minimum=1), str(form.get('operation_id', '')),
        reason=str(form.get('reason', '')))
    return redirect('/campaigns/receipts/' + result['id'])


@router.post('/{campaign_id}/members/{member_id}/remove')
async def remove_member(request: Request, campaign_id: str, member_id: str):
    service = _campaign_service(request)   # no game data (see _campaign_service)
    service.remove_member(campaign_id, current_uid(request), member_id)
    return redirect('/campaigns/' + campaign_id)


@router.post('/{campaign_id}/leave')
async def leave(request: Request, campaign_id: str):
    service = _campaign_service(request)   # no game data (see _campaign_service)
    service.detail(campaign_id, current_uid(request))
    form = await request.form()
    if form.get('confirm_exit') != 'yes':
        raise CampaignError(400, 'Confirm this danger action before leaving the campaign.')
    service.leave(campaign_id, current_uid(request))
    return redirect('/campaigns')


@router.get('/{campaign_id}/leave', response_class=HTMLResponse)
async def leave_confirmation(request: Request, campaign_id: str):
    detail = _roster(request, campaign_id)
    return render(request, 'campaigns/leave', {'campaign': detail['campaign'],
        'character': None, 'action': f'/campaigns/{campaign_id}/leave'})


_LOCAL_NEXT = re.compile(r'^/character/[A-Za-z0-9_-]{1,128}$')


@router.post('/{campaign_id}/name')
async def rename(request: Request, campaign_id: str):
    form = await request.form()
    service, _ = services(request, campaign_id)
    service.rename(campaign_id, current_uid(request), str(form.get('name', '')))
    target = str(form.get('next', ''))
    return redirect(target if _LOCAL_NEXT.fullmatch(target) else '/campaigns/' + campaign_id)


@router.post('/{campaign_id}/archive')
async def archive(request: Request, campaign_id: str):
    service = _campaign_service(request)   # no game data (see _campaign_service)
    service.archive(campaign_id, current_uid(request))
    # A campaign whose game is off here: back to the list, where its exits are
    # (its page opens only while the pack is loaded, A89).
    if not request_games(request).is_available(service.game_of(campaign_id, current_uid(request))):
        return redirect('/campaigns')
    return redirect('/campaigns/' + campaign_id)


@router.post('/{campaign_id}/nominations')
async def nominate(request: Request, campaign_id: str):
    service, _ = services(request, campaign_id)
    form = await request.form()
    service.nominate(campaign_id, current_uid(request), str(form.get('member_id', '')))
    return redirect('/campaigns/' + campaign_id)


@router.post('/{campaign_id}/nominations/{nomination_id}/{decision}')
async def respond_nomination(request: Request, campaign_id: str, nomination_id: str, decision: str):
    service, _ = services(request, campaign_id)
    if decision == 'cancel':
        service.cancel_nomination(campaign_id, current_uid(request), nomination_id)
    elif decision in ('accept', 'decline'):
        service.respond_nomination(campaign_id, current_uid(request), nomination_id, decision == 'accept')
    else:
        raise HTTPException(404)
    return redirect('/campaigns/' + campaign_id)


@router.get('/{campaign_id}/activity', response_class=HTMLResponse)
async def activity(request: Request, campaign_id: str):
    service, awards = services(request, campaign_id)
    campaign = service.detail(campaign_id, current_uid(request))['campaign']
    return render(request, 'campaigns/activity', {'campaign': campaign,
        'entries': awards.history(campaign_id, current_uid(request)), 'personal': False})


@router.get('/{campaign_id}/rolls', response_class=HTMLResponse)
async def rolls(request: Request, campaign_id: str):
    """The campaign's dice log: rolls made for everyone, and for the referee
    the rolls made for their eyes only (aose/campaigns/rolls.py)."""
    from aose.campaigns.rolls import RollLogService
    campaign_data(request, campaign_id)     # members only; records the game for labels
    return render(request, 'campaigns/rolls',
                  RollLogService(request.app.state.database).view(campaign_id, current_uid(request)))


def _award_context(request, campaign_id, selected=None, *, picker=False, stash=False):
    """The referee's award pages. ``selected`` holds the ticked characters'
    assignment ids; ``stash`` says the party stash is a recipient too (it may
    be the only one)."""
    detail = _roster(request, campaign_id)
    if not detail['campaign']['is_referee']:
        raise CampaignError(403, 'Only the referee can grant awards.')
    if detail['campaign']['status'] != 'active':
        raise CampaignError(409, 'This campaign is archived.')
    rows = detail['assignments']
    if selected is not None:
        if len(selected) != len(set(selected)) or not (selected or stash):
            raise CampaignError(400, 'Select each recipient once.')
        ids = {r['id'] for r in rows}
        if not set(selected) <= ids:
            raise CampaignError(404, 'Character not found')
        rows = [r for r in rows if r['id'] in selected]
    context = {'campaign': detail['campaign'], 'recipients': rows, 'stash': bool(stash)}
    if picker:
        # One catalog for the whole page (class-blind); each recipient's own
        # class allowance marks what that character cannot use.
        data = campaign_data(request, campaign_id)
        catalog = acquire.catalog(data, acquire.award_context(
            RuleSet.model_validate(detail['campaign']['ruleset']), data))
        shop_ids = [item.id for category in catalog.shop for item in category.items]
        for row in rows:
            row['not_usable'] = _not_usable(row.get('spec'), shop_ids, data)
        context['acquisition'] = catalog.model_dump(mode='json')
    for row in rows:
        # Each character's retainers, with the share of treasure they are owed
        # (OSE Advanced, Shares of Treasure): they may share the coin pool.
        spec = row.get('spec')
        row['retainers'] = ([{'id': r.id, 'name': r.spec.name or 'Retainer', 'share': r.share,
                              'alive': not death.is_dead(r.spec, campaign_data(request, campaign_id))}
                             for r in spec.retainers] if spec is not None else [])
    return context


def _not_usable(spec, item_ids, data):
    """Catalog ids the recipient's classes may not equip. ``spec`` is a
    roster spec (``_roster``: its game's pins applied)."""
    if spec is None:
        return []
    classes = proficiency.equipment_profiles(spec, data)
    from aose.engine.features import kindred_bar
    gates = proficiency.gear_gates(classes, data, spec.ruleset, bar=kindred_bar(spec, data))
    return [i for i in item_ids
            if not shop.class_allows(data.items[i], gates["allowed_weapons"],
                                     gates["allowed_armor"], gates["allow_shields"])]


def _packages(request, campaign_id):
    from aose.campaigns.packages import PackagesService
    return PackagesService(request.app.state.database, campaign_data(request, campaign_id))


def _award_package(request, context, campaign_id, package_id):
    """Attach the treasure package an award is made from (referee checks have
    already run in ``_award_context``). ``package_target`` names the lot the
    package's lines start in: the stash when ticked, else the first character."""
    package_id = str(package_id or '')
    context['package'] = (_packages(request, campaign_id).get(campaign_id, current_uid(request), package_id)
                          if package_id else None)
    recipients = context['recipients']
    context['package_target'] = ('stash' if context.get('stash') else
                                 recipients[0]['id'] if recipients else None)
    return context


@router.get('/{campaign_id}/awards/new', response_class=HTMLResponse)
async def award_new(request: Request, campaign_id: str):
    context = _award_context(request, campaign_id)
    haul_id = request.query_params.get('haul')
    if haul_id:
        # "Divide this treasure" (Treasure XP): the select step carries the
        # haul through to the allocation page as a hidden field.
        haul = _xp(request, campaign_id).get(campaign_id, current_uid(request), haul_id)
        context['divide_haul'] = {'id': haul['id'], 'name': haul['name']}
    return render(request, 'campaigns/award_select',
                  _award_package(request, context, campaign_id, request.query_params.get('package')))


@router.post('/{campaign_id}/awards/allocate', response_class=HTMLResponse)
async def award_allocate(request: Request, campaign_id: str):
    form = await request.form()
    context = _award_context(request, campaign_id, form.getlist('recipient'), picker=True,
                             stash=_stash_ticked(form))
    # Treasure XP: who helped recover what this award hands out (PCs and
    # retainers), ticked by default for the characters receiving it.
    context['participants'] = _xp(request, campaign_id).participants(campaign_id, current_uid(request))['participants']
    context['default_finders'] = _default_finders(request, campaign_id, context)
    haul_id = str(form.get('haul', ''))
    if haul_id:
        # Divide a treasure recorded by hand: its coins fill the pool and the
        # award makes no second haul ("Record as found treasure" is off).
        haul = _xp(request, campaign_id).get(campaign_id, current_uid(request), haul_id)
        coins: dict[str, int] = {}
        for entry in haul['entries']:
            if entry['kind'] == 'coins':
                for denom, amount in entry['coins'].items():
                    coins[denom] = coins.get(denom, 0) + amount
        context['divide_haul'] = {'id': haul['id'], 'name': haul['name'], 'coins': coins,
                                  'divided': bool(haul['divided_operation_id']),
                                  'found': bool(haul['found_operation_id'])}
    return render(request, 'campaigns/award_allocate',
                  _award_package(request, context, campaign_id, form.get('package')))


def _default_finders(request, campaign_id, context):
    """Who the treasure finders tick by default: the open session's attendance
    (present or PC along) that earns XP, else every recipient and their
    XP-earning retainers."""
    from aose.campaigns.sessions import open_session
    people = context['participants']
    with request.app.state.database.connect() as conn:
        row = open_session(conn, campaign_id)
    if row is not None:
        attending = {k for k, v in json.loads(row['attendance']).items() if v in ('present', 'pc_along')}
        return [p['key'] for p in people if p['key'] in attending and p['earns_xp']]
    chosen = {r['id'] for r in context['recipients']}
    return [p['key'] for p in people if p['assignment_id'] in chosen and p['earns_xp']]


def _stash_ticked(form):
    return str(form.get('stash', '')) == '1'


def _allocations(request, form, rows, denoms, stash=False):
    """The allocation form as service allocations: one per ticked character,
    plus the party stash's ``{coins, grants}`` (None when it isn't ticked).
    XP divides across characters only; a coin pool counts the stash as a share.
    ``denoms`` are the campaign's coins (``_denoms``)."""
    if not rows and not stash:
        raise CampaignError(400, 'Select each recipient once.')
    count = len(rows)
    mode = str(form.get('xp_mode', 'each'))
    if mode not in ('each', 'party', 'individual'):
        raise CampaignError(400, 'Choose an XP allocation mode.')
    base = integer(form.get('xp_amount'), 'Base XP')
    if not rows and base:
        raise CampaignError(400, "The party stash can't take XP.")
    xp = {}
    for row in rows:
        aid = row['id']
        xp[aid] = (integer(form.get('xp_' + aid), row['name'] + ' XP') if mode == 'individual'
                   else base if mode == 'each' else base // count + integer(
                       form.get('xp_extra_' + aid), row['name'] + ' remainder'))
    if rows and mode == 'party' and sum(xp.values()) != base:
        raise CampaignError(400, f'Assign all {base % count} remaining XP using the remainder fields.')
    coin_mode = str(form.get('coin_mode', 'each'))
    if coin_mode not in ('each', 'pool'):
        raise CampaignError(400, 'Choose a coin allocation mode.')
    # Odd coins in a pool: 'stash' puts them in the party stash, 'assign'
    # (the default when the form doesn't say) asks for them by hand.
    odd_coins = str(form.get('odd_coins') or 'assign')
    if odd_coins not in ('stash', 'assign'):
        raise CampaignError(400, 'Choose where odd coins go: the party stash or by hand.')
    # Coin shares: each character, then the stash (key 'stash', never an assignment id).
    shares = [(row['id'], row['id']) for row in rows] + ([('stash', 'stash')] if stash else [])
    coins = {key: {} for key, _ in shares}
    # Retainers' shares of the treasure (OSE Advanced, Shares of Treasure):
    # the page fills each retainer's coins from its share and the referee may
    # raise or lower them (``coin_ret_<denom>_<assignment>_<retainer>``). They
    # come off the top: only the rest is divided between the characters (and
    # the stash), or, per recipient, each character still gets the amount.
    retainer_coins = {}
    for row in rows:
        spec = row.get('spec')
        for r in (spec.retainers if spec is not None else []):
            retainer_coins[(row['id'], r.id)] = {}
    for denom in denoms:
        amount = integer(form.get('coin_' + denom), denom.upper())
        taken = 0
        for (aid, rid), held in retainer_coins.items():
            n = integer(form.get(f'coin_ret_{denom}_{aid}_{rid}'), denom.upper() + " retainer's share")
            if n:
                held[denom] = n
                taken += n
        if coin_mode == 'pool' and taken > amount:
            raise CampaignError(400, f"The retainers' shares come to {taken} {denom.upper()}, "
                                     f"more than the {amount} in the pool.")
        rest = amount - taken if coin_mode == 'pool' else amount
        for key, suffix in shares:
            coins[key][denom] = (rest if coin_mode == 'each' else rest // len(shares) + integer(
                form.get(f'coin_extra_{denom}_{suffix}'), denom.upper() + ' remainder'))
        given = sum(c.get(denom, 0) for key, c in coins.items() if key != 'stash' or stash)
        if coin_mode == 'pool' and odd_coins == 'stash' and given < rest:
            # Odd coins go to the party stash (created as a recipient if needed).
            coins.setdefault('stash', {})
            coins['stash'][denom] = coins['stash'].get(denom, 0) + rest - given
        elif coin_mode == 'pool' and given != rest:
            raise CampaignError(400, f'Assign all {rest % len(shares)} remaining {denom.upper()} coins.')
    allocations = [{'assignment_id': row['id'], 'xp': xp[row['id']], 'coins': coins[row['id']],
                    'grants': _lot(form.get('lines_' + row['id']), row['name']),
                    **({'retainer_coins': mine} if (mine := {
                        rid: c for (aid, rid), c in retainer_coins.items() if aid == row['id'] and c})
                       else {})}
                   for row in rows]
    stash_allocation = ({'coins': coins['stash'], 'grants': _lot(form.get('lines_stash'), 'Party stash')}
                        if stash else {'coins': coins['stash'], 'grants': []} if 'stash' in coins else None)
    return allocations, stash_allocation


def _lot(value, name):
    """A recipient's pending lot: the JSON list of acquisition lines the award
    page posts. Every refusal names the recipient it belongs to (a character
    or the "Party stash")."""
    try:
        entries = json.loads(str(value or '[]'))
    except ValueError:
        raise CampaignError(400, f'{name}: the item list could not be read; reload the page.') from None
    if not isinstance(entries, list):
        raise CampaignError(400, f'{name}: the item list could not be read; reload the page.')
    lines = []
    for index, entry in enumerate(entries, 1):
        if isinstance(entry, dict):
            entry.setdefault('identified', False)  # awards arrive unidentified unless marked
        try:
            line = AcquisitionLine.model_validate(entry)
        except ValidationError as error:
            first = error.errors()[0]
            field = '.'.join(str(p) for p in first['loc'])
            raise CampaignError(400, f"{name}: item {index}{' ' + field if field else ''}: {first['msg']}.") from None
        lines.append(line.model_dump(mode='json', exclude_defaults=True))
    return lines


@router.post('/{campaign_id}/awards/preview')
async def award_preview(request: Request, campaign_id: str):
    form = await request.form()
    stash = _stash_ticked(form)
    context = _award_context(request, campaign_id, form.getlist('recipient'), stash=stash)
    denoms = _denoms(campaign_data(request, campaign_id))
    try:
        allocations, stash_allocation = _allocations(request, form, context['recipients'], denoms, stash)
        _, awards = services(request, campaign_id)
        pending = ({'name': str(form.get('treasure_name', '')),
                    'participants': form.getlist('treasure_participant')}
                   if str(form.get('treasure_xp', '')) == '1' else None)
        result = awards.preview(campaign_id, current_uid(request), allocations,
                                str(form.get('session_label', '')), str(form.get('reason', '')),
                                stash=stash_allocation, package_id=str(form.get('package', '')) or None,
                                pending_treasure=pending, divide_haul=str(form.get('haul', '')) or None)
    except CampaignError as error:
        if error.status != 400:
            raise
        # A refused allocation is a plain error, not a page: the app toasts it
        # and the allocation page keeps every pending lot and entry.
        raise HTTPException(400, str(error), headers={'Cache-Control': 'private, no-store'}) from error
    return redirect(f'/campaigns/{campaign_id}/awards/' + result['id'])


@router.get('/{campaign_id}/awards/{operation_id}', response_class=HTMLResponse)
async def preview(request: Request, campaign_id: str, operation_id: str):
    _, awards = services(request, campaign_id)
    result = awards.get_preview(campaign_id, current_uid(request), operation_id)
    package = result.get('package')
    if package and package['leftovers'].get('lines'):
        # true names: the preview is the referee's own page
        package['leftovers']['names'] = awards._grant_summaries(package['leftovers']['lines'])
    return render(request, 'campaigns/preview', {'preview': result})


@router.post('/{campaign_id}/awards/{operation_id}/confirm')
async def confirm(request: Request, campaign_id: str, operation_id: str):
    _, awards = services(request, campaign_id)
    form = await request.form()
    result = awards.confirm(campaign_id, current_uid(request), operation_id,
                            save_leftovers=str(form.get('save_leftovers', '')) == '1')
    return redirect('/campaigns/receipts/' + result['id'])


@router.post('/{campaign_id}/awards/{operation_id}/reverse')
async def reverse(request: Request, campaign_id: str, operation_id: str):
    _, awards = services(request, campaign_id)
    form = await request.form()
    result = awards.reverse(campaign_id, current_uid(request), operation_id,
                            str(form.get('reversal_id', '')))
    return redirect('/campaigns/receipts/' + result['id'])


# ── treasure packages (referee only) ────────────────────────────────────────

def _package_campaign(request, campaign_id):
    """The campaign a package page belongs to; the referee of an active one only."""
    service, _ = services(request, campaign_id)
    campaign = service.detail(campaign_id, current_uid(request))['campaign']
    if not campaign['is_referee']:
        raise CampaignError(403, 'Only the referee can manage treasure packages.')
    if campaign['status'] != 'active':
        raise CampaignError(409, 'This campaign is archived.')
    return campaign


def _package_editor(request, campaign_id, package=None):
    campaign = _package_campaign(request, campaign_id)
    data = campaign_data(request, campaign_id)
    catalog = acquire.catalog(data, acquire.award_context(RuleSet.model_validate(campaign['ruleset']), data))
    return render(request, 'campaigns/package_edit', {
        'campaign': campaign, 'package': package, 'acquisition': catalog.model_dump(mode='json')})


def _package_fields(form, denoms):
    """The editor form as ``PackagesService`` keyword arguments; ``denoms``
    are the campaign's coins (``_denoms``)."""
    coins = {}
    for denom in denoms:
        amount = integer(form.get('coin_' + denom), denom.upper())
        if amount:
            coins[denom] = amount
    return {'name': str(form.get('name', '')), 'note': str(form.get('note', '')),
            'xp': integer(form.get('xp'), 'Base XP'), 'coins': coins,
            'lines': _lot(form.get('lines'), 'Package'), 'keep': str(form.get('keep', '')) == '1'}


def _refused_as_toast(error):
    """A refused save is a plain error, not a page: the app toasts it and the
    editor keeps every entry and line."""
    if error.status != 400:
        raise error
    raise HTTPException(400, str(error), headers={'Cache-Control': 'private, no-store'}) from error


@router.get('/{campaign_id}/packages', response_class=HTMLResponse)
async def packages(request: Request, campaign_id: str):
    shelves = _packages(request, campaign_id).list(campaign_id, current_uid(request))
    return render(request, 'campaigns/packages',
                  {'campaign': _package_campaign(request, campaign_id), **shelves})


@router.get('/{campaign_id}/packages/new', response_class=HTMLResponse)
async def package_new(request: Request, campaign_id: str):
    return _package_editor(request, campaign_id)


@router.get('/{campaign_id}/packages/{package_id}', response_class=HTMLResponse)
async def package_edit(request: Request, campaign_id: str, package_id: str):
    package = _packages(request, campaign_id).get(campaign_id, current_uid(request), package_id)
    return _package_editor(request, campaign_id, package)


@router.post('/{campaign_id}/packages')
async def package_create(request: Request, campaign_id: str):
    form = await request.form()
    _package_campaign(request, campaign_id)
    packages = _packages(request, campaign_id)
    try:
        packages.create(campaign_id, current_uid(request),
                        **_package_fields(form, _denoms(packages.data)))
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(f'/campaigns/{campaign_id}/packages')


@router.post('/{campaign_id}/packages/{package_id}')
async def package_save(request: Request, campaign_id: str, package_id: str):
    form = await request.form()
    _package_campaign(request, campaign_id)
    packages = _packages(request, campaign_id)
    try:
        packages.update(campaign_id, current_uid(request), package_id,
                        integer(form.get('revision'), 'Revision'),
                        **_package_fields(form, _denoms(packages.data)))
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(f'/campaigns/{campaign_id}/packages')


@router.post('/{campaign_id}/packages/{package_id}/duplicate')
async def package_duplicate(request: Request, campaign_id: str, package_id: str):
    _packages(request, campaign_id).duplicate(campaign_id, current_uid(request), package_id)
    return redirect(f'/campaigns/{campaign_id}/packages')


@router.post('/{campaign_id}/packages/{package_id}/delete')
async def package_delete(request: Request, campaign_id: str, package_id: str):
    _packages(request, campaign_id).delete(campaign_id, current_uid(request), package_id)
    return redirect(f'/campaigns/{campaign_id}/packages')


# ── Retainers for hire ──────────────────────────────────────────────────────

def _retainer_pool(request, campaign_id):
    from aose.campaigns.retainer_pool import RetainerPoolService
    return RetainerPoolService(request.app.state.database, campaign_data(request, campaign_id))


@router.get('/{campaign_id}/retainers', response_class=HTMLResponse)
async def retainers(request: Request, campaign_id: str):
    """Retainers the referee offers for hire: the referee makes and manages
    them; every member may hire one into their own campaign character."""
    view = _retainer_pool(request, campaign_id).view(campaign_id, current_uid(request))
    return render(request, 'campaigns/retainers', view)


@router.post('/{campaign_id}/retainers/generate')
async def retainer_generate(request: Request, campaign_id: str):
    """Referee only: roll up a retainer (any pick may be ``random``)."""
    form = await request.form()
    _retainer_pool(request, campaign_id).generate(
        campaign_id, current_uid(request), name=str(form.get('name', '')),
        class_id=str(form.get('class_id', 'random')),
        race_id=str(form.get('race_id', 'random')),
        race_method=str(form.get('race_method', '')),
        level=integer(form.get('level') or 1, 'Level', minimum=1, maximum=14),
        alignment=str(form.get('alignment', 'random')), note=str(form.get('note', '')),
        wage_gp=str(form.get('wage_gp', '')), share=str(form.get('share', 'half')),
        offer=str(form.get('offer', '')) or None)
    return redirect(f'/campaigns/{campaign_id}/retainers')


@router.post('/{campaign_id}/retainers/build')
async def retainer_build(request: Request, campaign_id: str):
    """Referee only: build a retainer step by step in the wizard, under the
    campaign's rules. Finishing it puts the retainer on offer here."""
    service, _ = services(request, None)
    campaign = service.detail(campaign_id, current_uid(request))['campaign']
    if not campaign['is_referee'] or campaign['status'] != 'active':
        raise CampaignError(403, 'Only the referee can build retainers for hire.')
    request.session['campaign_retainer_wizard_start'] = campaign_id
    return redirect(f'/wizard/new?campaign_id={campaign_id}&retainer=1')


@router.post('/{campaign_id}/retainers/{offer_id}')
async def retainer_edit(request: Request, campaign_id: str, offer_id: str):
    """Referee only: an offer's note and terms (a fee and share, or in a game
    with wage offers, DPB p135, its ``offer``)."""
    form = await request.form()
    _retainer_pool(request, campaign_id).edit(
        campaign_id, current_uid(request), offer_id,
        integer(form.get('revision'), 'Revision', minimum=1), note=str(form.get('note', '')),
        wage_gp=str(form.get('wage_gp')) if 'wage_gp' in form else None,
        share=str(form.get('share')) if 'share' in form else None,
        offer=str(form.get('offer')) if 'offer' in form else None)
    return redirect(f'/campaigns/{campaign_id}/retainers')


@router.post('/{campaign_id}/retainers/{offer_id}/withdraw')
async def retainer_withdraw(request: Request, campaign_id: str, offer_id: str):
    _retainer_pool(request, campaign_id).withdraw(campaign_id, current_uid(request), offer_id)
    return redirect(f'/campaigns/{campaign_id}/retainers')


@router.post('/{campaign_id}/retainers/{offer_id}/hire')
async def retainer_hire(request: Request, campaign_id: str, offer_id: str):
    """Hire an offer into one of the caller's characters in this campaign;
    on to that character's sheet, where the retainer now is."""
    form = await request.form()
    character_id = str(form.get('character_id', ''))
    _retainer_pool(request, campaign_id).hire(request.state.characters_dir, campaign_id,
                                 character_id, offer_id)
    return redirect(f'/character/{character_id}')


# ── XP for defeated monsters and recovered treasure (referee only) ──────────

def _xp(request, campaign_id):
    from aose.campaigns.treasure_xp import XpService
    return XpService(request.app.state.database, campaign_data(request, campaign_id))


def _xp_campaign(request, campaign_id):
    service, _ = services(request, campaign_id)
    campaign = service.detail(campaign_id, current_uid(request))['campaign']
    if not campaign['is_referee']:
        raise CampaignError(403, 'Only the referee can award experience.')
    if campaign['status'] != 'active':
        raise CampaignError(409, 'This campaign is archived.')
    return campaign


CURRENT_SESSION_SECONDS = 12 * 60 * 60


def _recent_sessions(request, campaign_id):
    """Session labels of the referee's recent awards, newest first, and the
    one to pre-fill (the latest, if used in the last twelve hours): the
    Maximum XP in One Session cap counts awards under the same label."""
    import time
    with request.app.state.database.connect() as conn:
        rows = conn.execute(
            "SELECT session_label,MAX(created_at) AS last FROM operations WHERE campaign_id=? "
            "AND kind='award' AND session_label!='' GROUP BY session_label "
            "ORDER BY last DESC LIMIT 8", (campaign_id,)).fetchall()
    current = (rows[0]['session_label'] if rows and rows[0]['last'] >= time.time() - CURRENT_SESSION_SECONDS
               else '')
    return [row['session_label'] for row in rows], current


def _json_field(form, name, label):
    try:
        return json.loads(str(form.get(name) or '[]'))
    except ValueError:
        raise CampaignError(400, f'{label} could not be read; reload the page.') from None


def _xp_page_context(request, campaign_id):
    from aose.engine import xp_awards
    campaign = _xp_campaign(request, campaign_id)
    roster = _xp(request, campaign_id).participants(campaign_id, current_uid(request))
    sessions, current = _recent_sessions(request, campaign_id)
    current = _open_session_label(request, campaign_id) or current
    offered = roster['magic_item_xp_offered']
    return {'campaign': campaign, 'participants': roster['participants'],
            'magic_item_xp': roster['magic_item_xp'], 'hd_table': xp_awards.table_rows(),
            # The game's XP rules: a foe table (else the referee types each
            # foe's XP, A87) and whether XP for magic items is on offer.
            'monster_table': roster['monster_table'], 'magic_item_xp_offered': offered,
            'magic_types': ([{'id': k, 'name': name, 'xp': xp, 'per': per}
                             for k, (name, xp, per) in xp_awards.MAGIC_ITEM_XP.items()]
                            if offered else []),
            'sessions': sessions, 'current_session': current}


@router.get('/{campaign_id}/xp/monsters', response_class=HTMLResponse)
async def monster_xp(request: Request, campaign_id: str):
    context = _xp_page_context(request, campaign_id)
    encounter_id = request.query_params.get('encounter')
    if encounter_id:
        # Pre-filled from one of the referee's encounters (its defeated monsters).
        from aose.campaigns.encounters import EncounterService
        context['prefill'] = EncounterService(request.app.state.database, campaign_data(request, campaign_id)
                                              ).xp_prefill(campaign_id, current_uid(request), encounter_id)
    return render(request, 'campaigns/monster_xp', context)


@router.post('/{campaign_id}/xp/monsters')
async def monster_xp_preview(request: Request, campaign_id: str):
    """By the campaign's ``monster_xp_timing`` (form ``timing`` overrides):
    ``town`` holds the XP as a pending monster haul until Back in town;
    ``immediate`` makes an award preview at once."""
    form = await request.form()
    campaign = _xp_campaign(request, campaign_id)
    timing = str(form.get('timing') or campaign['monster_xp_timing'])
    if timing not in ('town', 'immediate'):
        _refused_as_toast(CampaignError(400, 'Choose when Monster XP is paid: back in town or at once.'))
    if timing == 'town':
        try:
            _xp(request, campaign_id).record_monster_haul(
                campaign_id, current_uid(request), participants=form.getlist('participant'),
                monsters=_json_field(form, 'monsters', 'The monster list'),
                partial_pct=integer(form.get('partial_pct') or '100', 'Partial award', minimum=1, maximum=100),
                name=str(form.get('name') or form.get('note') or '')[:120], note=str(form.get('note', '')),
                encounter_id=str(form.get('encounter') or '') or None)
        except CampaignError as error:
            _refused_as_toast(error)
        return redirect(f'/campaigns/{campaign_id}/session' if _open_session_label(request, campaign_id)
                        else f'/campaigns/{campaign_id}/xp/treasure')
    try:
        result = _xp(request, campaign_id).encounter_preview(
            campaign_id, current_uid(request), participants=form.getlist('participant'),
            monsters=_json_field(form, 'monsters', 'The monster list'),
            partial_pct=integer(form.get('partial_pct') or '100', 'Partial award', minimum=1, maximum=100),
            session_label=str(form.get('session_label', '')), note=str(form.get('note', '')),
            encounter_id=str(form.get('encounter') or '') or None)
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(f'/campaigns/{campaign_id}/awards/' + result['id'])


def _haul_fields(form):
    return {'name': str(form.get('name', '')), 'note': str(form.get('note', '')),
            'participants': form.getlist('participant'),
            'entries': _json_field(form, 'entries', 'The treasure list')}


@router.get('/{campaign_id}/xp/treasure', response_class=HTMLResponse)
async def treasure_xp(request: Request, campaign_id: str):
    campaign = _xp_campaign(request, campaign_id)
    shelves = _xp(request, campaign_id).list(campaign_id, current_uid(request))
    sessions, current = _recent_sessions(request, campaign_id)
    current = _open_session_label(request, campaign_id) or current
    return render(request, 'campaigns/treasure_xp', {
        'campaign': campaign, **shelves, 'sessions': sessions, 'current_session': current})


@router.get('/{campaign_id}/xp/treasure/new', response_class=HTMLResponse)
async def treasure_haul_new(request: Request, campaign_id: str):
    return render(request, 'campaigns/treasure_haul', {**_xp_page_context(request, campaign_id), 'haul': None})


@router.get('/{campaign_id}/xp/treasure/{haul_id}', response_class=HTMLResponse)
async def treasure_haul_edit(request: Request, campaign_id: str, haul_id: str):
    context = _xp_page_context(request, campaign_id)
    return render(request, 'campaigns/treasure_haul',
                  {**context, 'haul': _xp(request, campaign_id).get(campaign_id, current_uid(request), haul_id)})


@router.post('/{campaign_id}/xp/treasure')
async def treasure_haul_create(request: Request, campaign_id: str):
    form = await request.form()
    _xp_campaign(request, campaign_id)
    try:
        _xp(request, campaign_id).create(campaign_id, current_uid(request), **_haul_fields(form))
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(f'/campaigns/{campaign_id}/xp/treasure')


@router.post('/{campaign_id}/xp/treasure/{haul_id}')
async def treasure_haul_save(request: Request, campaign_id: str, haul_id: str):
    form = await request.form()
    _xp_campaign(request, campaign_id)
    try:
        _xp(request, campaign_id).update(campaign_id, current_uid(request), haul_id,
                            integer(form.get('revision'), 'Revision', minimum=1), **_haul_fields(form))
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(f'/campaigns/{campaign_id}/xp/treasure')


@router.post('/{campaign_id}/xp/treasure/{haul_id}/delete')
async def treasure_haul_delete(request: Request, campaign_id: str, haul_id: str):
    _xp(request, campaign_id).delete(campaign_id, current_uid(request), haul_id)
    return redirect(f'/campaigns/{campaign_id}/xp/treasure')


@router.post('/{campaign_id}/xp/treasure/{haul_id}/return')
async def treasure_haul_return(request: Request, campaign_id: str, haul_id: str):
    """Back at a safe base: the haul's XP becomes an award preview, split
    between the participants still ticked (those who made it back)."""
    form = await request.form()
    _xp_campaign(request, campaign_id)
    try:
        result = _xp(request, campaign_id).return_preview(campaign_id, current_uid(request), haul_id,
                                             survivors=form.getlist('participant'),
                                             session_label=str(form.get('session_label', '')))
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(f'/campaigns/{campaign_id}/awards/' + result['id'])
