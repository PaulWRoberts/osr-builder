"""Surprise, initiative and reaction (PB p234, DPB p164): the engine's rolls,
the sheet's initiative and reaction figures, and the encounter page's
Encounter rolls panel."""
import json
import random
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aose.data.loader import GameData
from aose.engine import checks
from aose.engine import encounters as rules
from aose.engine.ability_mods import column_modifier
from aose.models.ruleset import RuleSet
from aose.paths import game_dir
from aose.web.app import create_app
from tests.test_campaign_routes import _treasure_campaign, csrf, hosted  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}


class _Fixed(random.Random):
    def __init__(self, *values):
        super().__init__()
        self.values = list(values)

    def randint(self, a, b):
        return self.values.pop(0)


@pytest.fixture(scope='module')
def ose():
    return GameData.load(game_dir('ose')).game.encounter_rolls


def test_every_pack_sets_its_encounter_rolls():
    for game in ('ose', 'dolmenwood'):
        data = GameData.load(game_dir(game))
        rolls = data.game.encounter_rolls
        assert rolls is not None and rolls.reaction_table[-1].max is None
        # the reaction column is one of the pack's own CHA columns
        assert rolls.reaction_column in [c.id for c in data.game.ability_columns['CHA']]


def test_reaction_table_bands(ose):
    words = [checks.reaction_result(n, ose.reaction_table) for n in (-1, 2, 3, 5, 6, 8, 9, 11, 12, 14)]
    # PB p235's Monster Reaction Roll table
    assert words == ['Attacks', 'Attacks', 'Hostile, may attack', 'Hostile, may attack',
                     'Unsure, confused, cautious', 'Unsure, confused, cautious',
                     'Indifferent, may negotiate', 'Indifferent, may negotiate',
                     'Eager, friendly', 'Eager, friendly']
    roll = checks.reaction_roll('Reaction', '2d6', 1, ose.reaction_table, _Fixed(5, 6))
    assert (roll.notation, roll.dice, roll.total, roll.outcome) == ('2d6+1', [5, 6], 12, 'Eager, friendly')


def test_reaction_modifier_reads_the_cha_column():
    bands = {3: '−2', 4: '−1', 9: 'None', 13: '+1', 18: '+2'}
    assert [column_modifier(bands, s) for s in (3, 5, 10, 14, 18)] == [-2, -1, 0, 1, 2]


def test_party_surprise_from_the_sheet(local):
    client, _path = local
    body = client.post('/character/thorin/roll', headers=SPA, data={'kind': 'surprise'}).json()
    die = body['dice'][0]['value']
    verdict = 'surprised' if die <= 2 else 'not surprised'
    assert body['rolled'] == f'Party surprise: 1d6 → {die} — {verdict} (2-in-6)'


def test_dolmenwood_reads_its_own_reaction_table():
    rolls = GameData.load(game_dir('dolmenwood')).game.encounter_rolls
    assert checks.reaction_result(7, rolls.reaction_table) == 'Uncertain, wary'     # DPB p165
    assert rolls.reaction_column == 'reactions'


def test_initiative_for_the_side_or_individual():
    side = checks.initiative_roll('Party initiative', 6, rng=_Fixed(4))
    assert (side.notation, side.total, side.outcome) == ('1d6', 4, 'for the side')
    # a human's Decisiveness (PB p38, DPB p45): the readout says they win ties
    human = checks.initiative_roll('Party initiative', 6, rng=_Fixed(4),
                                   notes=['Decisiveness: wins tied initiative'])
    assert human.outcome == 'for the side; Decisiveness: wins tied initiative'
    mine = checks.initiative_roll('Initiative', 6, -1, _Fixed(4))
    assert (mine.notation, mine.total) == ('1d6-1', 3)


