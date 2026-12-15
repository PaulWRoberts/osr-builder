"""Rollable tables: the OSE book tables (data/ose/tables/), rolling, number
appearing, wandering checks and treasure types (aose/engine/tables.py), and the
referee's own tables and results (aose/campaigns/tables.py,
aose/web/table_routes.py)."""
import json
import random

import pytest

from aose.data.loader import GameData
from aose.engine import tables as rules
from aose.models.tables import RollTable, coverage_problem, die_range, parse_span
from aose.paths import game_dir
from tests.test_campaign_routes import _treasure_campaign, csrf, hosted  # noqa: F401

SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}


@pytest.fixture(scope='module')
def ose():
    return GameData.load(game_dir('ose'))


class _Fixed(random.Random):
    def __init__(self, *values):
        super().__init__()
        self.values = list(values)

    def randint(self, a, b):
        return self.values.pop(0)


# ── shapes ──────────────────────────────────────────────────────────────────

def test_spans_and_dice():
    assert parse_span(4) == (4, 4)
    assert parse_span('2-3') == parse_span('2–3') == (2, 3)
    assert parse_span('00') == (100, 100)
    assert parse_span('1/0') == (1, 1) and parse_span('2/7') == (18, 18) and parse_span('4/9') == (40, 40)
    assert die_range('1d20') == (1, 20) and die_range('2d6') == (2, 12)
    assert die_range('d%') == (1, 100) and die_range('d4/d10') == (1, 40)
    with pytest.raises(ValueError):
        parse_span('3-1')


def test_coverage_names_the_gap_or_overlap():
    def table(*rolls):
        return RollTable(id='t', name='T', die='1d6',
                         entries=[{'roll': r, 'text': str(r)} for r in rolls]).entries
    assert coverage_problem('1d6', table('1-3', '4-6')) is None
    assert coverage_problem('1d6', table('1-3', '5-6')) == '4 is missing'
    assert coverage_problem('1d6', table('1-3', '3-6')) == '3 is covered twice'
    assert coverage_problem('1d6', table('1-4')) == '5–6 is missing'


def test_number_appearing_dungeon_then_wilderness():
    # RB: the first figure in a dungeon, the bracketed one in the wilderness or a lair
    assert rules.number_appearing('1d8 (1d20)') == '1d8'
    assert rules.number_appearing('1d8 (1d20)', wilderness=True) == '1d20'
    assert rules.number_appearing('0 (1d4)') == '1d4'          # none in a dungeon: the lair figure
    assert rules.number_appearing('2d4') == '2d4'
    assert rules.number_appearing('2d4', wilderness=True) == '2d4'
    assert rules.number_appearing('') is None


# ── the book tables ─────────────────────────────────────────────────────────

def test_book_tables_load_and_link(ose):
    tables = ose.roll_tables
    assert len(tables) > 150
    level1 = tables['ose_dungeon_level_1']                   # RB p138: d4/d10
    assert (level1.die, level1.page, level1.entries[0].text) == ('d4/d10', 'RB p138', 'Acolyte')
    assert level1.entries[0].monster == 'acolyte' and level1.entries[0].count == '1d8'
    assert all(t.wilderness for k, t in tables.items() if 'wilderness' in k)
    kinds = tables['ose_magic_item_type']
    assert {e.table for e in kinds.entries} >= {'ose_magic_potion', 'ose_magic_sword', 'ose_misc_magic_table'}
    # treasure types A–V, with gems on a table and jewellery 3d6 × 100 gp each (RB p157)
    assert [t.letter for t in ose.treasure.types] == list('ABCDEFGHIJKLMNOPQRSTUV')
    assert (ose.treasure.gems, ose.treasure.jewellery) == ('ose_gem_value', '3d6x100')
    f_type = next(t for t in ose.treasure.types if t.letter == 'F')
    assert [p.table for p in f_type.rows[-1].rolls] == [
        'ose_magic_item_type_no_weapons', 'ose_magic_potion', 'ose_magic_scroll']
    assert next(t for t in ose.treasure.types if t.letter == 'P').individual
    dungeon = next(c for c in ose.wandering_chances if c.terrain == 'Dungeon')
    assert (dungeon.chance, dungeon.sides) == (1, 6)


def test_roll_a_dungeon_table_with_its_number_appearing(ose):
    level1 = ose.roll_tables['ose_dungeon_level_1']
    # d4 = 1, d10 = 10 (reads 0) → 1/0: acolytes, 1d8 of them
    result = rules.roll_table(level1, ose.roll_tables.get, ose, rng=_Fixed(1, 10, 5))
    assert result['roll'] == 1 and result['text'] == 'Acolyte'
    assert result['monster'] == {'monster_id': 'acolyte', 'name': 'Acolyte'}
    assert (result['count_dice'], result['count']) == ('1d8', 5)
    assert rules.flatten(result) == ['5 × Acolyte']


