"""The referee's dungeon turn clock (hosted campaigns): turns, light sources,
rest, effect timers and wandering monster checks. Referee only; every POST
carries the page's ``revision`` (409 on a stale one) and answers 303 to the
clock. Rolls are made in the request's dice tray (``SpaRedirectMiddleware``),
so the app throws them as 3D dice and toasts the result.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from aose.campaigns.service import CampaignError
from aose.campaigns.turn_clock import TurnClockService
from aose.web.auth.workspace import current_uid
from aose.web.campaign_routes import (
    CampaignRoute, _access, _refused_as_toast, _xp_campaign, campaign_data, redirect, render)

router = APIRouter(prefix='/campaigns', route_class=CampaignRoute, dependencies=[Depends(_access)])


def _service(request, campaign_id):
    return TurnClockService(request.app.state.database, campaign_data(request, campaign_id))


def _base(campaign_id):
    return f'/campaigns/{campaign_id}/clock'


async def _post(request, campaign_id, act):
    """Check the referee, run ``act(service, uid, form, revision)`` and go
    back to the clock. A refused change is toasted, a stale revision too (the
    second click of a double click), so the page stays."""
    form = await request.form()
    _xp_campaign(request, campaign_id)
    try:
        revision = str(form.get('revision', '')).strip()
        if not revision:
            raise CampaignError(400, "The page's revision is missing; reload the page.")
        act(_service(request, campaign_id), current_uid(request), form, revision)
    except CampaignError as error:
        if error.status == 409:
            raise HTTPException(409, str(error), headers={'Cache-Control': 'private, no-store'}) from error
        _refused_as_toast(error)
    return redirect(_base(campaign_id))


@router.get('/{campaign_id}/clock', response_class=HTMLResponse)
async def clock(request: Request, campaign_id: str):
    campaign = _xp_campaign(request, campaign_id)
    return render(request, 'campaigns/clock', {
        'campaign': campaign,
        'clock': _service(request, campaign_id).get(campaign_id, current_uid(request))})


@router.post('/{campaign_id}/clock/advance')
async def clock_advance(request: Request, campaign_id: str):
    return await _post(request, campaign_id, lambda s, uid, form, rev: s.advance(
        campaign_id, uid, turns=str(form.get('turns', '1')), rest=form.get('rest') == '1',
        revision=rev))


@router.post('/{campaign_id}/clock/check')
async def clock_check(request: Request, campaign_id: str):
    return await _post(request, campaign_id,
                       lambda s, uid, form, rev: s.check(campaign_id, uid, revision=rev))


@router.post('/{campaign_id}/clock/skip')
async def clock_skip(request: Request, campaign_id: str):
    return await _post(request, campaign_id,
                       lambda s, uid, form, rev: s.skip_checks(campaign_id, uid, revision=rev))


@router.post('/{campaign_id}/clock/settings')
async def clock_settings(request: Request, campaign_id: str):
    fields = ('rest_every', 'check_every', 'check_chance', 'auto_check', 'wandering_table')
    return await _post(request, campaign_id, lambda s, uid, form, rev: s.settings(
        campaign_id, uid, {k: str(form.get(k, '')) for k in fields}, revision=rev))


@router.post('/{campaign_id}/clock/lights')
async def clock_light_add(request: Request, campaign_id: str):
    return await _post(request, campaign_id, lambda s, uid, form, rev: s.add_light(
        campaign_id, uid, kind=str(form.get('kind', '')), name=str(form.get('name', '')),
        turns=str(form.get('turns', '')), count=str(form.get('count', '1')), revision=rev))


@router.post('/{campaign_id}/clock/lights/{lid}')
async def clock_light(request: Request, campaign_id: str, lid: str):
    return await _post(request, campaign_id, lambda s, uid, form, rev: s.light_action(
        campaign_id, uid, lid, str(form.get('action', '')), revision=rev))


@router.post('/{campaign_id}/clock/timers')
async def clock_timer_add(request: Request, campaign_id: str):
    return await _post(request, campaign_id, lambda s, uid, form, rev: s.add_timer(
        campaign_id, uid, name=str(form.get('name', '')), turns=str(form.get('turns', '')),
        kind=str(form.get('kind', 'effect')), source=str(form.get('source', '')), revision=rev))


@router.post('/{campaign_id}/clock/timers/{tid}/remove')
async def clock_timer_remove(request: Request, campaign_id: str, tid: str):
    return await _post(request, campaign_id, lambda s, uid, form, rev: s.remove_timer(
        campaign_id, uid, tid, revision=rev))


@router.post('/{campaign_id}/clock/reset')
async def clock_reset(request: Request, campaign_id: str):
    return await _post(request, campaign_id,
                       lambda s, uid, form, rev: s.reset(campaign_id, uid, revision=rev))
