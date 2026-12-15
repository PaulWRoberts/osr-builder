"""Treasure package pages and the award pre-fill: referee-only routes, the
allocate page's package payload, and that package names and true item names
never reach a player."""
import json
import re

from tests.conftest import request_join_as
from tests.test_campaign_routes import (  # noqa: F401
    _treasure_campaign, complete_created_character, csrf, hosted, seeded_id)

SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}
SWORD = {'kind': 'enchanted', 'catalog_id': 'sword', 'enchantment_id': 'sword_plus_1',
         'count': 1, 'identified': False, 'appearance': 'a notched blade'}


def _join(app, cid, name, *, character=False):
    """``name`` joins Alice's campaign as a player, optionally with their seeded character."""
    from aose.campaigns.service import CampaignService
    service = CampaignService(app.state.database)
    token = service.invite(cid, 'uid-alice')['token']
    request = request_join_as(service, token, f'uid-{name}', name.capitalize())
    service.review_join(cid, 'uid-alice', request['id'], True)
    if character:
        slug = seeded_id(app, f'uid-{name}')
        return slug, complete_created_character(app, cid, f'uid-{name}', slug)['id']
    return None


def _create(client, cid, **fields):
    data = {'csrf': csrf(client), 'name': 'Goblin purse', 'note': '', 'xp': '0', **fields}
    return client.post(f'/campaigns/{cid}/packages', data=data)


def _packages(client, cid):
    response = client.get(f'/campaigns/{cid}/packages', headers=SPA)
    assert response.status_code == 200, response.text
    return response.json()['data']


