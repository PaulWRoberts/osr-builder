"""The party stash on the award pages: select, allocate, preview and receipts."""
import json

from tests.conftest import request_join_as
from tests.test_campaign_routes import _treasure_campaign, csrf, hosted  # noqa: F401

SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}


def _stash(app, cid):
    from aose.campaigns.party_stash import PartyStashService
    return PartyStashService(app.state.database, app.state.games.get("ose")).stash(cid)[0]


def _with_member(app, cid):
    """Bob joins Alice's campaign as a player (no character needed)."""
    from aose.campaigns.service import CampaignService
    service = CampaignService(app.state.database)
    token = service.invite(cid, 'uid-alice')['token']
    request = request_join_as(service, token, 'uid-bob', 'Bob')
    service.review_join(cid, 'uid-alice', request['id'], True)


def _preview(client, cid, **fields):
    return client.post(f'/campaigns/{cid}/awards/preview', data={'csrf': csrf(client), **fields})


def test_referee_awards_to_stash_only(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    response = _preview(alice, cid, stash='1', coin_mode='pool', coin_gp='7',
                        lines_stash=json.dumps([{'kind': 'gem', 'value': 10, 'count': 1}]))
    assert response.status_code == 303, response.text
    page = alice.get(response.headers['location'], headers=SPA).json()['data']['preview']
    assert page['recipients'] == [] and page['stash']['details']['coins'] == {'gp': 7}
    confirmed = alice.post(response.headers['location'] + '/confirm', data={'csrf': csrf(alice)})
    assert confirmed.status_code == 303, confirmed.text
    stash = _stash(app, cid)
    assert sum(c.count for c in stash.coins if c.denom == 'gp') == 7
    assert [(g.value, g.count) for g in stash.gems] == [(10, 1)]


def test_pool_split_counts_stash_as_a_share(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    fields = {'recipient': aid, 'stash': '1', 'xp_mode': 'each', 'xp_amount': '0',
              'coin_mode': 'pool', 'coin_gp': '11'}
    for denom in ('pp', 'gp', 'ep', 'sp', 'cp'):
        fields[f'coin_extra_{denom}_{aid}'] = '0'
        fields[f'coin_extra_{denom}_stash'] = '0'
    refused = _preview(alice, cid, **fields)
    assert refused.status_code == 400
    assert refused.json()['detail'] == 'Assign all 1 remaining GP coins.'
    response = _preview(alice, cid, **{**fields, 'coin_extra_gp_stash': '1'})
    assert response.status_code == 303, response.text
    page = alice.get(response.headers['location'], headers=SPA).json()['data']['preview']
    recipient, = page['recipients']
    assert recipient['details']['coins'] == {'gp': 5}
    assert page['stash']['details']['coins'] == {'gp': 6}


def test_stash_only_xp_is_refused(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    for mode in ('each', 'party'):
        response = _preview(alice, cid, stash='1', xp_mode=mode, xp_amount='50')
        assert response.status_code == 400, mode
        assert response.json()['detail'] == "The party stash can't take XP."
    assert _stash(app, cid).coins == []


def test_no_recipient_at_all_is_refused(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    response = _preview(alice, cid, xp_mode='each', xp_amount='0')
    assert response.status_code == 400
    assert 'Select each recipient once.' in response.text


def test_allocate_payload_carries_the_stash(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    only = alice.post(f'/campaigns/{cid}/awards/allocate', data={'csrf': csrf(alice), 'stash': '1'},
                      headers=SPA)
    assert only.status_code == 200, only.text
    data = only.json()['data']
    assert data['stash'] is True and data['recipients'] == []
    both = alice.post(f'/campaigns/{cid}/awards/allocate',
                      data={'csrf': csrf(alice), 'recipient': aid, 'stash': '1'}).text
    assert 'name="lines_stash"' in both and 'name="coin_extra_gp_stash"' in both
    neither = alice.post(f'/campaigns/{cid}/awards/allocate', data={'csrf': csrf(alice), 'recipient': aid},
                         headers=SPA).json()['data']
    assert neither['stash'] is False


def test_player_cannot_award_to_stash(hosted):
    app, clients = hosted
    bob = clients['bob']
    _, cid, _ = _treasure_campaign(app)
    _with_member(app, cid)
    token = csrf(bob)
    assert bob.get(f'/campaigns/{cid}/awards/new?stash=1').status_code == 403
    assert bob.post(f'/campaigns/{cid}/awards/allocate',
                    data={'csrf': token, 'stash': '1'}).status_code == 403
    response = bob.post(f'/campaigns/{cid}/awards/preview', data={
        'csrf': token, 'stash': '1', 'coin_gp': '7'})
    assert response.status_code == 403
    assert _stash(app, cid).coins == []


def test_stash_receipt_disguised_for_player_true_for_referee(hosted):
    app, clients = hosted
    alice, bob = clients['alice'], clients['bob']
    _, cid, _ = _treasure_campaign(app)
    _with_member(app, cid)
    response = _preview(alice, cid, stash='1', lines_stash=json.dumps([
        {'kind': 'enchanted', 'catalog_id': 'sword', 'enchantment_id': 'sword_plus_1',
         'count': 1, 'appearance': 'a notched blade'}]))
    assert response.status_code == 303, response.text
    preview_page = alice.get(response.headers['location']).text
    assert 'Party stash' in preview_page and 'Sword +1' in preview_page
    receipt = alice.post(response.headers['location'] + '/confirm', data={'csrf': csrf(alice)})
    assert receipt.status_code == 303, receipt.text
    referee_page = alice.get(receipt.headers['location']).text
    assert 'Party stash' in referee_page and 'Sword +1' in referee_page
    player_page = bob.get(receipt.headers['location'])
    assert player_page.status_code == 200, player_page.text
    assert 'Party stash' in player_page.text and 'a notched blade' in player_page.text
    assert 'Sword +1' not in player_page.text and 'sword_plus_1' not in player_page.text
