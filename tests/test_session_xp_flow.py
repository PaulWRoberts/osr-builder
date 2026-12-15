"""The session flow (spec 2026-12-14-session-xp-flow): the party XP division
(Referee's Book p10), monster hauls held until Back in town, one Back in town
award over many hauls, sessions and adventures, End fight, Record treasure +
Divide, odd coins to the stash, and pending XP kept from players."""
import json
import uuid

import pytest

from aose.engine import xp_awards
from aose.engine.xp_awards import divide_party_xp
from tests.test_campaign_routes import (  # noqa: F401
    complete_created_character, csrf, hosted, seeded_id)
from tests.conftest import create_campaign_as, request_join_as

SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}


# ── the division (pure) ─────────────────────────────────────────────────────

# The spec's worked example: 3 goblins (15 XP), an ogre (125 XP) and a chest
# (635 XP). Osric is Bram's retainer; Mira was held back for the ogre; Wendel
# died in the ogre fight.
GOBLINS = {'total': 15, 'participants': ['Thorin', 'Bram', 'Osric', 'Mira', 'Wendel']}
OGRE = {'total': 125, 'participants': ['Thorin', 'Bram', 'Osric', 'Wendel']}
CHEST = {'total': 635, 'participants': ['Thorin', 'Bram', 'Osric', 'Mira', 'Wendel']}
SURVIVORS = ['Thorin', 'Bram', 'Osric', 'Mira']


def test_book_division_shares_everything_between_the_survivors():
    result = divide_party_xp([GOBLINS, OGRE, CHEST], SURVIVORS, 'book')
    assert result == {'shares': {k: 193 for k in SURVIVORS}, 'total': 775, 'leftover': 3, 'lost': 0}
    assert 'Wendel' not in result['shares']          # the dead get nothing


def test_per_fight_division_sums_fractions_and_floors_once():
    result = divide_party_xp([GOBLINS, OGRE, CHEST], SURVIVORS, 'per_fight')
    # Thorin 15/4 + 125/3 + 635/4 = 204.17; Mira 15/4 + 635/4 = 162.5
    assert result['shares'] == {'Thorin': 204, 'Bram': 204, 'Osric': 204, 'Mira': 162}
    assert result['leftover'] == 775 - (204 * 3 + 162) and result['lost'] == 0
    assert 'Wendel' not in result['shares']


def test_per_fight_haul_with_no_surviving_participant_is_lost():
    lone = {'total': 50, 'participants': ['Wendel']}
    result = divide_party_xp([CHEST, lone], SURVIVORS, 'per_fight')
    assert result['lost'] == 50 and result['total'] == 685
    assert result['shares'] == {k: 158 for k in SURVIVORS}
    assert result['leftover'] == 685 - 4 * 158


def test_division_refuses_no_survivors_and_unknown_rules():
    with pytest.raises(xp_awards.XpError):
        divide_party_xp([CHEST], [], 'book')
    with pytest.raises(xp_awards.XpError):
        divide_party_xp([CHEST], SURVIVORS, 'whim')


# ── campaign setup ──────────────────────────────────────────────────────────

def _pc(app, cid, uid, name):
    """A campaign character for ``uid``: a renamed copy of their seeded Thorin."""
    from aose.characters.database import HostedCharacters
    from aose.characters.storage import load_character, save_character
    owner = HostedCharacters(app.state.database, uid)
    spec = load_character(seeded_id(app, uid), owner)
    spec.name = name
    slug = uuid.uuid4().hex
    save_character(slug, spec, owner)
    return complete_created_character(app, cid, uid, slug)['id']


def _hire(app, aid, name):
    from tests.test_referee_xp import _hire as hire
    return hire(app, aid, name)


def _edit(app, aid, change):
    from aose.models import CharacterSpec
    with app.state.database.transaction() as conn:
        row = conn.execute('SELECT c.id,c.spec FROM assignments a JOIN characters c ON c.id=a.character_id '
                           'WHERE a.id=?', (aid,)).fetchone()
        spec = CharacterSpec.model_validate_json(row['spec'])
        change(spec)
        conn.execute('UPDATE characters SET spec=?,revision=revision+1 WHERE id=?',
                     (spec.model_dump_json(), row['id']))


