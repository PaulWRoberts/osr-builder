"""The encounter combat tracker (aose/campaigns/encounters.py): the party
(characters, retainers, animals) alongside the monsters, with hit points
linked to the sheet, rolls, and one turn order."""
import json
import uuid

from aose.engine import encounters as rules
from tests.test_campaign_routes import _treasure_campaign, csrf, hosted  # noqa: F401
from tests.test_encounters import SPA, _encounter, _page


# ── turn order (pure) ───────────────────────────────────────────────────────

def _c(cid, side, down=False):
    return {'id': cid, 'side': side, 'name': cid, 'down': down}


def test_turn_order_high_to_low_ties_simultaneous_unset_last():
    combatants = [_c('pc', 'party'), _c('ret', 'party'), _c('gob', 'monsters'), _c('orc', 'monsters')]
    order = rules.turn_order(combatants, {'pc': 4, 'gob': 4, 'orc': 6})
    assert [c['id'] for c in order] == ['orc', 'pc', 'gob', 'ret']
    assert [c['tied'] for c in order] == [False, True, True, False]
    assert order[-1]['initiative'] is None


def test_next_turn_skips_the_down_and_wraps():
    order = rules.turn_order([_c('a', 'party'), _c('b', 'monsters', down=True), _c('c', 'monsters')], {})
    assert rules.next_turn(order, None) == ('a', False)
    assert rules.next_turn(order, 'a') == ('c', False)
    assert rules.next_turn(order, 'c') == ('a', True)
    assert rules.next_turn(order, 'gone') == ('a', False)
    everyone_down = rules.turn_order([_c('b', 'monsters', down=True)], {})
    assert rules.next_turn(everyone_down, None) == (None, False)


# ── the pages ───────────────────────────────────────────────────────────────

def _give_companions(app, thorin):
    """Thorin hires a retainer (a copy of himself) and owns a mule."""
    with app.state.database.transaction() as conn:
        spec = json.loads(conn.execute('SELECT spec FROM characters WHERE id=?', (thorin,)).fetchone()['spec'])
        hireling = {**spec, 'name': 'Gimli', 'retainers': []}
        spec['retainers'] = [{'id': 'r1', 'spec': hireling, 'loyalty': 8}]
        spec['animals'] = [{'instance_id': 'm1', 'catalog_id': 'mule'}]
        conn.execute('UPDATE characters SET spec=?,revision=revision+1 WHERE id=?', (json.dumps(spec), thorin))


def test_party_joins_with_linked_hit_points(hosted):
    app, clients = hosted
    alice = clients['alice']
    thorin, cid, aid = _treasure_campaign(app)
    _give_companions(app, thorin)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    options = _page(alice, url)['encounter']['party_options']
    assert [o['name'] for o in options] == ['Thorin']
    assert [r['key'] for r in options[0]['retainers']] == [f'retainer:{aid}:r1']
    assert options[0]['animals'][0]['bonded'] is False

    # "Whole party": the character and the retainer; the mule is not bonded.
    assert alice.post(f'{url}/party', data={'csrf': token, 'whole': '1'}).status_code == 303
    party = _page(alice, url)['encounter']['party']
    assert [(p['kind'], p['name']) for p in party] == [('character', 'Thorin'), ('retainer', 'Gimli')]
    alice.post(f'{url}/party', data={'csrf': token, 'member': f'animal:{aid}:m1'})
    encounter = _page(alice, url)['encounter']
    pc, retainer, mule = encounter['party']
    assert mule['name'] == 'Mule' and mule['hp'] == mule['hp_max'] > 0
    assert pc['saves'] and pc['attacks'] and pc['thac0'] == 19 and retainer['loyalty'] == 8

    # Damage lands on the sheet, with the referee's HP receipt.
    start = pc['hp']
    alice.post(f'{url}/party/{pc["pid"]}/hp', data={'csrf': token, 'action': 'damage', 'amount': '2'})
    sheet_hp = _page(alice, f'/campaigns/{cid}')['assignments'][0]['hp']
    assert sheet_hp == start - 2
    encounter = _page(alice, url)['encounter']
    assert encounter['party'][0]['hp'] == start - 2
    assert encounter['log'][0]['text'] == f'Thorin takes 2 damage: {start} → {start - 2} hp'
    alice.post(f'{url}/party/{retainer["pid"]}/hp', data={'csrf': token, 'action': 'damage', 'amount': '1'})
    alice.post(f'{url}/party/{mule["pid"]}/hp', data={'csrf': token, 'action': 'damage', 'amount': '1000'})
    encounter = _page(alice, url)['encounter']
    pc, retainer, mule = encounter['party']
    assert pc['hp'] == start - 2 and retainer['hp'] == retainer['hp_max'] - 1
    assert mule['hp'] == 0 and mule['down'] and encounter['log'][0]['text'].endswith('— dead')
    with app.state.database.connect() as conn:
        rows = conn.execute("SELECT payload FROM operations WHERE kind='health' ORDER BY rowid").fetchall()
    targets = [json.loads(r['payload'])['recipients'][0]['details'].get('target') for r in rows]
    assert targets[0] is None and targets[1]['name'] == 'Gimli' and targets[2]['kind'] == 'animal'

    # A dismissed retainer goes stale: its HP change is refused.
    with app.state.database.transaction() as conn:
        spec = json.loads(conn.execute('SELECT spec FROM characters WHERE id=?', (thorin,)).fetchone()['spec'])
        spec['retainers'] = []
        conn.execute('UPDATE characters SET spec=?,revision=revision+1 WHERE id=?', (json.dumps(spec), thorin))
    assert _page(alice, url)['encounter']['party'][1]['gone']
    refused = alice.post(f'{url}/party/{retainer["pid"]}/hp', headers=SPA,
                         data={'csrf': token, 'action': 'damage', 'amount': '1'})
    assert refused.status_code == 409
    alice.post(f'{url}/party/{retainer["pid"]}/remove', data={'csrf': token})
    assert len(_page(alice, url)['encounter']['party']) == 2


