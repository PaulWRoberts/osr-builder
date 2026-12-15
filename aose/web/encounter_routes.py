"""The referee's encounters (hosted campaigns): build an encounter from the
game's monster catalogue or by name and Hit Dice, track each monster's hit
points and roll its attacks, damage, saves and morale. Referee only.

Rolls are made in the request's dice tray (``SpaRedirectMiddleware``), so the
app throws them as 3D dice and toasts the result; each also lands on the
encounter's log.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from urllib.parse import parse_qs, urlsplit

from aose.campaigns.encounters import EncounterService, quick_hp
from aose.campaigns.service import CampaignError
from aose.campaigns.sessions import SessionService
from aose.web.auth.workspace import current_uid
from aose.web.campaign_routes import (
    CampaignRoute, _access, _refused_as_toast, _xp_campaign, campaign_data, redirect, render)

router = APIRouter(prefix='/campaigns', route_class=CampaignRoute, dependencies=[Depends(_access)])


def _service(request, campaign_id):
    return EncounterService(request.app.state.database, campaign_data(request, campaign_id))


def _campaign(request, campaign_id):
    # The referee of an active campaign (the Monster XP page's check).
    return _xp_campaign(request, campaign_id)


def _base(campaign_id, encounter_id=None):
    return f'/campaigns/{campaign_id}/encounters' + (f'/{encounter_id}' if encounter_id else '')


MODES = ('prep', 'run')


def _mode(request, form=None):
    """The page's Prep/Run choice: a posted ``mode``, else the ``?mode=`` of
    the page the form was sent from (the Referer), else None (the page then
    picks Run once combat has started)."""
    mode = str(form.get('mode', '')) if form is not None else ''
    if not mode:
        query = parse_qs(urlsplit(request.headers.get('referer', '')).query)
        mode = (query.get('mode') or [''])[0]
    return mode if mode in MODES else None


def _back(request, campaign_id, encounter_id, form=None):
    """303 back to the encounter, keeping the page's Prep/Run mode."""
    mode = _mode(request, form)
    return redirect(_base(campaign_id, encounter_id) + (f'?mode={mode}' if mode else ''))


def _hp_fields(form):
    """``(action, amount)`` from the quick field ``change`` ("-6" damage,
    "+3" heal, "=10" set, a bare number damage), or the older ``action`` and
    ``amount`` fields when it is absent."""
    change = str(form.get('change', '')).strip()
    if 'change' in form:
        return quick_hp(change)
    return str(form.get('action', '')), str(form.get('amount', ''))


@router.get('/{campaign_id}/encounters', response_class=HTMLResponse)
async def encounters(request: Request, campaign_id: str):
    campaign = _campaign(request, campaign_id)
    service = _service(request, campaign_id)
    return render(request, 'campaigns/encounters', {
        'campaign': campaign, 'encounters': service.list(campaign_id, current_uid(request))})


@router.post('/{campaign_id}/encounters')
async def encounter_create(request: Request, campaign_id: str):
    form = await request.form()
    _campaign(request, campaign_id)
    try:
        encounter_id = _service(request, campaign_id).create(
            campaign_id, current_uid(request), name=str(form.get('name', '')),
            note=str(form.get('note', '')))
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)


@router.get('/{campaign_id}/encounters/{encounter_id}', response_class=HTMLResponse)
async def encounter(request: Request, campaign_id: str, encounter_id: str):
    campaign = _campaign(request, campaign_id)
    service = _service(request, campaign_id)
    data = service.data
    encounter = service.get(campaign_id, current_uid(request), encounter_id)
    return render(request, 'campaigns/encounter', {
        'campaign': campaign,
        'encounter': encounter,
        # The End fight panel (who was in it, the XP, when it lands).
        'fight': (None if encounter['status'] == 'ended' else
                  SessionService(request.app.state.database, data).fight_panel(
                      campaign_id, current_uid(request), encounter)),
        'catalogue': service.catalogue(),
        'saves': [{'key': s.key, 'label': s.label, 'short': s.short} for s in data.game.saves],
        # Without the monster tables (Dolmenwood) a typed monster has no
        # THAC0 or saves: the referee gives its attack bonus.
        'tables': bool(data.monster_attack_matrix and data.monster_saves),
        'encounter_rolls': _encounter_rolls(data),
        'mode': _mode_query(request)})