def _spec(app, aid):
    from tests.test_referee_xp import _spec as spec
    return spec(app, aid)


@pytest.fixture
def party(hosted):
    """Alice referees Thorin and Mira; Bob plays Bram (with Osric, a retainer)
    and Wendel."""
    from aose.campaigns.service import CampaignService
    app, clients = hosted
    service = CampaignService(app.state.database)
    cid = create_campaign_as(service, 'uid-alice', 'Barrowmaze', 'Referee')['id']
    token = service.invite(cid, 'uid-alice')['token']
    service.review_join(cid, 'uid-alice', request_join_as(service, token, 'uid-bob', 'Bob')['id'], True)
    aids = {'Thorin': _pc(app, cid, 'uid-alice', 'Thorin'), 'Bram': _pc(app, cid, 'uid-bob', 'Bram'),
            'Mira': _pc(app, cid, 'uid-alice', 'Mira'), 'Wendel': _pc(app, cid, 'uid-bob', 'Wendel')}
    osric = _hire(app, aids['Bram'], 'Osric')
    keys = {name: f'a:{aid}' for name, aid in aids.items()}
    keys['Osric'] = f'r:{aids["Bram"]}:{osric}'
    return app, clients, cid, aids, keys


def _xp(app):
    from aose.campaigns.treasure_xp import XpService
    from aose.data.loader import GameData
    from aose.paths import game_dir
    return XpService(app.state.database, GameData.load(game_dir('ose')))


def _sessions(app):
    from aose.campaigns.sessions import SessionService
    return SessionService(app.state.database, _xp(app).data)


def _haul(app, cid, name, participants, entries, marks=None):
    haul = _xp(app).create(cid, 'uid-alice', name=name, participants=participants, entries=entries)
    if marks:
        with app.state.database.transaction() as conn:
            conn.execute('UPDATE treasure_hauls SET marks=? WHERE id=?', (json.dumps(marks), haul['id']))
    return haul['id']


def _example_hauls(app, cid, keys, *, monster_hauls=True):
    k = keys
    if monster_hauls:
        goblins = _xp(app).record_monster_haul(
            cid, 'uid-alice', participants=[k[n] for n in GOBLINS['participants']],
            monsters=[{'name': 'Goblin', 'hd': '1-1', 'count': 3}], name='Goblins')['id']
        ogre = _xp(app).record_monster_haul(
            cid, 'uid-alice', participants=[k[n] for n in OGRE['participants']],
            monsters=[{'name': 'Ogre', 'hd': '4+1', 'count': 1}], name='Ogre',
            marks={k['Mira']: 'back', k['Wendel']: 'died'})['id']
    chest = _haul(app, cid, 'Chest', [k[n] for n in CHEST['participants']],
                  [{'kind': 'coins', 'label': 'Coins', 'coins': {'gp': 635}}])
    return [goblins, ogre, chest] if monster_hauls else [chest]


def _confirm(client, cid, op):
    response = client.post(f'/campaigns/{cid}/awards/{op}/confirm', data={'csrf': csrf(client)})
    assert response.status_code == 303, response.text
    return response.headers['location'].rsplit('/', 1)[1]


def _reverse(client, cid, receipt):
    page = client.get(f'/campaigns/receipts/{receipt}', headers=SPA).json()['data']
    response = client.post(f'/campaigns/{cid}/awards/{receipt}/reverse',
                           data={'csrf': csrf(client), 'reversal_id': page['reversal_id']})
    assert response.status_code == 303, response.text


def _hauls(client, cid):
    return client.get(f'/campaigns/{cid}/xp/treasure', headers=SPA).json()['data']


# ── monster hauls ───────────────────────────────────────────────────────────

