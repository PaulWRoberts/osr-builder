"""Regression tests for the session flow's review findings: one fight's XP is
never held or paid twice, a confirm refuses hauls changed since they were
priced, players' receipts carry no haul figures, Back in town ends the
session it closes, hauls between sessions join the open adventure, sheet
initiative skips ended fights, only pending treasure divides, an unknown
encounter is refused and nobody gets an empty receipt."""
import json
import re

from tests.test_campaign_routes import _treasure_campaign, csrf, hosted  # noqa: F401
from tests.test_encounter_at_the_table import _goblins, _sheet_initiative
from tests.test_encounters import SPA, _encounter, _page
from tests.test_session_xp_flow import (  # noqa: F401
    _confirm, _example_hauls, _haul, _hauls, _reverse, _sessions, _spec, _xp, party)


def _ogre(client, cid, name='Ogre'):
    url = client.post(f'/campaigns/{cid}/encounters', data={'csrf': csrf(client), 'name': name}).headers['location']
    token = csrf(client, url)
    client.post(f'{url}/monsters', data={'csrf': token, 'name': 'Ogre', 'hd': '4+1', 'ac': '5',
                                         'damage': '1d10', 'count': '1'})
    return url, url.rsplit('/', 1)[1], token


OGRE = json.dumps([{'name': 'Ogre', 'hd': '4+1', 'count': 1}])


