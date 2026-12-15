"""The referee's rollable tables (hosted campaigns): the books' tables and the
campaign's own, wandering monster checks and treasure types. Referee only.

Rolls are made in the request's dice tray, so the app throws and toasts them;
each is also kept on the campaign's recent results. Fixed paths (``new``,
``check``, ``treasure``, ``results``) are registered before ``{table_id}``.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from aose.campaigns.encounters import EncounterService
from aose.campaigns.service import CampaignError
from aose.campaigns.tables import TableService
from aose.web.auth.workspace import current_uid
from aose.web.campaign_routes import (
    CampaignRoute, _access, _refused_as_toast, _xp_campaign, campaign_data, redirect, render)

router = APIRouter(prefix='/campaigns', route_class=CampaignRoute, dependencies=[Depends(_access)])


def _service(request, campaign_id):
    return TableService(request.app.state.database, campaign_data(request, campaign_id))


def _base(campaign_id, table_id=None):
    return f'/campaigns/{campaign_id}/tables' + (f'/{table_id}' if table_id else '')


def _posted_table(form):
    try:
        return json.loads(str(form.get('table', '') or '{}'))
    except json.JSONDecodeError:
        raise CampaignError(400, 'The table is not in the right shape.') from None


def _encounters(request, campaign_id):
    service = EncounterService(request.app.state.database, campaign_data(request, campaign_id))
    return [{'id': e['id'], 'name': e['name']}
            for e in service.list(campaign_id, current_uid(request))]


def _editor(request, campaign_id, table, table_id=None):
    service = _service(request, campaign_id)
    data = service.data
    return render(request, 'campaigns/table', {
        'campaign': _xp_campaign(request, campaign_id), 'table': table,
        'linkable': service.linkable(campaign_id, current_uid(request), exclude=table_id),
        'catalogue': [{'id': m.id, 'name': m.name, 'hd': m.hd,
                       'number_appearing': m.number_appearing}
                      for m in sorted(data.bestiary.values(), key=lambda m: m.name.lower())],
        'encounters': _encounters(request, campaign_id)})


@router.get('/{campaign_id}/tables', response_class=HTMLResponse)
async def tables(request: Request, campaign_id: str):
    campaign = _xp_campaign(request, campaign_id)
    overview = _service(request, campaign_id).overview(campaign_id, current_uid(request))
    return render(request, 'campaigns/tables', {
        'campaign': campaign, **overview, 'encounters': _encounters(request, campaign_id)})


@router.get('/{campaign_id}/tables/new', response_class=HTMLResponse)
async def table_new(request: Request, campaign_id: str):
    blank = {'id': None, 'name': '', 'kind': 'encounter', 'die': '1d6', 'custom': True,
             'wilderness': False, 'note': '', 'results': [],
             'entries': [{'roll': n, 'text': ''} for n in range(1, 7)]}
    return _editor(request, campaign_id, blank)


@router.post('/{campaign_id}/tables/new')
async def table_create(request: Request, campaign_id: str):
    form = await request.form()
    _xp_campaign(request, campaign_id)
    try:
        table_id = _service(request, campaign_id).create(
            campaign_id, current_uid(request), _posted_table(form))
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(_base(campaign_id, table_id))


@router.post('/{campaign_id}/tables/check')
async def table_check(request: Request, campaign_id: str):
    form = await request.form()
    _xp_campaign(request, campaign_id)
    try:
        _service(request, campaign_id).check(
            campaign_id, current_uid(request), chance=str(form.get('chance', '1')),
            sides=str(form.get('sides', '6')), table_id=str(form.get('table_id', '')))
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(_base(campaign_id))


@router.post('/{campaign_id}/tables/treasure')
async def table_treasure(request: Request, campaign_id: str):
    form = await request.form()
    _xp_campaign(request, campaign_id)
    try:
        _service(request, campaign_id).treasure(
            campaign_id, current_uid(request), letter=str(form.get('letter', '')),
            individuals=str(form.get('individuals', '1') or '1'))
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(_base(campaign_id))


@router.post('/{campaign_id}/tables/results/clear')
async def table_results_clear(request: Request, campaign_id: str):
    _xp_campaign(request, campaign_id)
    _service(request, campaign_id).clear_results(campaign_id, current_uid(request))
    return redirect(_base(campaign_id))


@router.post('/{campaign_id}/tables/results/{result_id}/encounter')
async def table_result_encounter(request: Request, campaign_id: str, result_id: str):
    form = await request.form()
    _xp_campaign(request, campaign_id)
    try:
        encounter_id = _service(request, campaign_id).to_encounter(
            campaign_id, current_uid(request), result_id, str(form.get('index', '0')),
            encounter_id=str(form.get('encounter_id', '')),
            hp_mode=str(form.get('hp_mode', 'roll') or 'roll'))
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(f'/campaigns/{campaign_id}/encounters/{encounter_id}')


@router.get('/{campaign_id}/tables/{table_id}', response_class=HTMLResponse)
async def table(request: Request, campaign_id: str, table_id: str):
    _xp_campaign(request, campaign_id)
    view = _service(request, campaign_id).get(campaign_id, current_uid(request), table_id)
    return _editor(request, campaign_id, view, table_id)


@router.post('/{campaign_id}/tables/{table_id}')
async def table_update(request: Request, campaign_id: str, table_id: str):
    form = await request.form()
    _xp_campaign(request, campaign_id)
    try:
        _service(request, campaign_id).update(
            campaign_id, current_uid(request), table_id, _posted_table(form))
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(_base(campaign_id, table_id))


@router.post('/{campaign_id}/tables/{table_id}/delete')
async def table_delete(request: Request, campaign_id: str, table_id: str):
    _xp_campaign(request, campaign_id)
    try:
        _service(request, campaign_id).delete(campaign_id, current_uid(request), table_id)
    except CampaignError as error:
        _refused_as_toast(error)
    return redirect(_base(campaign_id))


@router.post('/{campaign_id}/tables/{table_id}/roll')
async def table_roll(request: Request, campaign_id: str, table_id: str):
    form = await request.form()
    _xp_campaign(request, campaign_id)
    try:
        _service(request, campaign_id).roll(campaign_id, current_uid(request), table_id)
    except CampaignError as error:
        _refused_as_toast(error)
    back = form.get('back') == 'table'
    return redirect(_base(campaign_id, table_id) if back else _base(campaign_id))