def test_monster_xp_is_held_as_a_haul_by_default(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    response = alice.post(f'/campaigns/{cid}/xp/monsters', data={
        'csrf': csrf(alice), 'participant': [keys['Thorin'], keys['Osric']], 'name': 'Ogre den',
        'monsters': json.dumps([{'name': 'Ogre', 'hd': '4+1', 'count': 2}])})
    assert response.status_code == 303, response.text
    assert response.headers['location'] == f'/campaigns/{cid}/xp/treasure'   # no session open
    haul, = _hauls(alice, cid)['pending']
    assert (haul['monster_xp'], haul['treasure_xp'], haul['total']) == (250, 0, 250)
    assert haul['entries'][0]['kind'] == 'monsters' and haul['adventure_id'] is None
    assert _spec(app, aids['Thorin']).classes[0].xp == 0                     # nothing paid yet
    # the haul edit page round-trips the monster entry
    saved = alice.post(f'/campaigns/{cid}/xp/treasure/{haul["id"]}', data={
        'csrf': csrf(alice), 'revision': str(haul['revision']), 'name': haul['name'],
        'participant': [keys['Thorin']], 'entries': json.dumps(haul['entries'])})
    assert saved.status_code == 303, saved.text
    assert _hauls(alice, cid)['pending'][0]['monster_xp'] == 250

    # in a session the haul joins its adventure and the page goes to the hub
    session = _sessions(app).start(cid, 'uid-alice', adventure='new', name='Barrow')
    response = alice.post(f'/campaigns/{cid}/xp/monsters', data={
        'csrf': csrf(alice), 'participant': [keys['Thorin']],
        'monsters': json.dumps([{'name': 'Goblin', 'hd': '1-1', 'count': 3}])})
    assert response.headers['location'] == f'/campaigns/{cid}/session'
    held = [h for h in _hauls(alice, cid)['pending'] if h['monster_xp'] == 15]
    assert held[0]['adventure_id'] == session['adventure_id']
    page = alice.get(f'/campaigns/{cid}/xp/monsters', headers=SPA).json()['data']
    assert page['current_session'] == 'Session 1'


# ── Back in town ────────────────────────────────────────────────────────────

def test_back_in_town_pays_every_haul_once(party):
    from aose.engine import retainers
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    session = _sessions(app).start(cid, 'uid-alice', adventure='new', name='Barrow')
    _edit(app, aids['Wendel'], lambda s: setattr(s, 'death_state', 'dead'))
    hauls = _example_hauls(app, cid, keys)
    town = alice.get(f'/campaigns/{cid}/town', headers=SPA).json()
    assert town['page'] == 'campaigns/town'
    data = town['data']
    assert all(h['ticked'] for h in data['hauls']) and data['division'] == 'book'
    assert data['session_label'] == 'Session 1'
    ticked = {r['key'] for row in data['roster'] for r in (row, *row['retainers']) if r['survivor']}
    assert ticked == {keys[n] for n in SURVIVORS}                    # Wendel is dead: unticked

    response = alice.post(f'/campaigns/{cid}/town', data={
        'csrf': csrf(alice), 'haul': hauls, 'survivor': [keys[n] for n in SURVIVORS],
        'session_label': 'Session 1'})
    assert response.status_code == 303, response.text
    op = response.headers['location'].rsplit('/', 1)[1]
    preview = alice.get(response.headers['location'], headers=SPA).json()['data']['preview']
    source = preview['source']
    assert source['kind'] == 'town' and source['total'] == 775 and source['leftover'] == 3
    assert source['shares'] == {keys[n]: 193 for n in SURVIVORS}
    assert source['adventure_id'] == session['adventure_id'] and source['close_adventure'] is True
    assert '3 characters and 1 retainer' in preview['reason'] and 'By the book' in preview['reason']
    by_id = {r['assignment_id']: r['details'] for r in preview['recipients']}
    assert by_id[aids['Thorin']]['base_xp'] == 193
    osric = by_id[aids['Bram']]['retainers'][0]
    assert osric['base_xp'] == 193

    # The whole share goes in as one figure: the retainer's -50% and its
    # prime requisite run once, so nothing is lost to per-fight rounding.
    bram = _spec(app, aids['Bram'])
    def gained(amounts):
        retainer = bram.model_copy(deep=True).retainers[0]
        start = retainer.spec.classes[0].xp
        for amount in amounts:
            retainers.grant_retainer_xp(retainer, _xp(app).data, amount)
        return retainer.spec.classes[0].xp - start
    assert osric['xp'][0]['delta'] == gained([193])
    per_award = [15 // 4, 125 // 4, 635 // 4]             # three awards split the same way
    assert gained([193]) >= gained(per_award)

    receipt = _confirm(alice, cid, op)
    shelves = _hauls(alice, cid)
    assert shelves['pending'] == [] and {h['awarded_operation_id'] for h in shelves['awarded']} == {receipt}
    hub = alice.get(f'/campaigns/{cid}/session', headers=SPA).json()['data']
    # Back in town closes the adventure and ends its open session.
    assert hub['session'] is None and hub['pending']['total'] == 0
    assert hub['adventures'][0]['status'] == 'closed'
    thorin_xp = _spec(app, aids['Thorin']).classes[0].xp
    assert thorin_xp == 212                                            # 193 +10% (STR 16)
    assert sum(n * 11 // 10 for n in per_award) == 210                 # what three awards would pay

    _reverse(alice, cid, receipt)
    shelves = _hauls(alice, cid)
    assert sorted(h['id'] for h in shelves['pending']) == sorted(hauls)
    hub = alice.get(f'/campaigns/{cid}/session', headers=SPA).json()['data']
    assert hub['adventure']['status'] == 'open' and hub['session']['status'] == 'open'  # both reopen
    assert _spec(app, aids['Thorin']).classes[0].xp == 0


def test_back_in_town_per_fight(party):
    app, clients, cid, aids, keys = party
    hauls = _example_hauls(app, cid, keys)
    preview = _xp(app).town_preview(cid, 'uid-alice', haul_ids=hauls, division='per_fight',
                                    survivors=[keys[n] for n in SURVIVORS])
    assert preview['source']['shares'] == {keys['Thorin']: 204, keys['Bram']: 204, keys['Osric']: 204,
                                           keys['Mira']: 162}
    assert 'Per fight' in preview['reason']
    assert preview['source']['close_adventure'] is False               # no adventure open


def test_confirm_refuses_a_haul_awarded_meanwhile(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    hauls = _example_hauls(app, cid, keys)
    survivors = [keys['Thorin']]
    first = _xp(app).town_preview(cid, 'uid-alice', haul_ids=hauls, survivors=survivors)
    second = _xp(app).town_preview(cid, 'uid-alice', haul_ids=hauls[:1], survivors=survivors)
    _confirm(alice, cid, first['id'])
    refused = alice.post(f'/campaigns/{cid}/awards/{second["id"]}/confirm', data={'csrf': csrf(alice)})
    assert refused.status_code == 409
    with pytest.raises(Exception) as error:
        _xp(app).town_preview(cid, 'uid-alice', haul_ids=hauls, survivors=survivors)
    assert getattr(error.value, 'status', None) == 409


# ── Record treasure + Divide ────────────────────────────────────────────────

def test_dividing_a_recorded_haul_makes_no_second_haul(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    haul = _haul(app, cid, 'Chest', [keys['Thorin'], keys['Mira']],
                 [{'kind': 'coins', 'label': 'Coins', 'coins': {'gp': 100, 'sp': 30}}])
    page = alice.post(f'/campaigns/{cid}/awards/allocate', headers=SPA, data={
        'csrf': csrf(alice), 'recipient': [aids['Thorin'], aids['Mira']], 'haul': haul}).json()['data']
    assert page['divide_haul'] == {'id': haul, 'name': 'Chest', 'coins': {'gp': 100, 'sp': 30},
                                   'divided': False, 'found': False}
    form = {'csrf': csrf(alice), 'recipient': [aids['Thorin'], aids['Mira']], 'xp_mode': 'each',
            'xp_amount': '0', 'coin_mode': 'pool', 'coin_gp': '100', 'coin_sp': '30', 'haul': haul}
    both = alice.post(f'/campaigns/{cid}/awards/preview', data={
        **form, 'treasure_xp': '1', 'treasure_participant': [keys['Thorin']]})
    assert both.status_code == 400                                     # never recorded twice
    response = alice.post(f'/campaigns/{cid}/awards/preview', data=form)
    assert response.status_code == 303, response.text
    receipt = _confirm(alice, cid, response.headers['location'].rsplit('/', 1)[1])
    pending = _hauls(alice, cid)['pending']
    assert [h['id'] for h in pending] == [haul] and pending[0]['divided_operation_id'] == receipt
    again = alice.post(f'/campaigns/{cid}/awards/preview', data=form)
    assert again.status_code == 409                                    # divided once
    _reverse(alice, cid, receipt)
    pending = _hauls(alice, cid)['pending']
    assert [h['id'] for h in pending] == [haul] and pending[0]['divided_operation_id'] is None


def test_odd_coins_go_to_the_stash(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    form = {'csrf': csrf(alice), 'recipient': [aids['Thorin'], aids['Mira']], 'xp_mode': 'each',
            'xp_amount': '0', 'coin_mode': 'pool', 'coin_gp': '11'}
    assert alice.post(f'/campaigns/{cid}/awards/preview', data=form).status_code == 400   # assign by hand
    response = alice.post(f'/campaigns/{cid}/awards/preview', data={**form, 'odd_coins': 'stash'})
    assert response.status_code == 303, response.text
    preview = alice.get(response.headers['location'], headers=SPA).json()['data']['preview']
    assert [r['details']['coins'] for r in preview['recipients']] == [{'gp': 5}, {'gp': 5}]
    assert preview['stash']['details']['coins'] == {'gp': 1}


# ── sessions, attendance, timeline ──────────────────────────────────────────

def test_attendance_and_default_survivors(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    started = alice.post(f'/campaigns/{cid}/session/start', data={
        'csrf': csrf(alice), 'adventure': 'new', 'adventure_name': 'Into the barrow'})
    assert started.status_code == 303
    hub = alice.get(f'/campaigns/{cid}/session', headers=SPA).json()
    assert hub['page'] == 'campaigns/session'
    data = hub['data']
    assert data['session']['label'] == 'Session 1' and data['adventure']['name'] == 'Into the barrow'
    assert set(data['session']['attendance'].values()) == {'present'}
    assert set(data['session']['attendance']) == set(keys.values())   # PCs and Osric
    bram = next(r for r in data['roster'] if r['name'] == 'Bram')
    assert [r['name'] for r in bram['retainers']] == ['Osric'] and bram['death_state'] == 'alive'

    response = alice.post(f'/campaigns/{cid}/session/attendance', data={
        'csrf': csrf(alice), 'session_id': data['session']['id'], f'att_{keys["Mira"]}': 'away',
        f'att_{keys["Bram"]}': 'pc_along'})
    assert response.status_code == 303, response.text
    # Wendel died; Thorin died and was raised before getting home
    _edit(app, aids['Wendel'], lambda s: setattr(s, 'death_state', 'dead'))
    _edit(app, aids['Thorin'], lambda s: setattr(s, 'death_state', 'alive'))
    town = alice.get(f'/campaigns/{cid}/town', headers=SPA).json()['data']
    ticked = {r['key'] for row in town['roster'] for r in (row, *row['retainers']) if r['survivor']}
    assert ticked == {keys['Thorin'], keys['Bram'], keys['Osric']}    # Mira away, Wendel dead
    # a second session continues the adventure
    alice.post(f'/campaigns/{cid}/session/end', data={'csrf': csrf(alice), 'session_id': data['session']['id']})
    alice.post(f'/campaigns/{cid}/session/start', data={'csrf': csrf(alice), 'adventure': 'continue'})
    data = alice.get(f'/campaigns/{cid}/session', headers=SPA).json()['data']
    assert data['session']['label'] == 'Session 2'
    assert data['adventure']['sessions'] == ['Session 1', 'Session 2']
    assert len(data['adventures']) == 1
    for path in ('/session', '/town'):                                 # the shell renders too
        page = alice.get(f'/campaigns/{cid}{path}')
        assert page.status_code == 200 and 'Session 2' in page.text, path


def test_timeline_cells(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    _sessions(app).start(cid, 'uid-alice', adventure='new')
    goblins, ogre, chest = _example_hauls(app, cid, keys)
    timeline = alice.get(f'/campaigns/{cid}/session', headers=SPA).json()['data']['timeline']
    assert [h['id'] for h in timeline['hauls']] == [goblins, ogre, chest]
    assert [h['kind'] for h in timeline['hauls']] == ['monsters', 'monsters', 'treasure']
    rows = {r['name']: r for r in timeline['rows']}
    assert rows['Mira']['cells'] == ['in', 'back', 'in']
    assert rows['Wendel']['cells'] == ['in', 'died', 'in']
    assert rows['Bram']['retainers'][0]['cells'] == ['in', 'in', 'in']

    response = alice.post(f'/campaigns/{cid}/session/timeline', data={
        'csrf': csrf(alice), 'haul_id': ogre, 'key': keys['Mira'], 'state': 'in'})
    assert response.status_code == 303, response.text
    alice.post(f'/campaigns/{cid}/session/timeline', data={
        'csrf': csrf(alice), 'haul_id': chest, 'key': keys['Thorin'], 'state': 'back'})
    rows = {r['name']: r for r in alice.get(f'/campaigns/{cid}/session', headers=SPA).json()['data']['timeline']['rows']}
    assert rows['Mira']['cells'] == ['in', 'in', 'in'] and rows['Thorin']['cells'] == ['in', 'in', 'back']
    chest_haul = next(h for h in _hauls(alice, cid)['pending'] if h['id'] == chest)
    assert keys['Thorin'] not in [p['key'] for p in chest_haul['participants']]
    assert chest_haul['marks'] == {keys['Thorin']: 'back'}


# ── End fight ───────────────────────────────────────────────────────────────

def test_end_fight_records_a_haul_without_the_held_back(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    _sessions(app).start(cid, 'uid-alice', adventure='new')
    made = alice.post(f'/campaigns/{cid}/encounters', data={'csrf': csrf(alice), 'name': 'Goblin ambush'})
    url = made.headers['location']
    eid = url.rsplit('/', 1)[1]
    token = csrf(alice, url)
    alice.post(f'{url}/monsters', data={'csrf': token, 'monster_id': 'goblin', 'count': '3', 'hp_mode': 'average'})
    goblins = alice.get(url, headers=SPA).json()['data']['encounter']['monsters']
    for goblin in goblins:
        alice.post(f'{url}/monsters/{goblin["mid"]}/hp', data={'csrf': token, 'action': 'damage', 'amount': '9'})
    _edit(app, aids['Wendel'], lambda s: setattr(s, 'death_state', 'dead'))
    fighters = [keys['Thorin'], keys['Bram'], keys['Osric'], keys['Wendel']]
    response = alice.post(f'{url}/end', data={'csrf': token, 'outcome': 'defeated', 'participant': fighters})
    assert response.status_code == 303, response.text
    assert response.headers['location'] == f'/campaigns/{cid}/session'
    haul, = _hauls(alice, cid)['pending']
    assert haul['monster_xp'] == 15 and haul['encounter_id'] == eid
    assert [p['key'] for p in haul['participants']] == fighters
    assert haul['marks'] == {keys['Mira']: 'back', keys['Wendel']: 'died'}
    hub = alice.get(f'/campaigns/{cid}/session', headers=SPA).json()['data']
    encounter, = hub['encounters']
    assert encounter['status'] == 'ended' and encounter['outcome']['haul_id'] == haul['id']
    assert hub['pending']['monster_xp'] == 15
    assert alice.post(f'{url}/end', data={'csrf': token, 'outcome': 'none'}).status_code == 409

    reopened = alice.post(f'{url}/reopen', data={'csrf': token})
    assert reopened.status_code == 303
    assert _hauls(alice, cid)['pending'] == []
    hub = alice.get(f'/campaigns/{cid}/session', headers=SPA).json()['data']
    assert hub['encounters'][0]['status'] == 'running'


def test_end_fight_immediate_makes_a_preview(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    url = alice.post(f'/campaigns/{cid}/encounters', data={'csrf': csrf(alice), 'name': 'Ogre'}).headers['location']
    token = csrf(alice, url)
    alice.post(f'{url}/monsters', data={'csrf': token, 'name': 'Ogre', 'hd': '4+1', 'ac': '5',
                                         'damage': '1d10', 'count': '1'})
    response = alice.post(f'{url}/end', data={'csrf': token, 'outcome': 'partial', 'partial_pct': '50',
                                               'timing': 'immediate', 'participant': [keys['Thorin']]})
    assert response.status_code == 303 and '/awards/' in response.headers['location']
    preview = alice.get(response.headers['location'], headers=SPA).json()['data']['preview']
    assert preview['source']['kind'] == 'monsters' and preview['source']['total'] == 62
    assert _hauls(alice, cid)['pending'] == []


# ── referee only ────────────────────────────────────────────────────────────

def test_pending_xp_stays_with_the_referee(party):
    app, clients, cid, aids, keys = party
    alice, bob = clients['alice'], clients['bob']
    _sessions(app).start(cid, 'uid-alice', adventure='new', name='Barrow')
    _example_hauls(app, cid, keys)
    referee = alice.get(f'/campaigns/{cid}', headers=SPA).json()['data']
    assert referee['pending_xp'] == 775
    assert referee['open_session']['label'] == 'Session 1'
    assert referee['open_session']['adventure']['name'] == 'Barrow'
    assert referee['campaign']['xp_division'] == 'book'
    player = bob.get(f'/campaigns/{cid}', headers=SPA)
    assert player.status_code == 200
    assert 'pending_xp' not in player.text and 'open_session' not in player.text
    sheet = bob.get(f'/campaigns/{cid}/characters/{aids["Bram"]}', headers=SPA)
    assert sheet.status_code == 200 and 'pending_xp' not in sheet.text and '775' not in sheet.text
    for path in ('/session', '/town'):
        assert bob.get(f'/campaigns/{cid}{path}', headers=SPA).status_code == 403


def test_rules_page_saves_the_session_settings(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    rules = alice.get(f'/campaigns/{cid}/rules', headers=SPA).json()['data']
    from aose.campaigns.service import CampaignService
    service = CampaignService(app.state.database)
    service.set_xp_division(cid, 'uid-alice', 'per_fight')
    service.set_monster_xp_timing(cid, 'uid-alice', 'immediate')
    campaign = alice.get(f'/campaigns/{cid}/rules', headers=SPA).json()['data']['campaign']
    assert (campaign['xp_division'], campaign['monster_xp_timing']) == ('per_fight', 'immediate')
    assert rules['campaign']['xp_division'] == 'book'
    with pytest.raises(Exception):
        service.set_xp_division(cid, 'uid-alice', 'whim')


# ── migration ───────────────────────────────────────────────────────────────

def test_old_database_gains_the_session_tables_and_columns(tmp_path):
    from aose.campaigns.repository import add_campaign_columns, ensure_schema, initialize_schema
    from aose.characters.database import Database
    database = Database(tmp_path / 'old.sqlite3')
    with database.transaction() as conn:
        initialize_schema(conn)
        conn.execute('DROP TABLE play_sessions')
        conn.execute('DROP TABLE adventures')
        for table, column in (('campaigns', 'xp_division'), ('campaigns', 'monster_xp_timing'),
                              ('treasure_hauls', 'adventure_id'), ('treasure_hauls', 'encounter_id'),
                              ('treasure_hauls', 'marks'), ('treasure_hauls', 'divided_operation_id'),
                              ('encounters', 'status'), ('encounters', 'outcome')):
            conn.execute(f'ALTER TABLE {table} DROP COLUMN {column}')
        conn.execute("INSERT INTO campaigns(id,name,referee_uid,status) VALUES('c1','C','u1','active')")
        conn.execute("INSERT INTO treasure_hauls(id,campaign_id,name,created_at,updated_at) "
                     "VALUES('h1','c1','Old haul',1,1)")
        conn.execute("INSERT INTO encounters(id,campaign_id,name,combat,created_at,updated_at) "
                     "VALUES('e1','c1','Fighting','{\"round\": 2}',1,1),('e2','c1','Planned','{}',1,1)")
    for _ in range(2):          # idempotent
        with database.transaction() as conn:
            add_campaign_columns(conn)
        ensure_schema(database)
    with database.connect() as conn:
        tables = {r['name'] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {'adventures', 'play_sessions'} <= tables
        campaign = conn.execute('SELECT xp_division,monster_xp_timing FROM campaigns').fetchone()
        assert tuple(campaign) == ('book', 'town')
        haul = conn.execute('SELECT status,marks,adventure_id,divided_operation_id FROM treasure_hauls').fetchone()
        assert tuple(haul) == ('pending', '{}', None, None)
        statuses = dict(conn.execute('SELECT id,status FROM encounters').fetchall())
        assert statuses == {'e1': 'running', 'e2': 'planned'}
