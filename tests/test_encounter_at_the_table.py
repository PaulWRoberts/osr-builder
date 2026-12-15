"""The encounter page at the table (aose/campaigns/encounters.py,
aose/web/encounter_routes.py): the quick hit point field, one change on many
monsters, Prep/Run kept through each POST, the living party ticked for
Monster XP, and a PC's initiative rolled on the sheet reaching the turn order."""
import pytest

from aose.campaigns.encounters import QUICK_HP_HELP, quick_hp
from aose.campaigns.service import CampaignError
from tests.test_campaign_routes import _treasure_campaign, csrf, hosted  # noqa: F401
from tests.test_encounters import SPA, _encounter, _page
from tests.test_party_stash_routes import sheet


# ── the quick hit point field (pure) ────────────────────────────────────────

@pytest.mark.parametrize('text, expected', [
    ('-6', ('damage', '6')), ('6', ('damage', '6')), (' - 6 ', ('damage', '6')),
    ('+3', ('heal', '3')), ('=10', ('set', '10')), ('=-2', ('set', '-2')), ('=0', ('set', '0')),
])
def test_quick_hp_reads_damage_heal_and_set(text, expected):
    assert quick_hp(text) == expected


@pytest.mark.parametrize('text', ['', '   ', '-', '+', '=', 'x', '6d6', '+-3', '--6', '1.5', '=+4'])
def test_quick_hp_refuses_anything_else(text):
    with pytest.raises(CampaignError) as refused:
        quick_hp(text)
    assert refused.value.status == 400 and str(refused.value) == QUICK_HP_HELP


# ── the routes ──────────────────────────────────────────────────────────────

def _goblins(client, url, token, count=3):
    client.post(f'{url}/monsters', data={'csrf': token, 'name': 'Goblin', 'hd': '1', 'count': str(count),
                                         'hp_mode': 'fixed', 'hp': '7'})
    return _page(client, url)['encounter']['monsters']


