"""The referee's encounters: the OSE monster catalogue (data/ose/bestiary/),
monster numbers and rolls (aose/engine/encounters.py), and the encounter pages
(aose/web/encounter_routes.py): per-monster hit points, rolls in the dice tray
and on the log, and the defeated monsters handed to Monster XP."""
import json
import random
import re
from types import SimpleNamespace

import pytest

from aose.data.loader import GameData
from aose.engine import encounters as rules
from aose.paths import game_dir
from tests.test_campaign_routes import _treasure_campaign, csrf, hosted  # noqa: F401

SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}


@pytest.fixture(scope='module')
def ose():
    return GameData.load(game_dir('ose'))


# ── the catalogue ───────────────────────────────────────────────────────────

def test_catalogue_covers_the_ose_monster_books(ose):
    by_source = {}
    for m in ose.bestiary.values():
        by_source.setdefault(m.source, []).append(m)
    assert set(by_source) == {'ose_core', 'ose_demonic_grimoire', 'carcass_crawler_2',
                              'carcass_crawler_4', 'carcass_crawler_5', 'carcass_crawler_6'}
    assert len(by_source['ose_core']) > 300
    assert all(m.page for m in ose.bestiary.values())


def test_stat_blocks_as_printed(ose):
    acolyte = ose.bestiary['acolyte']           # RB p32
    assert (acolyte.ac, acolyte.hd, acolyte.hp, acolyte.thac0, acolyte.save_as) == (2, '1', 4, 19, 'Cleric 1')
    assert acolyte.saves == {'death': 11, 'wands': 12, 'paralysis': 14, 'breath': 16, 'spells': 15}
    dragon = ose.bestiary['black_dragon']
    claws, bite = dragon.attacks[0]
    assert (claws.count, claws.damage, bite.damage) == (2, '1d4+1', '2d10')
    assert dragon.attacks[1][0].name == 'breath' and dragon.attacks[1][0].damage is None
    assert ose.bestiary['dragon_turtle'].attacks[0][1].damage == '1d6x10'
    grue = ose.bestiary['grue']                 # CC4 p28
    assert (grue.source, grue.page, grue.hd, grue.xp) == ('carcass_crawler_4', 'CC4 p28', '6*', 500)


def test_variable_hit_dice_read_the_monster_tables(ose):
    ankheg = ose.bestiary['ankheg']            # 3** to 8**, THAC0 "by Hit Dice"
    assert [v.hd for v in ankheg.variants] == ['3**', '4**', '5**', '6**', '7**', '8**']
    six = rules.catalogue_stats(ankheg, 3, ose)
    assert (six['thac0'], six['attack_bonus'], six['hp_roll'], six['xp']) == (14, 5, '6d8', 725)
    assert six['saves']['death'] == 10                   # saves as 6 HD
    hydra = rules.catalogue_stats(ose.bestiary['hydra'], 2, ose)   # 8 hp per head
    assert hydra['hp_roll'] == '56'
    fire = rules.catalogue_stats(ose.bestiary['fire_elemental'], 2, ose)
    assert (fire['ac'], fire['thac0']) == (-2, 8)
    # 9 and 11 heads sit in the matrix's wide rows: "7+ to 9" and "9+ to 11"
    assert [rules.catalogue_stats(ose.bestiary['hydra'], i, ose)['thac0'] for i in (4, 6)] == [12, 11]


