"""The Dolmenwood section of the referee's monster catalogue: every stat block
of the Dolmenwood Monster Book (data/dolmenwood/bestiary/, source ``dmb``),
and a Dolmenwood campaign's encounter built from it.

The book prints ascending AC and attack bonuses; the catalogue keeps them as
descending AC (19 - AAC) and THAC0 (19 - bonus), so the encounter maths gives
the book's numbers back."""
import random

import pytest

from aose.campaigns.service import CampaignService
from aose.data.loader import GameData
from aose.engine import encounters as rules
from aose.paths import game_dir
from tests.conftest import create_campaign_as
from tests.test_campaign_dolmenwood import both  # noqa: F401
from tests.test_campaign_routes import csrf

SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}


@pytest.fixture(scope='module')
def wood():
    return GameData.load(game_dir('dolmenwood'))


def test_catalogue_covers_the_monster_book(wood):
    entries = list(wood.bestiary.values())
    assert len(entries) == 173
    assert {m.source for m in entries} == {'dmb'}
    assert wood.sources['dmb'].name == 'Dolmenwood Monster Book'
    assert all(m.page.startswith('DMB p') for m in entries)
    # Every block prints its own saves and attack bonus: Dolmenwood has no
    # monster tables to derive them from.
    assert all(m.saves is not None and m.thac0 is not None for m in entries)
    families = {m.family for m in entries}
    assert {'Adventurers', 'Animals', 'Everyday Mortals', 'Drune'} <= families


def test_stat_blocks_as_printed(wood):
    wraith = wood.bestiary['antler_wraith']     # DMB p12: AC 14, Att +3, D10 R11 H12 B13 S14
    assert (wraith.page, wraith.hd, wraith.hp, 19 - wraith.ac, 19 - wraith.thac0) == ('DMB p12', '4', 18, 14, 3)
    assert wraith.saves == {'death': 10, 'wands': 11, 'paralysis': 12, 'breath': 13, 'spells': 14}
    assert wraith.saves_text == 'D10 R11 H12 B13 S14'
    assert wraith.attacks[0][0].model_dump(exclude_none=True) == {
        'name': 'clawed grasp', 'count': 1, 'damage': '1d10', 'effect': 'life drain'}
    wyrm = wood.bestiary['wyrm_yellow_bile']    # DMB p100: AC 20, [bite and tail] or breath
    assert (19 - wyrm.ac, wyrm.xp, wyrm.movement) == (20, 3350, '80′, fly 80′')
    bite, tail = wyrm.attacks[0]
    assert (bite.damage, tail.damage, wyrm.attacks[1][0].name) == ('2d10', '2d6', 'breath')
    boar = wood.bestiary['boar']                # DMB p113, an animal
    assert (boar.family, 19 - boar.ac, boar.morale, boar.number_appearing) == ('Animals', 12, 9, '1d6')
    fighter = wood.bestiary['fighter_captain_level_5']     # DMB p105
    assert (fighter.hd, fighter.hp, 19 - fighter.thac0) == ('5', 22, 3)
    magician = wood.bestiary['magician_apprentice_level_1']   # HP 1d4, not Level d8
    assert magician.hp_roll == '1d4'


def test_numbers_and_rolls_read_the_printed_block(wood):
    stats = rules.catalogue_stats(wood.bestiary['ant_giant'], None, wood)   # Att +3, AC 16
    assert (stats['attack_bonus'], stats['hp_roll'], stats['saves']['spells']) == (3, '4d8', 14)
    natural_10 = random.Random()
    natural_10.randint = lambda a, b: 10
    roll = rules.attack_roll(stats['thac0'], natural_10)
    assert roll['hits_aac'] == 13                       # d20 10 + 3


def test_a_dolmenwood_encounter_uses_the_monster_book(both):  # noqa: F811
    app, clients = both
    bob = clients['bob']
    service = CampaignService(app.state.database, app.state.games)
    cid = create_campaign_as(service, 'uid-bob', 'The Wood', 'Bob', game='dolmenwood')['id']
    made = bob.post(f'/campaigns/{cid}/encounters', data={'csrf': csrf(bob), 'name': 'Wraiths'})
    assert made.status_code == 303, made.text
    url = made.headers['location']
    token = csrf(bob, url)
    added = bob.post(f'{url}/monsters', data={'csrf': token, 'monster_id': 'antler_wraith',
                                              'count': '2', 'hp_mode': 'average'})
    assert added.status_code == 303, added.text
    data = bob.get(url, headers=SPA).json()['data']
    assert [g['source'] for g in data['catalogue']] == ['dmb']
    wraiths = data['encounter']['monsters']
    assert [w['label'] for w in wraiths] == ['Antler Wraith 1', 'Antler Wraith 2']
    assert all(w['hp'] == 18 and w['attack_bonus'] == 3 and w['aac'] == 14 for w in wraiths)
    assert data['encounter']['blocks']['antler_wraith']['source_name'] == 'Dolmenwood Monster Book'

    rolled = bob.post(f'{url}/monsters/{wraiths[0]["mid"]}/roll',
                      data={'csrf': token, 'kind': 'save', 'save': 'death'})
    assert rolled.status_code == 303, rolled.text
    log = bob.get(url, headers=SPA).json()['data']['encounter']['log']
    assert 'Antler Wraith 1' in log[0]['text']

    # Monster XP: Dolmenwood's referee types each foe's XP (no table by Hit
    # Dice), so the encounter hands over the block's printed XP.
    xp = bob.get(f'/campaigns/{cid}/xp/monsters?encounter={data["encounter"]["id"]}', headers=SPA).json()['data']
    assert xp['prefill']['monsters'] == [{'name': 'Antler Wraith', 'hd': '4', 'count': 2, 'xp': 180}]