def test_party_rolls_use_the_sheet(hosted):
    app, clients = hosted
    alice = clients['alice']
    thorin, cid, aid = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/party', data={'csrf': token, 'member': f'character:{aid}'})
    pc = _page(alice, url)['encounter']['party'][0]
    save = pc['saves'][0]
    body = alice.post(f'{url}/party/{pc["pid"]}/roll', headers=SPA, data={
        'csrf': token, 'kind': 'save', 'key': save['key'], 'visibility': 'public'}).json()
    value = body['dice'][0]['value']
    log = _page(alice, url)['encounter']['log'][0]['text']
    assert log.startswith(f'Thorin: Save vs {save["label"]}: 1d20') and str(value) in log
    attack = pc['attacks'][0]
    body = alice.post(f'{url}/party/{pc["pid"]}/roll', headers=SPA, data={
        'csrf': token, 'kind': 'attack', 'key': attack['key'], 'weapon': attack['weapon'],
        'target_ac': '5'}).json()
    natural = body['dice'][0]['value']
    log = _page(alice, url)['encounter']['log'][0]['text']
    assert log.startswith(f'Thorin: {attack["name"]} attack: 1d20')
    if natural not in (1, 20):
        hit_ac = pc['thac0'] - (natural + pc['thac0'] - attack['thac0'])
        assert log.endswith(f"{'hits' if hit_ac <= 5 else 'misses'} AC 5")
    rolls = _page(alice, f'/campaigns/{cid}/rolls')['rolls']
    assert [(r['character'], r['visibility']) for r in rolls] == [('Thorin', 'referee'), ('Thorin', 'public')]