def test_every_attack_with_printed_damage_can_roll_it(ose):
    def routines(mid, size=None):
        stats = rules.catalogue_stats(ose.bestiary[mid], size, ose)
        return [[(a.name, a.damage) for a in routine] for routine in stats['routines']]
    # a size's own damage: blow 1d8/2d8/3d8, drop 1d6 per Hit Die
    assert [routines('fire_elemental', i)[0][0][1] for i in range(3)] == ['1d8', '2d8', '3d8']
    assert [routines('piercer', i)[0][0][1] for i in range(4)] == ['1d6', '2d6', '3d6', '4d6']
    assert routines('normal_hippopotamus') == [[('bite', '2d6')], [('bite (male)', '3d6')]]
    heads = routines('dragon_multichromatic')[0]
    assert heads[:5] == [('white head bite', '2d8'), ('black head bite', '2d10'), ('green head bite', '3d8'),
                         ('blue head bite', '3d10'), ('red head bite', '4d8')]
    assert routines('beaver_giant') == [[('bite', '4d4')]]
    assert routines('bronze_golem') == [[('fist', '3d10+1d10')]]
    golem = rules.throw('3d10+1d10', _Fixed(1, 2, 3, 4))
    assert (golem['dice'], golem['total']) == ([1, 2, 3, 4], 10)
    # every attack with dice in the catalogue reads as rollable dice
    for monster in ose.bestiary.values():
        for size in [*monster.variants, None]:
            for routine in (size.attacks if size and size.attacks else monster.attacks):
                for attack in routine:
                    if attack.damage:
                        rules.check_amount(attack.damage)


def test_a_printed_thac0_holds_for_every_size(ose):
    # Veterans are fighters of level 1 to 3: the block prints THAC0 19 for all
    veteran = ose.bestiary['veteran']
    assert [rules.catalogue_stats(veteran, i, ose)['thac0'] for i in range(3)] == [19, 19, 19]  # RB p127


def test_a_block_that_prints_its_numbers_needs_no_monster_tables(ose):
    # A game whose blocks print THAC0 and saves (Dolmenwood) has no tables
    tableless = SimpleNamespace(monster_attack_matrix={}, monster_saves={})
    stats = rules.catalogue_stats(ose.bestiary['acolyte'], None, tableless)
    assert (stats['thac0'], stats['saves']['death']) == (19, 11)


def test_a_demon_lord_has_its_printed_hit_points(ose):
    # Unique beings: Ghursag is HD 30 with 200hp (DG p35), not 30d8 rolled
    ghursag = ose.bestiary['ghursag_demon_lord']
    stats = rules.catalogue_stats(ghursag, None, ose)
    assert stats['hp_roll'] == '200' and rules.throw(stats['hp_roll'])['total'] == 200


def test_ability_names_are_whole(ose):
    # A name cut at a PDF line break ("Mundane damage immunity; Immu",
    # "Summon aid (optional—see") leaves its tail at the start of the text.
    for m in ose.bestiary.values():
        for a in m.abilities:
            assert a.name.count('(') == a.name.count(')'), (m.id, a.name)
            assert not re.match(r'^[a-z]\S*[:)]', a.text), (m.id, a.name, a.text[:30])
    golem = ose.bestiary['bronze_golem']                          # RB p69
    assert golem.abilities[0].name == 'Mundane damage immunity; Immunity'


# ── rules ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('hd,dice', [('1', '1d8'), ('4+1', '4d8+1'), ('1-1', '1d8-1'), ('½', '1d4'),
                                     ('<1', '1d4'), ('6**', '6d8'), ('2+', '2d8')])
def test_hit_dice(hd, dice):
    assert rules.hit_dice(hd) == dice


def test_typed_monster_numbers_come_from_the_tables(ose):
    stats = rules.manual_stats('4+1', ose)
    assert (stats['thac0'], stats['attack_bonus']) == (15, 4)
    assert stats['saves']['death'] == 10
    assert rules.manual_stats('½', ose)['saves']['death'] == 14     # as a normal human
    # 1-1 is under 1 HD: a goblin saves as a normal human (RB, its block) and
    # attacks as "up to 1"
    goblin = rules.manual_stats('1-1', ose)
    assert (goblin['thac0'], goblin['saves']) == (19, dict(ose.bestiary['goblin'].saves))
    assert rules.manual_stats('9', ose)['thac0'] == 12             # the "7+ to 9" row
    with pytest.raises(rules.EncounterError):
        rules.hit_dice('big')


class _Fixed(random.Random):
    def __init__(self, *values):
        super().__init__()
        self.values = list(values)

    def randint(self, a, b):
        return self.values.pop(0)