@router.post('/{campaign_id}/encounters/{encounter_id}')
async def encounter_update(request: Request, campaign_id: str, encounter_id: str):
    form = await request.form()
    _campaign(request, campaign_id)
    try:
        _service(request, campaign_id).update(campaign_id, current_uid(request), encounter_id,
                                              name=str(form.get('name', '')),
                                              note=str(form.get('note', '')))
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)


@router.post('/{campaign_id}/encounters/{encounter_id}/delete')
async def encounter_delete(request: Request, campaign_id: str, encounter_id: str):
    _campaign(request, campaign_id)
    _service(request, campaign_id).delete(campaign_id, current_uid(request), encounter_id)
    return redirect(_base(campaign_id))


@router.post('/{campaign_id}/encounters/{encounter_id}/monsters')
async def encounter_add(request: Request, campaign_id: str, encounter_id: str):
    form = await request.form()
    _campaign(request, campaign_id)
    fields = ('monster_id', 'variant', 'name', 'hd', 'ac', 'attack_bonus', 'damage', 'morale',
              'count', 'hp_mode', 'hp')
    try:
        _service(request, campaign_id).add(campaign_id, current_uid(request), encounter_id,
                                           {k: str(form.get(k, '')) for k in fields})
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)


@router.post('/{campaign_id}/encounters/{encounter_id}/monsters/hp')
async def encounter_hp_many(request: Request, campaign_id: str, encounter_id: str):
    """One hit point change (``change``, or ``action`` and ``amount``) on
    every ticked monster (``mid``, repeated), logged once."""
    form = await request.form()
    _campaign(request, campaign_id)
    try:
        action, amount = _hp_fields(form)
        _service(request, campaign_id).hit_points_many(
            campaign_id, current_uid(request), encounter_id, [str(m) for m in form.getlist('mid')],
            action=action, amount=amount)
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id, form)


@router.post('/{campaign_id}/encounters/{encounter_id}/monsters/{mid}/hp')
async def encounter_hp(request: Request, campaign_id: str, encounter_id: str, mid: str):
    form = await request.form()
    _campaign(request, campaign_id)
    try:
        action, amount = _hp_fields(form)
        _service(request, campaign_id).hit_points(
            campaign_id, current_uid(request), encounter_id, mid, action=action, amount=amount)
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)


@router.post('/{campaign_id}/encounters/{encounter_id}/monsters/{mid}/remove')
async def encounter_remove(request: Request, campaign_id: str, encounter_id: str, mid: str):
    _campaign(request, campaign_id)
    _service(request, campaign_id).remove(campaign_id, current_uid(request), encounter_id, mid)
    return _back(request, campaign_id, encounter_id)


@router.post('/{campaign_id}/encounters/{encounter_id}/monsters/{mid}/roll')
async def encounter_roll(request: Request, campaign_id: str, encounter_id: str, mid: str):
    form = await request.form()
    _campaign(request, campaign_id)
    try:
        _service(request, campaign_id).roll(
            campaign_id, current_uid(request), encounter_id, mid,
            kind=str(form.get('kind', '')), routine=str(form.get('routine', '0')),
            attack=str(form.get('attack', '0')), save=str(form.get('save', '')),
            target_ac=str(form.get('target_ac', '')),
            visibility=str(form.get('visibility', 'referee')),
            modifier=str(form.get('modifier', '0')), score=str(form.get('score', '')))
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)


@router.post('/{campaign_id}/encounters/{encounter_id}/morale')
async def encounter_morale(request: Request, campaign_id: str, encounter_id: str):
    """One morale check for the ticked monsters (``mid``, repeated)."""
    form = await request.form()
    _campaign(request, campaign_id)
    try:
        _service(request, campaign_id).morale(
            campaign_id, current_uid(request), encounter_id,
            [str(m) for m in form.getlist('mid')],
            modifier=str(form.get('modifier', '0')), score=str(form.get('score', '')),
            visibility=str(form.get('visibility', 'referee')))
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)


# ── the party and the turn order (the combat tracker) ──────────────────────