def test_surprise_both_sides(ose):
    neither = rules.surprise_both(ose, 2, 2, _Fixed(3, 5))
    assert not neither['party_surprised'] and not neither['monsters_surprised']
    party = rules.surprise_both(ose, 2, 2, _Fixed(2, 4))
    assert party['party_surprised'] and party['late']           # a ranger still acts on a 2
    assert 'surprised only on a 1 still acts' in party['summary']
    assert not rules.surprise_both(ose, 2, 2, _Fixed(1, 4))['late']
    both = rules.surprise_both(ose, 2, 4, _Fixed(1, 4))
    assert both['party_surprised'] and both['monsters_surprised']
    assert both['summary'].startswith('both sides surprised')
    assert not rules.surprise_both(ose, 0, 2, _Fixed(1, 3))['party_surprised']   # expecting it


def test_initiative_both_and_groups(ose):
    assert rules.initiative_both(ose, 0, _Fixed(5, 3))['first'] == 'party'
    assert rules.initiative_both(ose, -1, _Fixed(4, 5))['first'] == 'tie'          # 5 - 1
    assert rules.initiative_both(ose, 0, _Fixed(2, 6))['first'] == 'monsters'
    groups = rules.initiative_groups(ose, ['Goblin', 'Wolf', 'Ogre'], 0, _Fixed(2, 6, 4))
    assert groups['order'] == ['Wolf', 'Ogre', 'Goblin']
    assert groups['summary'] == 'Wolf 6, Ogre 4, Goblin 2'


# ── the sheet ───────────────────────────────────────────────────────────────

@pytest.fixture
def local(tmp_path):
    (tmp_path / 'characters').mkdir()
    shutil.copy(ROOT / 'examples' / 'thorin.json', tmp_path / 'characters' / 'thorin.json')
    (tmp_path / 'examples').mkdir()
    app = create_app(data_dir=game_dir('ose'), characters_dir=tmp_path / 'characters',
                     drafts_dir=tmp_path / 'drafts', examples_dir=tmp_path / 'examples',
                     settings_path=tmp_path / 'settings.json')
    return TestClient(app, follow_redirects=False), tmp_path / 'characters' / 'thorin.json'


def test_sheet_rolls_initiative_and_reaction(local):
    client, path = local
    body = client.post('/character/thorin/roll', headers=SPA,
                       data={'kind': 'initiative', 'modifier': '3'}).json()
    die = body['dice'][0]['value']
    assert body['dice'] == [{'sides': 6, 'value': die}]
    # a situational modifier on the side's die (a stiff manikin's -1)
    assert body['rolled'].startswith(f'Party initiative: 1d6+3 → {die + 3}')
    plain = client.post('/character/thorin/roll', headers=SPA, data={'kind': 'initiative'}).json()
    assert plain['rolled'].startswith(f"Party initiative: 1d6 → {plain['dice'][0]['value']}")

    sheet = client.get('/character/thorin', headers=SPA).json()['data']['sheet']
    cha = next(a['score'] for a in sheet['abilities'] if a['ability'] == 'CHA')
    game = GameData.load(game_dir('ose')).game
    column = next(c for c in game.ability_columns['CHA'] if c.id == 'npc_reactions')
    expected = column_modifier(column.bands, cha)
    body = client.post('/character/thorin/roll', headers=SPA, data={'kind': 'reaction'}).json()
    total = sum(d['value'] for d in body['dice']) + expected
    assert [d['sides'] for d in body['dice']] == [6, 6]
    assert f'→ {total} (' in body['rolled']
    assert body['rolled'].endswith(checks.reaction_result(total, game.encounter_rolls.reaction_table))

    # individual initiative: 1d6 plus the sheet's initiative modifier
    spec = json.loads(path.read_text())
    spec['ruleset']['individual_initiative'] = True
    path.write_text(json.dumps(spec))
    modifier = client.get('/character/thorin', headers=SPA).json()['data']['sheet']['initiative_modifier']
    body = client.post('/character/thorin/roll', headers=SPA, data={'kind': 'initiative'}).json()
    assert body['rolled'].startswith(f"Initiative: 1d6{modifier:+d}".replace('+0', '')
                                     + f" → {body['dice'][0]['value'] + modifier}")


# ── the encounter page ──────────────────────────────────────────────────────