def test_monster_xp_from_an_encounter_then_end_fight_holds_it_once(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    url, eid, token = _ogre(alice, cid)
    held = alice.post(f'/campaigns/{cid}/xp/monsters', data={
        'csrf': csrf(alice), 'participant': [keys['Thorin']], 'monsters': OGRE, 'encounter': eid})
    assert held.status_code == 303, held.text
    assert _page(alice, url)['encounter']['status'] == 'ended'          # holding it ends the fight
    again = alice.post(f'{url}/end', data={'csrf': token, 'outcome': 'defeated', 'participant': [keys['Thorin']]})
    assert again.status_code == 409
    twice = alice.post(f'/campaigns/{cid}/xp/monsters', data={
        'csrf': csrf(alice), 'participant': [keys['Thorin']], 'monsters': OGRE, 'encounter': eid,
        'timing': 'immediate'})
    assert twice.status_code == 409
    assert len(_hauls(alice, cid)['pending']) == 1


def test_immediate_end_fight_ends_on_confirm_and_cannot_pay_twice(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    url, eid, token = _ogre(alice, cid)
    form = {'csrf': token, 'outcome': 'defeated', 'timing': 'immediate', 'participant': [keys['Thorin']]}
    first = alice.post(f'{url}/end', data=form)
    second = alice.post(f'{url}/end', data=form)                       # a double submit
    assert first.status_code == second.status_code == 303
    assert _page(alice, url)['encounter']['status'] != 'ended'          # nothing confirmed yet
    receipt = _confirm(alice, cid, first.headers['location'].rsplit('/', 1)[1])
    paid = _spec(app, aids['Thorin']).classes[0].xp
    assert paid > 0
    encounter = _page(alice, url)['encounter']
    assert encounter['status'] == 'ended' and encounter['outcome']['operation_id'] == receipt
    refused = alice.post(f'/campaigns/{cid}/awards/{second.headers["location"].rsplit("/", 1)[1]}/confirm',
                         data={'csrf': csrf(alice)})
    assert refused.status_code == 409
    assert alice.post(f'{url}/reopen', data={'csrf': token}).status_code == 409   # reverse first
    assert _spec(app, aids['Thorin']).classes[0].xp == paid
    _reverse(alice, cid, receipt)
    assert _page(alice, url)['encounter']['status'] == 'running'        # reversal runs it again
    assert alice.post(f'{url}/end', data=form).status_code == 303


def test_confirm_refuses_a_haul_changed_since_it_was_priced(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    chest = _haul(app, cid, 'Chest', [keys['Thorin']], [{'kind': 'coins', 'label': 'Coins', 'coins': {'gp': 100}}])
    town = _xp(app).town_preview(cid, 'uid-alice', haul_ids=[chest], survivors=[keys['Thorin']])
    back = _xp(app).return_preview(cid, 'uid-alice', chest, survivors=[keys['Thorin']])
    haul = _hauls(alice, cid)['pending'][0]
    _xp(app).update(cid, 'uid-alice', chest, haul['revision'], name='Chest', note='', participants=[keys['Thorin']],
                    entries=[{'kind': 'coins', 'label': 'Coins', 'coins': {'gp': 5000}}])
    for preview in (town, back):
        refused = alice.post(f'/campaigns/{cid}/awards/{preview["id"]}/confirm', data={'csrf': csrf(alice)})
        assert refused.status_code == 409 and 'changed' in refused.text
    assert _spec(app, aids['Thorin']).classes[0].xp == 0


def test_players_receipts_carry_no_haul_figures(party):
    app, clients, cid, aids, keys = party
    alice, bob = clients['alice'], clients['bob']
    hauls = _example_hauls(app, cid, keys)
    survivors = [keys['Thorin'], keys['Bram'], keys['Osric']]
    preview = _xp(app).town_preview(cid, 'uid-alice', haul_ids=hauls, survivors=survivors)
    receipt = _confirm(alice, cid, preview['id'])
    referee = alice.get(f'/campaigns/receipts/{receipt}', headers=SPA).json()['data']
    assert referee['receipt']['source']['hauls'] if 'receipt' in referee else referee['source']['hauls']
    player = bob.get(f'/campaigns/receipts/{receipt}', headers=SPA)
    assert player.status_code == 200
    body = player.json()['data']
    source = (body.get('receipt') or body)['source']
    assert set(source) <= {'kind', 'division', 'total', 'each', 'leftover', 'partial_pct', 'subtotal', 'shares'}
    assert set(source['shares']) == {keys['Bram'], keys['Osric']}      # only Bob's own
    for secret in ('Chest', 'haul_ids', 'treasure_xp', 'magic_xp'):
        assert secret not in player.text, secret
    # The haul's total, as a figure: not inside a random hex id ("…796359220").
    assert not re.search(r'(?<![0-9a-f])635(?![0-9a-f])', player.text)


def test_back_in_town_ends_its_session_and_new_hauls_join_the_open_adventure(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    session = _sessions(app).start(cid, 'uid-alice', adventure='new', name='Barrow')
    alice.post(f'/campaigns/{cid}/session/end', data={'csrf': csrf(alice), 'session_id': session['id']})
    # Recorded between sessions: joins the open adventure and is ticked in town.
    chest = _haul(app, cid, 'Chest', [keys['Thorin']], [{'kind': 'coins', 'label': 'Coins', 'coins': {'gp': 50}}])
    assert _hauls(alice, cid)['pending'][0]['adventure_id'] == session['adventure_id']
    with app.state.database.transaction() as conn:   # an older haul outside any adventure
        conn.execute("UPDATE treasure_hauls SET adventure_id=NULL WHERE id=?", (chest,))
    town = alice.get(f'/campaigns/{cid}/town', headers=SPA).json()['data']
    assert [h['ticked'] for h in town['hauls']] == [True]

    _sessions(app).start(cid, 'uid-alice', adventure='continue')
    preview = _xp(app).town_preview(cid, 'uid-alice', haul_ids=[chest], survivors=[keys['Thorin']])
    receipt = _confirm(alice, cid, preview['id'])
    hub = alice.get(f'/campaigns/{cid}/session', headers=SPA).json()['data']
    assert hub['session'] is None and hub['adventure'] is None
    later = _haul(app, cid, 'Later', [keys['Thorin']], [{'kind': 'coins', 'label': 'Coins', 'coins': {'gp': 5}}])
    assert next(h for h in _hauls(alice, cid)['pending'] if h['id'] == later)['adventure_id'] is None
    _reverse(alice, cid, receipt)
    hub = alice.get(f'/campaigns/{cid}/session', headers=SPA).json()['data']
    assert hub['session']['label'] == 'Session 2' and hub['adventure']['status'] == 'open'


def test_sheet_initiative_skips_an_ended_fight(hosted):
    app, clients = hosted
    alice = clients['alice']
    thorin, cid, aid = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    _goblins(alice, url, token, 1)
    alice.post(f'{url}/party', data={'csrf': token, 'member': f'character:{aid}'})
    alice.post(f'{url}/turn', data={'csrf': token, 'action': 'start'})
    assert alice.post(f'{url}/end', data={'csrf': token, 'outcome': 'none'}).status_code == 303
    before = _page(alice, url)['encounter']
    _sheet_initiative(alice, thorin)
    after = _page(alice, url)['encounter']
    assert after['revision'] == before['revision'] and after['log'] == before['log']


def test_only_pending_treasure_can_be_divided(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    monsters = _xp(app).record_monster_haul(cid, 'uid-alice', participants=[keys['Thorin']],
                                            monsters=[{'name': 'Ogre', 'hd': '4+1'}])['id']
    chest = _haul(app, cid, 'Chest', [keys['Thorin']], [{'kind': 'coins', 'label': 'Coins', 'coins': {'gp': 10}}])
    _confirm(alice, cid, _xp(app).town_preview(cid, 'uid-alice', haul_ids=[chest],
                                               survivors=[keys['Thorin']])['id'])
    for haul in (monsters, chest):
        response = alice.post(f'/campaigns/{cid}/awards/preview', data={
            'csrf': csrf(alice), 'recipient': [aids['Thorin']], 'xp_mode': 'each', 'xp_amount': '0',
            'coin_mode': 'pool', 'coin_gp': '10', 'haul': haul})
        assert response.status_code in (400, 409), haul


def test_monster_xp_refuses_an_unknown_encounter(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    for timing in ('town', 'immediate'):
        response = alice.post(f'/campaigns/{cid}/xp/monsters', data={
            'csrf': csrf(alice), 'participant': [keys['Thorin']], 'monsters': OGRE,
            'encounter': 'not-an-encounter', 'timing': timing})
        assert response.status_code == 404, timing
    assert _hauls(alice, cid)['pending'] == []


def test_nobody_gets_an_empty_receipt(party):
    app, clients, cid, aids, keys = party
    # Per fight: Mira was in no fight, so she gains nothing and gets no receipt.
    chest = _haul(app, cid, 'Chest', [keys['Thorin']], [{'kind': 'coins', 'label': 'Coins', 'coins': {'gp': 40}}])
    preview = _xp(app).town_preview(cid, 'uid-alice', haul_ids=[chest], division='per_fight',
                                    survivors=[keys['Thorin'], keys['Mira']])
    assert {r['assignment_id'] for r in preview['recipients']} == {aids['Thorin']}
    # Only Bram's retainer made it home: Bram carries Osric's share with none of his own.
    preview = _xp(app).town_preview(cid, 'uid-alice', haul_ids=[chest], survivors=[keys['Osric']])
    bram, = preview['recipients']
    assert bram['assignment_id'] == aids['Bram'] and bram['details']['base_xp'] == 0
    assert bram['details']['retainers'][0]['base_xp'] == 40


def test_rules_form_saves_the_session_settings(party):
    app, clients, cid, aids, keys = party
    alice = clients['alice']
    page = alice.get(f'/campaigns/{cid}/rules', headers=SPA).json()['data']
    response = alice.post(f'/campaigns/{cid}/rules', data={
        'csrf': csrf(alice), 'rules_revision': str(page['campaign']['rules_revision']),
        'xp_division': 'per_fight', 'monster_xp_timing': 'immediate'})
    assert response.status_code == 303, response.text
    campaign = alice.get(f'/campaigns/{cid}/rules', headers=SPA).json()['data']['campaign']
    assert (campaign['xp_division'], campaign['monster_xp_timing']) == ('per_fight', 'immediate')