def test_turn_order_initiative_and_rounds(hosted):
    app, clients = hosted
    alice = clients['alice']
    thorin, cid, aid = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/party', data={'csrf': token, 'member': f'character:{aid}'})
    alice.post(f'{url}/monsters', data={'csrf': token, 'monster_id': 'goblin', 'count': '2', 'hp_mode': 'average'})
    encounter = _page(alice, url)['encounter']
    pid = encounter['party'][0]['pid']
    g1, g2 = (m['mid'] for m in encounter['monsters'])
    # group initiative: monsters 5 beat the party's 3
    alice.post(f'{url}/initiative', data={'csrf': token, 'side_party': '3', 'side_monsters': '5'})
    encounter = _page(alice, url)['encounter']
    assert [c['id'] for c in encounter['order']] == [g1, g2, pid]
    assert encounter['log'][0]['text'] == 'Initiative: Party 3, Monsters 5'
    alice.post(f'{url}/turn', data={'csrf': token, 'action': 'start'})
    encounter = _page(alice, url)['encounter']
    assert (encounter['round'], encounter['turn']) == (1, g1)
    # Goblin 2 falls: Next turn skips it
    alice.post(f'{url}/monsters/{g2}/hp', data={'csrf': token, 'action': 'damage', 'amount': '9'})
    alice.post(f'{url}/turn', data={'csrf': token, 'action': 'next'})
    assert _page(alice, url)['encounter']['turn'] == pid
    # past the last a new round begins; initiative is rolled again each round
    alice.post(f'{url}/turn', data={'csrf': token, 'action': 'next'})
    encounter = _page(alice, url)['encounter']
    assert encounter['round'] == 2 and all(c['initiative'] is None for c in encounter['order'])
    assert encounter['turn'] == pid           # list order: the party first
    # one combatant's own value (individual initiative); blank clears
    alice.post(f'{url}/initiative', data={'csrf': token, f'init_{g1}': '6', f'init_{pid}': ''})
    assert _page(alice, url)['encounter']['order'][0]['id'] == g1
    alice.post(f'{url}/monsters/{g1}/remove', data={'csrf': token})
    encounter = _page(alice, url)['encounter']
    assert g1 not in [c['id'] for c in encounter['order']]
    alice.post(f'{url}/turn', data={'csrf': token, 'action': 'end'})
    encounter = _page(alice, url)['encounter']
    assert (encounter['round'], encounter['turn']) == (0, None)
    # the plug for initiative rolls
    from aose.campaigns.encounters import EncounterService
    from aose.web.campaign_routes import campaign_data  # noqa: F401
    service = EncounterService(app.state.database, app.state.games.get('ose'))
    eid = encounter['id']
    view = service.get(cid, 'uid-alice', eid)
    service.set_initiative(cid, 'uid-alice', eid, {i: 2 for i in service.side_ids(view, 'party')}, 'Party rolls 2')
    assert _page(alice, url)['encounter']['order'][0] == {
        **_page(alice, url)['encounter']['order'][0], 'id': pid, 'initiative': 2}


def test_party_refusals(hosted):
    app, clients = hosted
    alice, bob = clients['alice'], clients['bob']
    thorin, cid, aid = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    nobody = alice.post(f'{url}/party', headers=SPA, data={'csrf': token, 'member': f'character:{uuid.uuid4().hex}'})
    assert nobody.status_code == 409
    alice.post(f'{url}/party', data={'csrf': token, 'member': f'character:{aid}'})
    again = alice.post(f'{url}/party', headers=SPA, data={'csrf': token, 'member': f'character:{aid}'})
    assert again.status_code == 400 and 'already' in again.json()['detail']
    bad = alice.post(f'{url}/initiative', headers=SPA, data={'csrf': token, 'side_party': 'soon'})
    assert bad.status_code == 400
    assert bob.post(f'{url}/turn', data={'csrf': csrf(bob), 'action': 'next'}).status_code == 404


def test_initiative_after_start_moves_the_first_turn_and_removal_passes_it_on(hosted):
    app, clients = hosted
    alice = clients['alice']
    thorin, cid, aid = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/party', data={'csrf': token, 'member': f'character:{aid}'})
    alice.post(f'{url}/monsters', data={'csrf': token, 'monster_id': 'goblin', 'count': '2', 'hp_mode': 'average'})
    encounter = _page(alice, url)['encounter']
    pid = encounter['party'][0]['pid']
    g1, g2 = (m['mid'] for m in encounter['monsters'])
    alice.post(f'{url}/turn', data={'csrf': token, 'action': 'start'})
    assert _page(alice, url)['encounter']['turn'] == pid
    # nobody has acted yet: the monsters win initiative and take the first turn
    alice.post(f'{url}/initiative', data={'csrf': token, 'side_party': '1', 'side_monsters': '6'})
    assert _page(alice, url)['encounter']['turn'] == g1
    # Goblin 1 leaves on its turn: the turn passes to Goblin 2, not the top
    alice.post(f'{url}/monsters/{g1}/remove', data={'csrf': token})
    assert _page(alice, url)['encounter']['turn'] == g2
    alice.post(f'{url}/turn', data={'csrf': token, 'action': 'next'})
    assert _page(alice, url)['encounter']['turn'] == pid
    # once someone has acted, new values no longer move the turn
    alice.post(f'{url}/initiative', data={'csrf': token, 'side_party': '1', 'side_monsters': '6'})
    assert _page(alice, url)['encounter']['turn'] == pid