def test_the_quick_field_damages_heals_and_sets_and_old_fields_still_work(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    mid = _goblins(alice, url, token, 1)[0]['mid']

    def hp():
        return _page(alice, url)['encounter']['monsters'][0]['hp']

    assert alice.post(f'{url}/monsters/{mid}/hp', data={'csrf': token, 'change': '-5'}).status_code == 303
    assert hp() == 2
    alice.post(f'{url}/monsters/{mid}/hp', data={'csrf': token, 'change': '+3'})
    assert hp() == 5
    alice.post(f'{url}/monsters/{mid}/hp', data={'csrf': token, 'change': '4'})
    assert hp() == 1
    alice.post(f'{url}/monsters/{mid}/hp', data={'csrf': token, 'change': '=9'})
    assert hp() == 9 and _page(alice, url)['encounter']['monsters'][0]['hp_max'] == 9
    alice.post(f'{url}/monsters/{mid}/hp', data={'csrf': token, 'action': 'damage', 'amount': '2'})
    assert hp() == 7

    # A bad entry is a toast (a plain JSON 400), and nothing changes.
    refused = alice.post(f'{url}/monsters/{mid}/hp', headers=SPA, data={'csrf': token, 'change': 'lots'})
    assert refused.status_code == 400 and refused.json()['detail'] == QUICK_HP_HELP
    assert hp() == 7


def test_a_party_members_quick_field_lands_on_the_sheet(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/party', data={'csrf': token, 'member': f'character:{aid}'})
    pc = _page(alice, url)['encounter']['party'][0]
    alice.post(f'{url}/party/{pc["pid"]}/hp', data={'csrf': token, 'change': '-2',
                                                     'operation_id': pc['operation_id']})
    assert _page(alice, f'/campaigns/{cid}')['assignments'][0]['hp'] == pc['hp'] - 2
    refused = alice.post(f'{url}/party/{pc["pid"]}/hp', headers=SPA, data={'csrf': token, 'change': '=-1'})
    assert refused.status_code == 400


def test_ticked_monsters_take_one_change_in_one_revision_logged_once(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    one, two, three = _goblins(alice, url, token)
    revision = _page(alice, url)['encounter']['revision']

    response = alice.post(f'{url}/monsters/hp', data={
        'csrf': token, 'mid': [one['mid'], three['mid']], 'change': '-8'})
    assert response.status_code == 303
    encounter = _page(alice, url)['encounter']
    assert [m['hp'] for m in encounter['monsters']] == [-1, 7, -1]
    assert encounter['revision'] == revision + 1
    assert encounter['log'][0]['text'] == '8 damage to Goblin 1 7 → -1 defeated, Goblin 3 7 → -1 defeated'
    assert encounter['defeated'] == 2

    alice.post(f'{url}/monsters/hp', data={'csrf': token, 'mid': [two['mid'], three['mid']], 'change': '+3'})
    assert [m['hp'] for m in _page(alice, url)['encounter']['monsters']] == [-1, 7, 2]

    refused = alice.post(f'{url}/monsters/hp', headers=SPA, data={'csrf': token, 'change': '-2'})
    assert refused.status_code == 400 and refused.json()['detail'] == 'Tick the monsters to change.'
    gone = alice.post(f'{url}/monsters/hp', headers=SPA, data={'csrf': token, 'mid': 'nope', 'change': '-2'})
    assert gone.status_code == 409


def test_prep_or_run_survives_the_redirect(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    mid = _goblins(alice, url, token, 1)[0]['mid']
    plain = alice.post(f'{url}/monsters/{mid}/hp', data={'csrf': token, 'change': '-1'})
    assert plain.headers['location'] == url
    kept = alice.post(f'{url}/monsters/{mid}/hp', data={'csrf': token, 'change': '-1'},
                      headers={'referer': f'http://testserver{url}?mode=run'})
    assert kept.headers['location'] == f'{url}?mode=run'
    odd = alice.post(f'{url}/monsters/{mid}/hp', data={'csrf': token, 'change': '-1'},
                     headers={'referer': f'http://testserver{url}?mode=sideways'})
    assert odd.headers['location'] == url
    assert alice.get(f'{url}?mode=prep', headers=SPA).json()['data']['mode'] == 'prep'
    assert alice.get(url, headers=SPA).json()['data']['mode'] is None


def test_turn_order_rows_carry_hit_points_for_their_states(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    mid = _goblins(alice, url, token, 1)[0]['mid']
    alice.post(f'{url}/monsters/{mid}/hp', data={'csrf': token, 'change': '-5'})
    [row] = _page(alice, url)['encounter']['order']
    assert (row['hp'], row['hp_max'], row['fled'], row['from_sheet']) == (2, 7, False, False)


def test_monster_xp_ticks_the_encounters_living_party(hosted):
    import json
    app, clients = hosted
    alice = clients['alice']
    thorin, cid, aid = _treasure_campaign(app)
    with app.state.database.transaction() as conn:   # a retainer and a mule
        spec = json.loads(conn.execute('SELECT spec FROM characters WHERE id=?', (thorin,)).fetchone()['spec'])
        spec['retainers'] = [{'id': 'r1', 'spec': {**spec, 'name': 'Gimli', 'retainers': []}, 'loyalty': 8}]
        spec['animals'] = [{'instance_id': 'm1', 'catalog_id': 'mule'}]
        conn.execute('UPDATE characters SET spec=?,revision=revision+1 WHERE id=?', (json.dumps(spec), thorin))
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    _goblins(alice, url, token, 1)
    alice.post(f'{url}/party', data={'csrf': token, 'whole': '1'})
    alice.post(f'{url}/party', data={'csrf': token, 'member': f'animal:{aid}:m1'})
    eid = url.rsplit('/', 1)[1]
    prefill = _page(alice, f'/campaigns/{cid}/xp/monsters?encounter={eid}')['prefill']
    assert prefill['participants'] == [f'a:{aid}', f'r:{aid}:r1']

    # The retainer falls: only Thorin is ticked.
    retainer = next(p for p in _page(alice, url)['encounter']['party'] if p['kind'] == 'retainer')
    alice.post(f'{url}/party/{retainer["pid"]}/hp', data={'csrf': token, 'change': '=0'})
    prefill = _page(alice, f'/campaigns/{cid}/xp/monsters?encounter={eid}')['prefill']
    assert prefill['participants'] == [f'a:{aid}']


# ── a PC's initiative from the sheet ────────────────────────────────────────

def _sheet_initiative(client, character_id, visibility='public'):
    _, stamp = sheet(client, character_id)
    body = client.post(f'/character/{character_id}/roll', headers=SPA, data={
        **stamp, 'kind': 'initiative', 'visibility': visibility}).json()
    return body['dice'][0]['value']


def test_initiative_rolled_on_the_sheet_reaches_a_running_encounter(hosted):
    app, clients = hosted
    alice = clients['alice']
    thorin, cid, aid = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    _goblins(alice, url, token, 1)
    alice.post(f'{url}/party', data={'csrf': token, 'member': f'character:{aid}'})

    # Not yet running: the roll is the sheet's alone.
    _sheet_initiative(alice, thorin)
    encounter = _page(alice, url)['encounter']
    assert all(c['initiative'] is None for c in encounter['order'])

    alice.post(f'{url}/turn', data={'csrf': token, 'action': 'start'})
    rolled = _sheet_initiative(alice, thorin)       # group initiative: the party's side
    encounter = _page(alice, url)['encounter']
    pc = next(c for c in encounter['order'] if c['side'] == 'party')
    goblin = next(c for c in encounter['order'] if c['side'] == 'monsters')
    assert (pc['initiative'], pc['from_sheet']) == (rolled, True)
    assert goblin['initiative'] is None
    assert encounter['log'][0]['text'] == f"Party initiative {rolled} (rolled on Thorin's sheet)"

    # A roll for the roller alone stays on the sheet.
    _sheet_initiative(alice, thorin, visibility='self')
    assert next(c for c in _page(alice, url)['encounter']['order'] if c['side'] == 'party')['initiative'] == rolled

    # The referee's own value stands over it, and the mark goes. (It differs
    # from the roll: a row left as it stood keeps its mark.)
    own = 6 if rolled != 6 else 5
    encounter = _page(alice, url)['encounter']
    alice.post(f'{url}/initiative', data={'csrf': token, 'revision': encounter['revision'],
                                          f'init_{pc["id"]}': str(own), f'init_{goblin["id"]}': ''})
    pc = next(c for c in _page(alice, url)['encounter']['order'] if c['side'] == 'party')
    assert (pc['initiative'], pc['from_sheet']) == (own, False)

    # A new round clears it; the next sheet roll fills it again.
    encounter = _page(alice, url)['encounter']
    alice.post(f'{url}/turn', data={'csrf': token, 'action': 'round', 'revision': encounter['revision']})
    rolled = _sheet_initiative(alice, thorin)
    pc = next(c for c in _page(alice, url)['encounter']['order'] if c['side'] == 'party')
    assert (pc['initiative'], pc['from_sheet']) == (rolled, True)


def test_individual_initiative_from_the_sheet_sets_only_that_pc(hosted):
    import json
    app, clients = hosted
    alice = clients['alice']
    thorin, cid, aid = _treasure_campaign(app)
    with app.state.database.transaction() as conn:
        spec = json.loads(conn.execute('SELECT spec FROM characters WHERE id=?', (thorin,)).fetchone()['spec'])
        spec['ruleset'] = {**spec.get('ruleset', {}), 'individual_initiative': True}
        spec['retainers'] = [{'id': 'r1', 'spec': {**spec, 'name': 'Gimli', 'retainers': []}, 'loyalty': 8}]
        conn.execute('UPDATE characters SET spec=?,revision=revision+1 WHERE id=?', (json.dumps(spec), thorin))
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/party', data={'csrf': token, 'whole': '1'})
    alice.post(f'{url}/turn', data={'csrf': token, 'action': 'start'})
    _, stamp = sheet(alice, thorin)
    body = alice.post(f'/character/{thorin}/roll', headers=SPA, data={
        **stamp, 'kind': 'initiative', 'visibility': 'referee'}).json()
    assert 'dice' not in body or not body['dice']      # the roller sees nothing
    order = {c['name']: c for c in _page(alice, url)['encounter']['order']}
    assert order['Thorin']['initiative'] is not None and order['Thorin']['from_sheet']
    assert order['Gimli']['initiative'] is None