def test_referee_creates_edits_duplicates_deletes_package(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    new = alice.get(f'/campaigns/{cid}/packages/new', headers=SPA)
    assert new.status_code == 200, new.text
    assert new.json()['page'] == 'campaigns/package_edit'
    assert new.json()['data']['package'] is None and new.json()['data']['acquisition']['shop']

    created = _create(alice, cid, name='Dragon hoard', note='Under the mountain', xp='300',
                      coin_gp='100', coin_sp='0', keep='1',
                      lines=json.dumps([SWORD, {'kind': 'catalog', 'catalog_id': 'arrow', 'count': 20}]))
    assert created.status_code == 303, created.text
    assert created.headers['location'] == f'/campaigns/{cid}/packages'
    listing = _packages(alice, cid)
    package, = listing['ready']
    assert listing['awarded'] == []
    assert (package['name'], package['note'], package['xp'], package['coins'], package['keep']) == (
        'Dragon hoard', 'Under the mountain', 300, {'gp': 100}, True)
    assert package['lines'][0]['identified'] is False and package['lines'][1]['count'] == 20
    page = alice.get(f'/campaigns/{cid}/packages').text
    assert 'Dragon hoard' in page and '300 XP · 100 gp · 2 items' in page

    pid = package['id']
    editor = alice.get(f'/campaigns/{cid}/packages/{pid}', headers=SPA).json()
    assert editor['page'] == 'campaigns/package_edit'
    assert editor['data']['package']['id'] == pid and 'not_usable' not in json.dumps(editor['data'])
    saved = alice.post(f'/campaigns/{cid}/packages/{pid}', data={
        'csrf': csrf(alice), 'revision': str(package['revision']), 'name': 'Dragon hoard',
        'note': '', 'xp': '250', 'coin_gp': '90', 'lines': json.dumps([SWORD])})
    assert saved.status_code == 303, saved.text
    edited, = _packages(alice, cid)['ready']
    assert (edited['xp'], edited['coins'], edited['keep'], len(edited['lines'])) == (250, {'gp': 90}, False, 1)
    stale = alice.post(f'/campaigns/{cid}/packages/{pid}', data={
        'csrf': csrf(alice), 'revision': str(package['revision']), 'name': 'Stale', 'xp': '0'})
    assert stale.status_code == 409
    refused = alice.post(f'/campaigns/{cid}/packages/{pid}', data={
        'csrf': csrf(alice), 'revision': str(edited['revision']), 'name': '', 'xp': '0'})
    assert refused.status_code == 400 and refused.json()['detail']

    copied = alice.post(f'/campaigns/{cid}/packages/{pid}/duplicate', data={'csrf': csrf(alice)})
    assert copied.status_code == 303, copied.text
    names = sorted(p['name'] for p in _packages(alice, cid)['ready'])
    assert names == ['Copy of Dragon hoard', 'Dragon hoard']
    deleted = alice.post(f'/campaigns/{cid}/packages/{pid}/delete', data={'csrf': csrf(alice)})
    assert deleted.status_code == 303, deleted.text
    assert [p['name'] for p in _packages(alice, cid)['ready']] == ['Copy of Dragon hoard']


def test_member_and_stranger_blocked(hosted):
    from aose.campaigns.packages import PackagesService
    app, clients = hosted
    alice, bob, eve = clients['alice'], clients['bob'], clients['eve']
    _, cid, _ = _treasure_campaign(app)
    _join(app, cid, 'bob')
    service = PackagesService(app.state.database, app.state.games.get("ose"))
    package = service.create(cid, 'uid-alice', name='Vampire hoard', xp=10)
    pid = package['id']
    for client, status in ((bob, 403), (eve, 404)):
        token = csrf(client)
        for url in (f'/campaigns/{cid}/packages', f'/campaigns/{cid}/packages/new',
                    f'/campaigns/{cid}/packages/{pid}', f'/campaigns/{cid}/awards/new?package={pid}'):
            response = client.get(url)
            assert response.status_code == status, (url, response.status_code)
            assert 'Vampire hoard' not in response.text
        posts = {f'/campaigns/{cid}/packages': {'name': 'Mine', 'xp': '0'},
                 f'/campaigns/{cid}/packages/{pid}': {'name': 'Mine', 'xp': '0', 'revision': '1'},
                 f'/campaigns/{cid}/packages/{pid}/duplicate': {},
                 f'/campaigns/{cid}/packages/{pid}/delete': {}}
        for url, fields in posts.items():
            response = client.post(url, data={'csrf': token, **fields})
            assert response.status_code == status, (url, response.status_code)
            assert 'Vampire hoard' not in response.text
    listing = service.list(cid, 'uid-alice')
    assert [(p['name'], p['revision']) for p in listing['ready']] == [('Vampire hoard', 1)]
    assert alice.get(f'/campaigns/{cid}/awards/new?package={pid}').status_code == 200


def test_allocate_prefills_from_package(hosted):
    from aose.campaigns.packages import PackagesService
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    package = PackagesService(app.state.database, app.state.games.get("ose")).create(
        cid, 'uid-alice', name='Ogre sack', xp=120, coins={'gp': 30}, lines=[SWORD])
    pid = package['id']
    select = alice.get(f'/campaigns/{cid}/awards/new?package={pid}')
    assert select.status_code == 200
    assert 'Awarding: Ogre sack' in select.text
    assert f'name="package" value="{pid}"' in select.text
    assert not re.search(r'<input[^>]*checked', select.text)  # nothing pre-ticked

    def allocate(**fields):
        response = alice.post(f'/campaigns/{cid}/awards/allocate',
                              data={'csrf': csrf(alice), 'package': pid, **fields}, headers=SPA)
        assert response.status_code == 200, response.text
        return response.json()['data']

    data = allocate(recipient=aid)
    assert (data['package']['id'], data['package']['xp'], data['package']['coins']) == (pid, 120, {'gp': 30})
    assert data['package']['lines'][0]['enchantment_id'] == 'sword_plus_1'
    assert data['package_target'] == aid
    assert allocate(recipient=aid, stash='1')['package_target'] == 'stash'
    assert allocate(stash='1')['package_target'] == 'stash'
    html = alice.post(f'/campaigns/{cid}/awards/allocate',
                      data={'csrf': csrf(alice), 'package': pid, 'recipient': aid}).text
    assert f'name="package" value="{pid}"' in html
    plain = alice.post(f'/campaigns/{cid}/awards/allocate', data={'csrf': csrf(alice), 'recipient': aid},
                       headers=SPA).json()['data']
    assert plain['package'] is None

    # preview carries the package: leftovers offered, and confirm can save them
    response = alice.post(f'/campaigns/{cid}/awards/preview', data={
        'csrf': csrf(alice), 'package': pid, 'recipient': aid, 'xp_mode': 'party', 'xp_amount': '100',
        f'xp_extra_{aid}': '0', 'coin_mode': 'pool', 'coin_gp': '30', 'coin_extra_gp_' + aid: '0',
        f'lines_{aid}': '[]'})
    assert response.status_code == 303, response.text
    preview = alice.get(response.headers['location'], headers=SPA).json()['data']['preview']
    assert preview['package']['leftovers']['xp'] == 20
    html = alice.get(response.headers['location']).text
    assert 'Not in this award' in html and 'name="save_leftovers"' in html and 'Sword +1' in html
    confirmed = alice.post(response.headers['location'] + '/confirm',
                           data={'csrf': csrf(alice), 'save_leftovers': '1'})
    assert confirmed.status_code == 303, confirmed.text
    listing = _packages(alice, cid)
    assert [p['name'] for p in listing['awarded']] == ['Ogre sack']
    rest, = listing['ready']
    assert rest['name'] == 'Rest of Ogre sack' and rest['xp'] == 20 and len(rest['lines']) == 1
    receipt = alice.get(confirmed.headers['location']).text
    assert 'Ogre sack' in receipt


def test_no_package_or_true_name_leak_to_player(hosted):
    from aose.campaigns.packages import PackagesService
    app, clients = hosted
    alice, bob = clients['alice'], clients['bob']
    _, cid, _ = _treasure_campaign(app)
    slug, _ = _join(app, cid, 'bob', character=True)
    pid = PackagesService(app.state.database, app.state.games.get("ose")).create(
        cid, 'uid-alice', name='Vampire hoard', lines=[SWORD])['id']
    response = alice.post(f'/campaigns/{cid}/awards/preview', data={
        'csrf': csrf(alice), 'package': pid, 'stash': '1', 'lines_stash': json.dumps([SWORD])})
    assert response.status_code == 303, response.text
    confirmed = alice.post(response.headers['location'] + '/confirm', data={'csrf': csrf(alice)})
    assert confirmed.status_code == 303, confirmed.text
    receipt_url = confirmed.headers['location']
    assert 'Vampire hoard' in alice.get(receipt_url).text  # the referee's receipt names it

    roster = bob.get(f'/campaigns/{cid}')
    assert 'a notched blade' in roster.text  # the stash shows the disguise
    pages = []
    for url in (f'/campaigns/{cid}', receipt_url, f'/campaigns/{cid}/activity', '/campaigns/receipts',
                f'/character/{slug}'):
        for headers in ({}, SPA):
            page = bob.get(url, headers=headers)
            assert page.status_code == 200, (url, page.text)
            pages.append((url, page.text))
    for url, text in pages:
        assert 'Vampire hoard' not in text, url
        assert 'Sword +1' not in text, url


def test_unavailable_lines_marked_in_editor_and_prefill(hosted):
    from aose.campaigns.packages import PackagesService
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    data = app.state.games.get("ose")
    item = next(i for i in data.items.values()
                if i.source != 'ose_core' and i.item_type not in ('animal', 'vehicle', 'magic', 'container'))
    with app.state.database.transaction() as conn:
        conn.execute('UPDATE campaigns SET ruleset=? WHERE id=?',
                     (json.dumps({'content_sources': [item.source]}), cid))
    pid = PackagesService(app.state.database, data).create(
        cid, 'uid-alice', name='Old loot', lines=[{'kind': 'catalog', 'catalog_id': item.id}])['id']
    with app.state.database.transaction() as conn:
        rules = json.loads(conn.execute('SELECT ruleset FROM campaigns WHERE id=?', (cid,)).fetchone()['ruleset'] or '{}')
        rules['content_sources'] = []
        conn.execute('UPDATE campaigns SET ruleset=? WHERE id=?', (json.dumps(rules), cid))
    editor = alice.get(f'/campaigns/{cid}/packages/{pid}').text
    assert 'Unavailable: ' in editor and 'data-unavailable-note' in editor
    allocate = alice.post(f'/campaigns/{cid}/awards/allocate',
                          data={'csrf': csrf(alice), 'package': pid, 'recipient': aid}).text
    assert 'Unavailable: ' in allocate
    refused = alice.post(f'/campaigns/{cid}/awards/preview', data={
        'csrf': csrf(alice), 'package': pid, 'recipient': aid,
        f'lines_{aid}': json.dumps([{'kind': 'catalog', 'catalog_id': item.id}])})
    assert refused.status_code == 400, refused.text
    assert refused.json()['detail'] == f'Thorin: {item.name}: This item is disabled by the content rules.'
    saved = alice.post(f'/campaigns/{cid}/packages/{pid}', data={
        'csrf': csrf(alice), 'revision': '1', 'name': 'Old loot',
        'lines': json.dumps([{'kind': 'catalog', 'catalog_id': item.id}])})
    assert saved.status_code == 400 and saved.json()['detail'].startswith('Item 1: ')