def _encounter(client, cid):
    response = client.post(f'/campaigns/{cid}/encounters', data={'csrf': csrf(client), 'name': 'Ambush'})
    assert response.status_code == 303, response.text
    return response.headers['location']


def _page(client, url):
    return client.get(url, headers=SPA).json()['data']


def test_encounter_rolls_are_thrown_logged_and_shared(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    data = _page(alice, url)
    assert data['encounter_rolls']['surprised_on'] == 2 and not data['encounter']['individual_initiative']

    surprise = alice.post(f'{url}/rolls', headers=SPA, data={
        'csrf': token, 'kind': 'surprise', 'monsters_on': '4', 'visibility': 'public'}).json()
    party, monsters = [d['value'] for d in surprise['dice']]
    line = _page(alice, url)['encounter']['log'][0]['text']
    assert line.startswith(f'Surprise: party {party} (on 2-in-6), monsters {monsters} (on 4-in-6): ')
    if party <= 2 and monsters <= 4:
        assert 'both sides surprised' in line
    elif party <= 2:
        assert 'party is surprised' in line
    elif monsters <= 4:
        assert 'monsters are surprised' in line
    else:
        assert 'neither side' in line

    initiative = alice.post(f'{url}/rolls', headers=SPA, data={
        'csrf': token, 'kind': 'initiative', 'modifier': '-1'}).json()
    party, monsters = [d['value'] for d in initiative['dice']]
    line = _page(alice, url)['encounter']['log'][0]['text']
    assert line.startswith(f'Initiative: party {party}, monsters {monsters - 1}: ')
    first = ('the party acts first' if party > monsters - 1 else
             'the monsters act first' if monsters - 1 > party else
             'tied: both sides roll again, or both act at once')
    assert line.endswith(first)

    reaction = alice.post(f'{url}/rolls', headers=SPA, data={
        'csrf': token, 'kind': 'reaction', 'modifier': '2', 'visibility': 'self'}).json()
    total = sum(d['value'] for d in reaction['dice']) + 2
    assert _page(alice, url)['encounter']['log'][0]['text'].startswith(f'Reaction: {total} (2d6+2): ')

    # One roll log entry per side; the reaction for "nobody else" is not there.
    rolls = _page(alice, f'/campaigns/{cid}/rolls')['rolls']
    assert [(r['label'], r['visibility']) for r in rolls] == [
        ('Monsters initiative', 'referee'), ('Party initiative', 'referee'),
        ('Monsters surprise', 'public'), ('Party surprise', 'public')]


def test_individual_initiative_rolls_each_standing_group(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    with app.state.database.transaction() as conn:
        ruleset = RuleSet.model_validate_json(
            conn.execute('SELECT ruleset FROM campaigns WHERE id=?', (cid,)).fetchone()['ruleset'])
        conn.execute('UPDATE campaigns SET ruleset=? WHERE id=?',
                     (ruleset.model_copy(update={'individual_initiative': True}).model_dump_json(), cid))
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    refused = alice.post(f'{url}/rolls', headers=SPA, data={'csrf': token, 'kind': 'initiative'})
    assert refused.status_code == 400
    alice.post(f'{url}/monsters', data={'csrf': token, 'monster_id': 'goblin', 'count': '2', 'hp_mode': 'average'})
    alice.post(f'{url}/monsters', data={'csrf': token, 'name': 'Wolf', 'hd': '2', 'hp_mode': 'average'})
    assert _page(alice, url)['encounter']['individual_initiative']
    body = alice.post(f'{url}/rolls', headers=SPA, data={'csrf': token, 'kind': 'initiative'}).json()
    assert len(body['dice']) == 2                               # Goblin and Wolf, not each goblin
    assert _page(alice, url)['encounter']['log'][0]['text'].startswith('Initiative (individual): ')


def test_encounter_roll_refusals(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    for form in ({'kind': 'nope'}, {'kind': 'surprise', 'party_on': '7'},
                 {'kind': 'reaction', 'modifier': 'x'}, {'kind': 'reaction', 'visibility': 'all'}):
        response = alice.post(f'{url}/rolls', headers=SPA, data={'csrf': token, **form})
        assert response.status_code == 400, form