def test_a_double_submitted_hit_point_change_lands_once(hosted):
    app, clients = hosted
    alice = clients['alice']
    thorin, cid, aid = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/party', data={'csrf': token, 'member': f'character:{aid}'})
    pc = _page(alice, url)['encounter']['party'][0]
    for _ in range(2):
        alice.post(f'{url}/party/{pc["pid"]}/hp', data={
            'csrf': token, 'action': 'damage', 'amount': '1', 'operation_id': pc['operation_id']})
    assert _page(alice, url)['encounter']['party'][0]['hp'] == pc['hp'] - 1


def test_rolled_initiative_sets_the_turn_order(hosted):
    """The Encounter rolls panel's initiative (PB p234) lands in the tracker:
    each side's total on everyone on that side, and the first to act gets
    the turn when the round has not begun."""
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/party', data={'csrf': token, 'member': f'character:{aid}'})
    alice.post(f'{url}/monsters', data={'csrf': token, 'monster_id': 'goblin', 'count': '2', 'hp_mode': 'average'})
    alice.post(f'{url}/turn', data={'csrf': token, 'action': 'start'})
    body = alice.post(f'{url}/rolls', headers=SPA, data={
        'csrf': token, 'kind': 'initiative', 'modifier': '1'}).json()
    party, monsters = body['dice'][0]['value'], body['dice'][1]['value'] + 1
    encounter = _page(alice, url)['encounter']
    values = {c['side']: set() for c in encounter['order']}
    for c in encounter['order']:
        values[c['side']].add(c['initiative'])
    assert values == {'party': {party}, 'monsters': {monsters}}
    first = encounter['order'][0]
    assert encounter['turn'] == first['id']
    if party != monsters:
        assert first['side'] == ('party' if party > monsters else 'monsters')


def test_a_double_clicked_next_turn_moves_once_and_removing_the_last_starts_a_round(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, aid = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/party', data={'csrf': token, 'member': f'character:{aid}'})
    alice.post(f'{url}/monsters', data={'csrf': token, 'monster_id': 'goblin', 'count': '2', 'hp_mode': 'average'})
    alice.post(f'{url}/turn', data={'csrf': token, 'action': 'start'})
    encounter = _page(alice, url)['encounter']
    pid, (g1, g2) = encounter['party'][0]['pid'], (m['mid'] for m in encounter['monsters'])
    revision = str(encounter['revision'])
    assert alice.post(f'{url}/turn', data={'csrf': token, 'action': 'next', 'revision': revision}).status_code == 303
    again = alice.post(f'{url}/turn', headers=SPA, data={'csrf': token, 'action': 'next', 'revision': revision})
    assert again.status_code == 409
    assert _page(alice, url)['encounter']['turn'] == g1
    alice.post(f'{url}/turn', data={'csrf': token, 'action': 'next'})
    encounter = _page(alice, url)['encounter']
    assert (encounter['round'], encounter['turn']) == (1, g2)
    # the last in the order leaves on its turn: a new round, initiative cleared
    alice.post(f'{url}/initiative', data={'csrf': token, f'init_{pid}': '3'})
    alice.post(f'{url}/monsters/{g2}/remove', data={'csrf': token})
    encounter = _page(alice, url)['encounter']
    assert (encounter['round'], encounter['turn']) == (2, pid)
    assert all(c['initiative'] is None for c in encounter['order'])


def test_the_dead_make_no_party_rolls(hosted):
    from aose.data.games import load_pinned
    from aose.engine import death
    app, clients = hosted
    alice = clients['alice']
    thorin, cid, aid = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/party', data={'csrf': token, 'member': f'character:{aid}'})
    pc = _page(alice, url)['encounter']['party'][0]
    hit = alice.post(f'{url}/party/{pc["pid"]}/hp', data={
        'csrf': token, 'action': 'damage', 'amount': '99', 'operation_id': pc['operation_id']})
    assert hit.status_code == 303, hit.text
    from aose.data.loader import GameData
    from aose.paths import game_dir
    with app.state.database.transaction() as conn:
        spec = load_pinned(conn.execute('SELECT spec FROM characters WHERE id=?', (thorin,)).fetchone()['spec'],
                           GameData.load(game_dir('ose')))
    assert death.is_dead(spec, GameData.load(game_dir('ose')))
    refused = alice.post(f'{url}/party/{pc["pid"]}/roll', headers=SPA, data={
        'csrf': token, 'kind': 'save', 'key': 'death'})
    assert refused.status_code == 400 and 'dead' in refused.json()['detail']