@router.post('/{campaign_id}/encounters/{encounter_id}/party')
async def encounter_party_add(request: Request, campaign_id: str, encounter_id: str):
    form = await request.form()
    _campaign(request, campaign_id)
    try:
        _service(request, campaign_id).add_party(
            campaign_id, current_uid(request), encounter_id,
            [str(m) for m in form.getlist('member')], whole=bool(form.get('whole')))
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)


@router.post('/{campaign_id}/encounters/{encounter_id}/party/{pid}/remove')
async def encounter_party_remove(request: Request, campaign_id: str, encounter_id: str, pid: str):
    _campaign(request, campaign_id)
    try:
        _service(request, campaign_id).remove_party(campaign_id, current_uid(request), encounter_id, pid)
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)


@router.post('/{campaign_id}/encounters/{encounter_id}/party/{pid}/hp')
async def encounter_party_hp(request: Request, campaign_id: str, encounter_id: str, pid: str):
    form = await request.form()
    _campaign(request, campaign_id)
    try:
        action, amount = _hp_fields(form)
        _service(request, campaign_id).party_hit_points(
            campaign_id, current_uid(request), encounter_id, pid, action=action, amount=amount,
            operation_id=str(form.get('operation_id', '')))
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)


@router.post('/{campaign_id}/encounters/{encounter_id}/party/{pid}/roll')
async def encounter_party_roll(request: Request, campaign_id: str, encounter_id: str, pid: str):
    form = await request.form()
    _campaign(request, campaign_id)
    try:
        _service(request, campaign_id).party_roll(
            campaign_id, current_uid(request), encounter_id, pid,
            kind=str(form.get('kind', '')), key=str(form.get('key', '')),
            weapon=str(form.get('weapon', '')), target_ac=str(form.get('target_ac', '')),
            visibility=str(form.get('visibility', 'referee')))
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)


def _mode_query(request):
    mode = request.query_params.get('mode', '')
    return mode if mode in MODES else None


def _encounter_rolls(data):
    """What the page's Encounter rolls panel needs from the game (None: none)."""
    rules = data.game.encounter_rolls
    if rules is None:
        return None
    return {'page': rules.page, 'surprise_die': rules.surprise_die,
            'surprised_on': rules.surprised_on, 'initiative_die': rules.initiative_die,
            'initiative_tie': rules.initiative_tie, 'reaction_dice': rules.reaction_dice,
            'reaction_table': [b.model_dump() for b in rules.reaction_table]}


@router.post('/{campaign_id}/encounters/{encounter_id}/rolls')
async def encounter_rolls(request: Request, campaign_id: str, encounter_id: str):
    form = await request.form()
    _campaign(request, campaign_id)
    try:
        _service(request, campaign_id).encounter_roll(
            campaign_id, current_uid(request), encounter_id, kind=str(form.get('kind', '')),
            party_on=str(form.get('party_on', '')), monsters_on=str(form.get('monsters_on', '')),
            modifier=str(form.get('modifier', '0')),
            visibility=str(form.get('visibility', 'referee')))
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)


@router.post('/{campaign_id}/encounters/{encounter_id}/initiative')
async def encounter_initiative(request: Request, campaign_id: str, encounter_id: str):
    form = await request.form()
    _campaign(request, campaign_id)
    try:
        _service(request, campaign_id).initiative_form(
            campaign_id, current_uid(request), encounter_id, {k: str(v) for k, v in form.items()},
            revision=form.get('revision'))
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)


@router.post('/{campaign_id}/encounters/{encounter_id}/turn')
async def encounter_turn(request: Request, campaign_id: str, encounter_id: str):
    form = await request.form()
    _campaign(request, campaign_id)
    try:
        _service(request, campaign_id).turn(campaign_id, current_uid(request), encounter_id,
                                            str(form.get('action', '')), revision=form.get('revision'))
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)


@router.post('/{campaign_id}/encounters/{encounter_id}/monsters/{mid}/rally')
async def encounter_rally(request: Request, campaign_id: str, encounter_id: str, mid: str):
    _campaign(request, campaign_id)
    try:
        _service(request, campaign_id).rally(campaign_id, current_uid(request), encounter_id, mid)
    except CampaignError as error:
        _refused_as_toast(error)
    return _back(request, campaign_id, encounter_id)
