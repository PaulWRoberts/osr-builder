"""The referee's session flow (hosted campaigns, spec 2026-12-14-session-xp-flow):
the session hub (start and end a session, attendance, the adventure's
timeline), Back in town (one award over every pending haul) and End fight on
an encounter. Referee only; nothing here reaches a player.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from aose.campaigns.service import CampaignError
from aose.campaigns.sessions import SessionService
from aose.web.auth.workspace import current_uid
from aose.web.campaign_routes import (
    CampaignRoute, _access, _recent_sessions, _refused_as_toast, _xp, _xp_campaign, campaign_data,
    integer, redirect, render)

router = APIRouter(prefix='/campaigns', route_class=CampaignRoute, dependencies=[Depends(_access)])

ATTENDANCE_PREFIX = 'att_'


def _service(request, campaign_id):
    return SessionService(request.app.state.database, campaign_data(request, campaign_id))


def _session_url(campaign_id):
    return f'/campaigns/{campaign_id}/session'


@router.get('/{campaign_id}/session', response_class=HTMLResponse)
async def session_hub(request: Request, campaign_id: str):
    campaign = _xp_campaign(request, campaign_id)
    hub = _service(request, campaign_id).hub(campaign_id, current_uid(request))
    return render(request, 'campaigns/session', {'campaign': campaign, **hub})


@router.post('/{campaign_id}/session/start')
async def session_start(request: Request, campaign_id: str):
    form = await request.form()
    _xp_campaign(request, campaign_id)
    try:
        _service(request, campaign_id).start(campaign_id, current_uid(request),
                                             adventure=str(form.get('adventure') or 'continue'),
                                             name=str(form.get('adventure_name', '')))
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(_session_url(campaign_id))


@router.post('/{campaign_id}/session/attendance')
async def session_attendance(request: Request, campaign_id: str):
    """``att_<key>`` = present | pc_along | away, one field per character."""
    form = await request.form()
    _xp_campaign(request, campaign_id)
    attendance = {name[len(ATTENDANCE_PREFIX):]: str(value) for name, value in form.multi_items()
                  if name.startswith(ATTENDANCE_PREFIX)}
    try:
        _service(request, campaign_id).set_attendance(campaign_id, current_uid(request),
                                                      str(form.get('session_id', '')), attendance)
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(_session_url(campaign_id))


@router.post('/{campaign_id}/session/end')
async def session_end(request: Request, campaign_id: str):
    form = await request.form()
    _xp_campaign(request, campaign_id)
    _service(request, campaign_id).end(campaign_id, current_uid(request), str(form.get('session_id', '')))
    return redirect(_session_url(campaign_id))


@router.post('/{campaign_id}/session/timeline')
async def session_timeline_cell(request: Request, campaign_id: str):
    form = await request.form()
    _xp_campaign(request, campaign_id)
    try:
        _service(request, campaign_id).set_cell(campaign_id, current_uid(request), str(form.get('haul_id', '')),
                                                str(form.get('key', '')), str(form.get('state', '')))
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(_session_url(campaign_id))


@router.get('/{campaign_id}/town', response_class=HTMLResponse)
async def town(request: Request, campaign_id: str):
    campaign = _xp_campaign(request, campaign_id)
    page = _service(request, campaign_id).town(campaign_id, current_uid(request))
    sessions, current = _recent_sessions(request, campaign_id)
    page['session_label'] = page['session_label'] or current
    return render(request, 'campaigns/town', {'campaign': campaign, **page, 'sessions': sessions,
                                              'other_xp': 0})


@router.post('/{campaign_id}/town')
async def town_preview(request: Request, campaign_id: str):
    form = await request.form()
    _xp_campaign(request, campaign_id)
    try:
        result = _xp(request, campaign_id).town_preview(
            campaign_id, current_uid(request), haul_ids=form.getlist('haul'),
            survivors=form.getlist('survivor'), division=str(form.get('division') or '') or None,
            other_xp=integer(form.get('other_xp') or '0', 'Other XP', maximum=10_000_000),
            other_reason=str(form.get('other_reason', '')),
            session_label=str(form.get('session_label', '')),
            close_adventure=str(form.get('close_adventure', '1')) == '1',
            note=str(form.get('note', '')))
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(f'/campaigns/{campaign_id}/awards/' + result['id'])


@router.post('/{campaign_id}/encounters/{encounter_id}/end')
async def encounter_end(request: Request, campaign_id: str, encounter_id: str):
    """``outcome`` defeated | partial | none, ``partial_pct``, ``participant``
    (XP keys of who was in the fight), optional ``timing`` town | immediate
    and ``session_label``."""
    form = await request.form()
    _xp_campaign(request, campaign_id)
    service = _service(request, campaign_id)
    try:
        result = service.end_fight(
            campaign_id, current_uid(request), encounter_id, outcome=str(form.get('outcome', '')),
            partial_pct=integer(form.get('partial_pct') or '100', 'Partial award', minimum=1, maximum=100),
            participants=form.getlist('participant'), session_label=str(form.get('session_label', '')),
            note=str(form.get('note', '')), timing=str(form.get('timing') or '') or None)
    except CampaignError as error:
        _refused_as_toast(error)
    if result['kind'] == 'preview':
        return redirect(f'/campaigns/{campaign_id}/awards/' + result['preview']['id'])
    if result['kind'] == 'haul':
        return redirect(_held_url(request, campaign_id))
    return redirect(f'/campaigns/{campaign_id}/encounters/{encounter_id}')


def _held_url(request, campaign_id):
    """Where a held monster haul goes: the session page while one is open,
    else the Treasure XP page."""
    from aose.campaigns.sessions import open_session
    with request.app.state.database.connect() as conn:
        running = open_session(conn, campaign_id) is not None
    return _session_url(campaign_id) if running else f'/campaigns/{campaign_id}/xp/treasure'


@router.post('/{campaign_id}/encounters/{encounter_id}/reopen')
async def encounter_reopen(request: Request, campaign_id: str, encounter_id: str):
    _xp_campaign(request, campaign_id)
    _service(request, campaign_id).reopen(campaign_id, current_uid(request), encounter_id)
    return redirect(f'/campaigns/{campaign_id}/encounters/{encounter_id}')
