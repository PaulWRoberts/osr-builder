"""Party stash over HTTP: the sheet's Move control, the pane, the roster."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

from aose.web.app import create_app
from tests.test_campaign_routes import complete_created_character, hosted, seeded_id  # noqa: F401
from tests.conftest import create_campaign_as, request_join_as
from aose.paths import game_dir

ROOT = Path(__file__).resolve().parents[1]
SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}


def party(app):
    """Alice referees; Bob and Eve each play one assigned character."""
    from aose.campaigns.service import CampaignService
    service = CampaignService(app.state.database)
    cid = create_campaign_as(service, 'uid-alice', 'The Black March', 'Referee')['id']
    token = service.invite(cid, 'uid-alice')['token']
    ids = {}
    for name in ('bob', 'eve'):
        request = request_join_as(service, token, f'uid-{name}', name.capitalize())
        service.review_join(cid, 'uid-alice', request['id'], True)
        ids[name] = seeded_id(app, f'uid-{name}')
        complete_created_character(app, cid, f'uid-{name}', ids[name])
    return cid, ids


def give(app, uid, character_id, **fields):
    from aose.characters.database import HostedCharacters
    from aose.characters.storage import load_character, save_character
    from aose.models import CharacterSpec
    owner = HostedCharacters(app.state.database, uid, app.state.games)
    spec = load_character(character_id, owner)
    save_character(character_id, CharacterSpec.model_validate(spec.model_dump() | fields), owner)


def sheet(client, character_id):
    payload = client.get(f'/character/{character_id}', headers=SPA).json()
    version = payload['versions'][character_id]
    return payload['data'], {'revision': version['revision'], 'character_identity': version['identity']}


def move(client, character_id, stamp, **form):
    return client.post(f'/character/{character_id}/inventory/move', data={**stamp, **form})


def test_deposit_then_another_member_withdraws(hosted):
    app, clients = hosted
    cid, ids = party(app)
    give(app, 'uid-bob', ids['bob'], items=[{'instance_id': 'arr', 'catalog_id': 'arrow', 'count': 20}])
    data, stamp = sheet(clients['bob'], ids['bob'])
    assert {'kind': 'party', 'id': None, 'label': 'Party stash'} in data['move_targets']
    assert data['party_stash']['group']['kind'] == 'party'
    response = move(clients['bob'], ids['bob'], stamp, category='item', instance_id='arr',
                    count='5', src_kind='carried', dest_kind='party')
    assert response.status_code == 303, response.text

    data, stamp = sheet(clients['eve'], ids['eve'])
    row = data['party_stash']['group']['ammo'][0]
    assert row['count'] == 5
    response = move(clients['eve'], ids['eve'], stamp, category='ammo', instance_id=row['instance_id'],
                    count='5', src_kind='party', src_id='', dest_kind='carried')
    assert response.status_code == 303, response.text
    data, _ = sheet(clients['eve'], ids['eve'])
    assert data['party_stash']['group']['ammo'] == []
    eve_items = {i['name']: i['count'] for i in data['sheet']['inventory_groups'][0]['ammo']}
    assert sum(eve_items.values()) == 5


def test_double_submitted_withdraw_is_refused(hosted):
    app, clients = hosted
    cid, ids = party(app)
    give(app, 'uid-bob', ids['bob'], coins=[{'denom': 'gp', 'count': 50}])
    _, stamp = sheet(clients['bob'], ids['bob'])
    assert move(clients['bob'], ids['bob'], stamp, category='coin', denom='gp', count='50',
                src_kind='carried', dest_kind='party').status_code == 303
    _, stamp = sheet(clients['eve'], ids['eve'])
    form = dict(category='coin', denom='gp', count='20', src_kind='party', dest_kind='carried')
    assert move(clients['eve'], ids['eve'], stamp, **form).status_code == 303
    # the same form again (double click / second tab): stale revision
    assert move(clients['eve'], ids['eve'], stamp, **form).status_code == 409
    data, _ = sheet(clients['eve'], ids['eve'])
    assert data['party_stash']['group']['coins'] == [{'denom': 'gp', 'count': 30}]


def test_taking_more_than_is_there_is_a_conflict(hosted):
    app, clients = hosted
    cid, ids = party(app)
    give(app, 'uid-bob', ids['bob'], coins=[{'denom': 'sp', 'count': 10}])
    _, stamp = sheet(clients['bob'], ids['bob'])
    move(clients['bob'], ids['bob'], stamp, category='coin', denom='sp', count='10',
         src_kind='carried', dest_kind='party')
    _, stamp = sheet(clients['eve'], ids['eve'])
    response = move(clients['eve'], ids['eve'], stamp, category='coin', denom='sp', count='11',
                    src_kind='party', dest_kind='carried')
    assert response.status_code == 409
    data, _ = sheet(clients['eve'], ids['eve'])
    assert data['party_stash']['group']['coins'] == [{'denom': 'sp', 'count': 10}]


def test_unassigned_character_has_no_party_stash(hosted):
    app, clients = hosted
    party(app)
    from aose.characters.database import HostedCharacters
    from aose.characters.storage import list_character_ids
    owner = HostedCharacters(app.state.database, 'uid-alice')
    alices = list_character_ids(owner)[0]   # the referee's own, unassigned
    data, stamp = sheet(clients['alice'], alices)
    assert data['party_stash'] is None
    assert all(t['kind'] != 'party' for t in data['move_targets'])
    response = move(clients['alice'], alices, stamp, category='coin', denom='gp', count='1',
                    src_kind='carried', dest_kind='party')
    assert response.status_code == 404


def test_local_mode_refuses_the_party_kind(tmp_path):
    from aose.characters.storage import list_character_ids
    app = create_app(data_dir=game_dir("ose"), characters_dir=tmp_path / 'characters',
                     drafts_dir=tmp_path / 'drafts', settings_path=tmp_path / 'settings.json',
                     examples_dir=ROOT / 'examples')
    client = TestClient(app, follow_redirects=False)
    client.get('/')
    character_id = list_character_ids(tmp_path / 'characters')[0]
    data = client.get(f'/character/{character_id}', headers=SPA).json()['data']
    assert data['party_stash'] is None
    response = client.post(f'/character/{character_id}/inventory/move', data={
        'category': 'coin', 'denom': 'gp', 'count': '1', 'src_kind': 'carried', 'dest_kind': 'party'})
    assert response.status_code == 400


def test_unidentified_stays_disguised_and_referee_identifies(hosted):
    app, clients = hosted
    cid, ids = party(app)
    give(app, 'uid-bob', ids['bob'], items=[{'instance_id': 'p', 'catalog_id': 'potion_healing',
                                             'identified': False, 'appearance': 'Fizzing red draught'}])
    _, stamp = sheet(clients['bob'], ids['bob'])
    assert move(clients['bob'], ids['bob'], stamp, category='item', instance_id='p',
                src_kind='carried', dest_kind='party').status_code == 303
    data, _ = sheet(clients['eve'], ids['eve'])
    assert 'Healing' not in repr(data['party_stash'])
    assert data['party_stash']['group']['loose'][0]['name'] == 'Fizzing red draught (unidentified)'

    player_roster = clients['eve'].get(f'/campaigns/{cid}', headers=SPA).json()['data']
    assert 'Healing' not in repr(player_roster['party_stash'])
    roster = clients['alice'].get(f'/campaigns/{cid}', headers=SPA).json()['data']
    entry = roster['party_stash']['entries'][0]
    assert entry['name'] == 'Potion of Healing' and entry['unidentified']
    response = clients['eve'].post(f'/campaigns/{cid}/party-stash/identify', data={
        'csrf': player_roster['csrf'], 'instance_id': 'p',
        'stash_revision': str(roster['party_stash']['revision'])})
    assert response.status_code == 403
    response = clients['alice'].post(f'/campaigns/{cid}/party-stash/identify', data={
        'csrf': roster['csrf'], 'instance_id': 'p',
        'stash_revision': str(roster['party_stash']['revision'])})
    assert response.status_code == 303, response.text
    data, _ = sheet(clients['eve'], ids['eve'])
    assert data['party_stash']['group']['loose'][0]['name'] == 'Potion of Healing'


def test_leaving_the_campaign_closes_the_stash_but_keeps_contents(hosted):
    app, clients = hosted
    cid, ids = party(app)
    give(app, 'uid-bob', ids['bob'], coins=[{'denom': 'gp', 'count': 9}])
    _, stamp = sheet(clients['bob'], ids['bob'])
    move(clients['bob'], ids['bob'], stamp, category='coin', denom='gp', count='9',
         src_kind='carried', dest_kind='party')
    with app.state.database.transaction() as conn:
        conn.execute('DELETE FROM assignments WHERE character_id=?', (ids['bob'],))
    data, stamp = sheet(clients['bob'], ids['bob'])
    assert data['party_stash'] is None
    assert move(clients['bob'], ids['bob'], stamp, category='coin', denom='gp', count='9',
                src_kind='party', dest_kind='carried').status_code == 404
    data, _ = sheet(clients['eve'], ids['eve'])
    assert data['party_stash']['group']['coins'] == [{'denom': 'gp', 'count': 9}]


def test_rendered_roster_has_identify_form_for_referee_only(hosted):
    app, clients = hosted
    cid, ids = party(app)
    give(app, 'uid-bob', ids['bob'], items=[{'instance_id': 'p', 'catalog_id': 'potion_healing',
                                             'identified': False}])
    _, stamp = sheet(clients['bob'], ids['bob'])
    move(clients['bob'], ids['bob'], stamp, category='item', instance_id='p',
         src_kind='carried', dest_kind='party')
    referee = clients['alice'].get(f'/campaigns/{cid}').text
    assert re.search(r'action="/campaigns/[^"]+/party-stash/identify"', referee)
    player = clients['eve'].get(f'/campaigns/{cid}').text
    assert 'party-stash/identify' not in player and 'Party stash' in player


def test_rendered_sheet_has_the_party_pane_and_move_only_overlay(hosted):
    app, clients = hosted
    cid, ids = party(app)
    give(app, 'uid-bob', ids['bob'], items=[{'instance_id': 'torch1', 'catalog_id': 'torch', 'count': 3}])
    _, stamp = sheet(clients['bob'], ids['bob'])
    move(clients['bob'], ids['bob'], stamp, category='item', instance_id='torch1',
         src_kind='carried', dest_kind='party')
    data, _ = sheet(clients['eve'], ids['eve'])
    rid = data['party_stash']['group']['loose'][0]['instance_id']
    html = clients['eve'].get(f"/character/{ids['eve']}").text
    assert 'data-pane-kind="party"' in html and 'Party stash' in html
    start = html.index(f'id="modal-item-party-{rid}"')
    overlay = html[start:html.index('id="modal-', start + 10)]
    assert 'name="src_kind" value="party"' in overlay
    assert 'Sell' not in overlay and 'Drop' not in overlay


def test_possession_deposit_then_another_member_takes_it(hosted):
    app, clients = hosted
    cid, ids = party(app)
    give(app, 'uid-bob', ids['bob'], other_possessions=['bronze key', 'map'])
    data, stamp = sheet(clients['bob'], ids['bob'])
    response = move(clients['bob'], ids['bob'], stamp, category='possession', item_id='0',
                    text='bronze key', dest_kind='party')
    assert response.status_code == 303, response.text

    data, stamp = sheet(clients['eve'], ids['eve'])
    assert data['party_stash']['possessions'] == ['bronze key']
    stale = move(clients['eve'], ids['eve'], stamp, category='possession', item_id='0',
                 text='map', src_kind='party', dest_kind='carried')
    assert stale.status_code == 409
    response = move(clients['eve'], ids['eve'], stamp, category='possession', item_id='0',
                    text='bronze key', src_kind='party', dest_kind='carried')
    assert response.status_code == 303, response.text
    data, _ = sheet(clients['eve'], ids['eve'])
    assert data['party_stash']['possessions'] == []
    assert 'bronze key' in data['sheet']['other_possessions']


def test_party_stash_cell_moves_whole_with_no_quantity_box(hosted):
    """A power cell in the party stash moves whole, so its overlay offers no
    quantity box and posts the full count (energy weapons)."""
    from aose.campaigns.service import CampaignService
    from aose.models import RuleSet
    app, clients = hosted
    cid, ids = party(app)
    CampaignService(app.state.database, app.state.games).update_rules(
        cid, 'uid-alice', RuleSet(energy_weapons=True))
    give(app, 'uid-bob', ids['bob'], items=[{'instance_id': 'cell1', 'catalog_id': 'electric_cell', 'count': 15}])
    _, stamp = sheet(clients['bob'], ids['bob'])
    assert move(clients['bob'], ids['bob'], stamp, category='item', instance_id='cell1',
                src_kind='carried', dest_kind='party').status_code == 303
    data, _ = sheet(clients['eve'], ids['eve'])
    group = data['party_stash']['group']
    row = (group.get('ammo') or group['loose'])[0]
    html = clients['eve'].get(f"/character/{ids['eve']}").text
    start = html.index(f'id="modal-ammo-{row["instance_id"]}"') if 'modal-ammo-' + row['instance_id'] in html \
        else html.index(f'id="modal-item-party-{row["instance_id"]}"')
    overlay = html[start:html.index('id="modal-', start + 10)]
    assert 'class="stack-qty"' not in overlay
    assert 'name="count" value="15"' in overlay