def test_linked_tables_roll_too(ose):
    kinds = ose.roll_tables['ose_magic_item_type']
    result = rules.roll_table(kinds, ose.roll_tables.get, ose, rng=_Fixed(20, 1))   # potion, then 01
    assert result['text'] == 'Potion' and result['then'][0]['table_id'] == 'ose_magic_potion'
    assert rules.flatten(result)[0].startswith('Potion: ')


def test_a_catalogue_monster_without_a_count_reads_its_wilderness_figure(ose):
    table = RollTable(id='t', name='Wild', die='1d2', wilderness=True,
                      entries=[{'roll': '1-2', 'text': 'Acolytes', 'monster': 'acolyte'}])
    result = rules.roll_table(table, lambda _: None, ose, rng=_Fixed(1, 12))
    assert (result['count_dice'], result['count']) == ('1d20', 12)


def test_wandering_check():
    assert rules.wandering_check(1, rng=_Fixed(1))['encounter'] is True
    assert rules.wandering_check(1, rng=_Fixed(2))['encounter'] is False
    assert rules.wandering_check(3, rng=_Fixed(3))['encounter'] is True
    with pytest.raises(rules.TableError):
        rules.wandering_check(7)


def test_treasure_type_rolls_rows_and_values(ose):
    # Type P: 3d8 cp per individual, always (RB p155); 3 individuals add up
    result = rules.roll_treasure(ose.treasure, 'p', ose.roll_tables.get, ose, individuals=3,
                                 rng=random.Random(7))
    assert set(result['coins']) == {'cp'} and 9 <= result['coins']['cp'] <= 72
    assert result['individuals'] == 3
    # A big hoard: every gem and piece of jewellery gets its own value
    hoard = rules.roll_treasure(ose.treasure, 'H', ose.roll_tables.get, ose, rng=random.Random(2))
    assert all(v in (10, 50, 100, 500, 1000) for v in hoard['gems'])
    assert all(300 <= v <= 1800 and v % 100 == 0 for v in hoard['jewellery'])
    coin_gp = sum(n * {'pp': 5, 'gp': 1, 'ep': .5, 'sp': .1, 'cp': .01}[k] for k, n in hoard['coins'].items())
    assert hoard['gp_value'] == int(coin_gp + sum(hoard['gems']) + sum(hoard['jewellery']))
    with pytest.raises(rules.TableError):
        rules.roll_treasure(ose.treasure, 'Z', ose.roll_tables.get, ose)


# ── the referee's tables (pages) ────────────────────────────────────────────

def _page(client, url):
    return client.get(url, headers=SPA).json()['data']


def _goblin_table(**extra):
    return {'name': 'Crypt encounters', 'kind': 'encounter', 'die': '1d6', 'entries': [
        {'roll': '1-2', 'text': 'Goblins', 'monster': 'goblin', 'count': '2'},
        {'roll': '3-4', 'text': 'Grave robber Ned', 'slim': {'name': 'Ned', 'hd': '2', 'hp': 9}},
        {'roll': '5-6', 'text': 'A cold draught blows out the torches'}], **extra}