def test_attack_roll_naturals_and_target():
    assert rules.attack_roll(17, _Fixed(10))['hits_ac'] == 7
    hit = rules.attack_roll(17, _Fixed(10), target_ac=7)
    assert hit['hit'] and hit['hits_aac'] == 12
    assert not rules.attack_roll(17, _Fixed(9), target_ac=7)['hit']
    assert rules.attack_roll(19, _Fixed(20), target_ac=-5)['hit']
    assert not rules.attack_roll(5, _Fixed(1), target_ac=9)['hit']


def test_attack_roll_against_an_ascending_ac():
    # +2 to hit (THAC0 17): a 5 reaches AC 7, short of AC 14; a 12 reaches 14
    miss = rules.attack_roll(17, _Fixed(5), target_ac=14, ascending=True)
    assert not miss['hit'] and miss['outcome'] == 'hits AC 7; miss vs AC 14'
    hit = rules.attack_roll(17, _Fixed(12), target_ac=14, ascending=True)
    assert hit['hit'] and hit['outcome'] == 'hits AC 14; hit vs AC 14'
    assert rules.attack_roll(17, _Fixed(20), target_ac=30, ascending=True)['hit']


def test_saves_morale_and_damage():
    assert rules.save_roll(12, _Fixed(12))['saved'] and not rules.save_roll(12, _Fixed(11))['saved']
    assert rules.morale_roll(7, _Fixed(3, 4))['holds'] and not rules.morale_roll(7, _Fixed(4, 4))['holds']
    assert rules.morale_roll(12)['holds'] and rules.morale_roll(12)['total'] is None
    assert not rules.morale_roll(2)['holds']
    assert rules.roll_amount('1d6x10', _Fixed(4)) == 40
    assert rules.roll_hp('1d8-1', _Fixed(1)) == 1                   # never below 1
    # a hit deals at least 1 (PB p239): the total says so, not just the words
    low = rules.throw('1d4-2', _Fixed(1), minimum=1, outcome=lambda total: '+ poison')
    assert (low['total'], low['outcome']) == (1, 'at least 1; + poison')
    assert rules.throw('1d4-2', _Fixed(4), minimum=1)['outcome'] == ''


# ── the pages ───────────────────────────────────────────────────────────────

def _encounter(client, cid, name='Goblin ambush'):
    response = client.post(f'/campaigns/{cid}/encounters', data={'csrf': csrf(client), 'name': name})
    assert response.status_code == 303, response.text
    return response.headers['location']


def _page(client, url):
    return client.get(url, headers=SPA).json()['data']


def test_build_an_encounter_and_track_hit_points(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    added = alice.post(f'{url}/monsters', data={'csrf': token, 'monster_id': 'goblin', 'count': '3',
                                                 'hp_mode': 'average'})
    assert added.status_code == 303
    alice.post(f'{url}/monsters', data={'csrf': token, 'name': 'Orc chief', 'hd': '3+1', 'ac': '4',
                                         'damage': '1d8+1', 'count': '1'})
    data = _page(alice, url)
    encounter = data['encounter']
    goblins = [m for m in encounter['monsters'] if m['base'] == 'Goblin']
    assert [g['label'] for g in goblins] == ['Goblin 1', 'Goblin 2', 'Goblin 3']
    assert all(g['hp'] == g['hp_max'] == 3 for g in goblins)       # RB: 1-1 (3hp)
    chief = encounter['monsters'][-1]
    assert 4 <= chief['hp'] <= 25 and chief['thac0'] == 16 and chief['ac'] == 4
    assert encounter['blocks']['goblin']['page'].startswith('RB p')
    assert data['catalogue'][0]['source'] == 'ose_core'

    one = goblins[0]['mid']
    alice.post(f'{url}/monsters/{one}/hp', data={'csrf': token, 'action': 'damage', 'amount': '5'})
    alice.post(f'{url}/monsters/{goblins[1]["mid"]}/hp', data={'csrf': token, 'action': 'damage', 'amount': '2'})
    alice.post(f'{url}/monsters/{goblins[1]["mid"]}/hp', data={'csrf': token, 'action': 'heal', 'amount': '9'})
    encounter = _page(alice, url)['encounter']
    hp = {m['label']: (m['hp'], m['defeated']) for m in encounter['monsters']}
    assert hp['Goblin 1'] == (-2, True) and hp['Goblin 2'] == (3, False)
    assert (encounter['standing'], encounter['defeated']) == (3, 1)
    assert encounter['log'][0]['text'] == 'Goblin 2 heals 2: 1 → 3 hp'
    assert 'defeated' in encounter['log'][2]['text']

    # The defeated goblin goes to Monster XP, priced from its Hit Dice.
    xp = _page(alice, f'/campaigns/{cid}/xp/monsters?encounter={encounter["id"]}')
    assert xp['prefill']['monsters'] == [{'name': 'Goblin', 'hd': '1-1', 'count': 1}]


def test_rolls_are_thrown_and_logged(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/monsters', data={'csrf': token, 'monster_id': 'ape_white', 'hp_mode': 'average'})
    ape = _page(alice, url)['encounter']['monsters'][0]
    assert ape['attacks'][0][0] == {'name': 'claw', 'count': 2, 'damage': '1d4'}

    attack = alice.post(f'{url}/monsters/{ape["mid"]}/roll', headers=SPA, data={
        'csrf': token, 'kind': 'attack', 'routine': '0', 'attack': '0', 'target_ac': '5'})
    assert attack.status_code == 200, attack.text
    body = attack.json()
    assert [d['sides'] for d in body['dice']] == [20]
    natural = body['dice'][0]['value']
    log = _page(alice, url)['encounter']['log'][0]['text']
    head = f'Ape, White 1: claw attack: 1d20 → {natural} — '
    if natural == 20:
        assert log == head + 'natural 20, hits; hit vs AC 5'
    elif natural == 1:
        assert log == head + 'natural 1, misses; miss vs AC 5'
    else:                                       # THAC0 16: hits AC 16 - roll
        verdict = 'hit' if 16 - natural <= 5 else 'miss'
        assert log == head + f'hits AC {16 - natural} [{3 + natural}]; {verdict} vs AC 5'
    assert body['rolled'] == log                # the toast says the same

    damage = alice.post(f'{url}/monsters/{ape["mid"]}/roll', headers=SPA, data={
        'csrf': token, 'kind': 'damage', 'routine': '1', 'attack': '0', 'visibility': 'public'}).json()
    assert [d['sides'] for d in damage['dice']] == [6]
    assert _page(alice, url)['encounter']['log'][0]['text'] == \
        f"Ape, White 1: thrown rock damage: 1d6 → {damage['dice'][0]['value']}"

    save = alice.post(f'{url}/monsters/{ape["mid"]}/roll', headers=SPA, data={
        'csrf': token, 'kind': 'save', 'save': 'spells', 'visibility': 'self'}).json()
    value = save['dice'][0]['value']
    assert _page(alice, url)['encounter']['log'][0]['text'] == (
        f"Ape, White 1: save vs Spells / Rods / Staves: 1d20 → {value} — "
        f"{'saved' if value >= 16 else 'failed'} (needs 16)")

    morale = alice.post(f'{url}/monsters/{ape["mid"]}/roll', headers=SPA, data={
        'csrf': token, 'kind': 'morale'}).json()
    total = sum(d['value'] for d in morale['dice'])
    assert re.search(rf"morale: 2d6 → {total} \(.*\) — {'holds' if total <= 7 else 'flees or surrenders'}",
                     _page(alice, url)['encounter']['log'][0]['text'])

    # The campaign's roll log: the referee sees the attack and morale (kept
    # for them) and the public damage roll; the unlogged save is not there.
    rolls = _page(alice, f'/campaigns/{cid}/rolls')['rolls']
    assert [(r['character'], r['label'], r['visibility']) for r in rolls] == [
        ('Ape, White 1', 'morale', 'referee'), ('Ape, White 1', 'thrown rock damage', 'public'),
        ('Ape, White 1', 'claw attack', 'referee')]


def test_an_ascending_ac_campaign_types_and_reads_ac_ascending(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    with app.state.database.transaction() as conn:
        row = conn.execute('SELECT ruleset FROM campaigns WHERE id=?', (cid,)).fetchone()
        conn.execute('UPDATE campaigns SET ruleset=? WHERE id=?',
                     (json.dumps({**json.loads(row['ruleset']), 'ac_system': 'ascending'}), cid))
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/monsters', data={'csrf': token, 'name': 'Bandit', 'hd': '1', 'ac': '14',
                                         'damage': '1d6', 'hp_mode': 'average'})
    encounter = _page(alice, url)['encounter']
    bandit = encounter['monsters'][0]
    assert encounter['ascending'] and (bandit['ac'], bandit['aac']) == (5, 14)
    body = alice.post(f'{url}/monsters/{bandit["mid"]}/roll', headers=SPA, data={
        'csrf': token, 'kind': 'attack', 'target_ac': '14'}).json()
    natural = body['dice'][0]['value']                     # THAC0 19: +0 to hit
    if natural not in (1, 20):
        verdict = 'hit' if natural >= 14 else 'miss'
        assert body['rolled'].endswith(f'hits AC {natural}; {verdict} vs AC 14')


def test_monster_hit_points_never_reach_the_table(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/monsters', data={'csrf': token, 'monster_id': 'goblin', 'hp_mode': 'average'})
    goblin = _page(alice, url)['encounter']['monsters'][0]
    alice.post(f'{url}/monsters/{goblin["mid"]}/roll', headers=SPA, data={
        'csrf': token, 'kind': 'hp', 'visibility': 'public'})
    # "Everyone" still keeps a hit point roll for the referee's eyes alone
    rolls = _page(alice, f'/campaigns/{cid}/rolls')['rolls']
    assert [(r['character'], r['label'], r['visibility']) for r in rolls] == [
        ('Goblin 1', 'hit points', 'referee')]


def test_refusals_and_privacy(hosted):
    app, clients = hosted
    alice, bob = clients['alice'], clients['bob']
    _, cid, _ = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    for fields, message in (({'name': 'Thing', 'hd': 'lots'}, 'Hit Dice'),
                            ({'monster_id': 'nope'}, 'not in the catalogue'),
                            ({'name': 'Thing', 'hd': '2', 'damage': 'much'}, 'is not dice'),
                            ({'monster_id': 'goblin', 'count': '51'}, 'Number')):
        refused = alice.post(f'{url}/monsters', headers=SPA, data={'csrf': token, **fields})
        assert refused.status_code == 400 and message in refused.json()['detail'], fields
    # Nobody but the campaign's referee sees an encounter or the list.
    assert bob.get(url).status_code == 404
    assert bob.get(f'/campaigns/{cid}/encounters').status_code == 404
    assert alice.get(f'/campaigns/{cid}/encounters/nope').status_code == 404
    listing = alice.get(f'/campaigns/{cid}/encounters')
    assert listing.status_code == 200 and 'Goblin ambush' in listing.text
    assert 'Encounters' in alice.get(f'/campaigns/{cid}').text
    alice.post(f'{url}/delete', data={'csrf': token})
    assert alice.get(url).status_code == 404


def test_public_view_keeps_the_carcass_crawler_monsters_with_pointers(tmp_path):
    from aose.data.public import sanitize_pack
    sanitize_pack(game_dir('ose'), tmp_path / 'ose')
    public = GameData.load(tmp_path / 'ose')
    grue = public.bestiary['grue']                 # every Necrotic Gnome book is public
    assert (grue.hd, grue.xp) == ('6*', 500)
    assert grue.description == 'See Carcass Crawler Issue 4, p. 28.'
    assert len(public.bestiary['banshee'].description.split()) <= 12   # closed text: a pointer