def test_build_roll_and_send_to_an_encounter(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    token = csrf(alice, f'/campaigns/{cid}/tables')
    made = alice.post(f'/campaigns/{cid}/tables/new', data={'csrf': token, 'table': json.dumps(_goblin_table())})
    assert made.status_code == 303, made.text
    url = made.headers['location']
    table = _page(alice, url)['table']
    assert table['custom'] and [e['text'] for e in table['entries']][0] == 'Goblins'
    assert table['entries'][1]['slim'] == {'name': 'Ned', 'hd': '2', 'hp': 9}

    overview = _page(alice, f'/campaigns/{cid}/tables')
    assert overview['custom'][0]['name'] == 'Crypt encounters'
    assert any(g['name'] == 'Dungeon encounters' for g in overview['book'])
    assert {'id': table['id'], 'name': 'Crypt encounters'} in \
        __import__('aose.campaigns.tables', fromlist=['TableService']).TableService(
            app.state.database, app.state.games.get('ose')).wandering_tables(cid, 'uid-alice')

    # roll until each monster entry has come up, and send it to an encounter
    seen = {}
    for _ in range(60):
        alice.post(f'{url}/roll', data={'csrf': token, 'back': 'table'})
        result = _page(alice, f'/campaigns/{cid}/tables')['results'][0]
        if result['monsters']:
            seen.setdefault(result['monsters'][0]['name'], result)
        if len(seen) == 2:
            break
    assert set(seen) == {'Goblin', 'Ned'}
    goblins = seen['Goblin']
    assert goblins['monsters'][0] == {'monster_id': 'goblin', 'name': 'Goblin', 'count': 2}
    sent = alice.post(f'/campaigns/{cid}/tables/results/{goblins["id"]}/encounter',
                      data={'csrf': token, 'index': '0', 'encounter_id': '', 'hp_mode': 'average'})
    assert sent.status_code == 303
    encounter_url = sent.headers['location']
    monsters = _page(alice, encounter_url)['encounter']['monsters']
    assert [m['label'] for m in monsters] == ['Goblin 1', 'Goblin 2']
    # the typed monster keeps its fixed hit points, in the same encounter
    eid = encounter_url.rsplit('/', 1)[1]
    alice.post(f'/campaigns/{cid}/tables/results/{seen["Ned"]["id"]}/encounter',
               data={'csrf': token, 'index': '0', 'encounter_id': eid})
    ned = _page(alice, encounter_url)['encounter']['monsters'][-1]
    assert (ned['label'], ned['hp'], ned['hd']) == ('Ned 1', 9, '2')


def test_bad_tables_are_refused(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    token = csrf(alice, f'/campaigns/{cid}/tables')

    def post(table, url=f'/campaigns/{cid}/tables/new'):
        return alice.post(url, data={'csrf': token, 'table': json.dumps(table)})
    gap = _goblin_table()
    gap['entries'][2]['roll'] = 6
    refused = post(gap)
    assert refused.status_code == 400 and '5 is missing' in refused.json()['detail']
    unknown = _goblin_table()
    unknown['entries'][0]['monster'] = 'nothing_like_it'
    assert post(unknown).status_code == 400
    brave = _goblin_table()
    brave['entries'][1]['slim']['morale'] = 13
    refused = post(brave)
    assert refused.status_code == 400 and 'morale' in refused.json()['detail']
    # a table may link another, but never in a loop
    first = post(_goblin_table()).headers['location']
    first_id = first.rsplit('/', 1)[1]
    second = _goblin_table(name='Second')
    second['entries'][2]['table'] = first_id
    second_id = post(second).headers['location'].rsplit('/', 1)[1]
    loop = _goblin_table()
    loop['entries'][2]['table'] = second_id
    refused = post(loop, first)
    assert refused.status_code == 400 and 'loop' in refused.json()['detail']
    # the linked table can't be deleted while linked
    assert alice.post(f'{first}/delete', data={'csrf': token}).status_code == 409


def test_wandering_check_and_treasure_pages(hosted):
    app, clients = hosted
    alice, bob = clients['alice'], clients['bob']
    _, cid, _ = _treasure_campaign(app)
    token = csrf(alice, f'/campaigns/{cid}/tables')
    alice.post(f'/campaigns/{cid}/tables/check',
               data={'csrf': token, 'chance': '6', 'sides': '6', 'table_id': 'ose_dungeon_level_1'})
    result = _page(alice, f'/campaigns/{cid}/tables')['results'][0]
    assert result['encounter'] is True and result['monsters'][0]['count'] >= 1
    assert result['lines'][0].startswith('Wandering check (6-in-6)')
    alice.post(f'/campaigns/{cid}/tables/treasure', data={'csrf': token, 'letter': 'Q', 'individuals': '4'})
    treasure = _page(alice, f'/campaigns/{cid}/tables')['results'][0]
    assert treasure['title'] == 'Treasure type Q × 4' and treasure['lines']
    # the tables are the referee's alone
    assert bob.get(f'/campaigns/{cid}/tables', headers=SPA).status_code in (403, 404)


def test_a_table_that_rolls_itself_again_stops(ose):
    # "Roll twice again" links back to its own table; it never runs away
    again = RollTable(id='again', name='Again', die='1d2',
                      entries=[{'roll': '1-2', 'text': 'Roll twice', 'table': 'again', 'rolls': 2}])
    result = rules.roll_table(again, {'again': again}.get, ose, rng=random.Random(1))
    assert len(result['then']) == 2
    deepest = result
    while deepest['then']:
        deepest = deepest['then'][0]
    assert 'Stopped' in deepest['note']


def test_a_chain_of_linked_tables_has_a_rolls_budget(ose):
    # Six tables each rolling the next 20 times would be 20^5 rolls: one top
    # roll stops at the budget instead.
    chain = {f't{i}': RollTable(id=f't{i}', name=f'T{i}', die='1d2', entries=[
        {'roll': '1-2', 'text': 'More', **({'table': f't{i + 1}', 'rolls': 20} if i < 5 else {})}])
        for i in range(6)}

    def count(result):
        return 1 + sum(count(r) for r in result['then'])
    result = rules.roll_table(chain['t0'], chain.get, ose, rng=random.Random(1))
    assert count(result) == rules.MAX_ROLLS
    assert 'too many rolls' in json.dumps(result)


def test_item_detail_tables_follow_from_the_item(ose):
    tables = ose.roll_tables
    assert {'ose_ioun_stone_type', 'ose_sentient_sword_powers', 'ose_dungeon_room_contents',
            'ose_npc_race', 'ose_ruler_reaction_martial'} <= set(tables)
    linked = {e.table for e in tables['ose_misc_magic_iii'].entries if e.table}
    assert 'ose_ioun_stone_type' in linked
