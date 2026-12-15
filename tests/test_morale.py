"""Morale and loyalty checks (aose/engine/morale.py): the 2d6 rolls, the
retainer and animal rolls on the sheet (aose/web/roll_routes.py) and the
encounter's single and group morale (aose/campaigns/encounters.py)."""
import pytest
from fastapi.testclient import TestClient

from aose.characters import load_character, save_character
from aose.engine import morale
from aose.engine.checks import CheckError
from aose.models import AnimalInstance
from aose.web.app import create_app
from aose.paths import game_dir
from tests.test_campaign_routes import _treasure_campaign, csrf, hosted  # noqa: F401
from tests.test_encounters import _encounter, _page
from tests.test_retainer_routes import _save_char_with_retainer

SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}


class _Fixed:
    """Dice that come up as given."""
    def __init__(self, *faces):
        self.faces = list(faces)

    def randint(self, low, high):
        return self.faces.pop(0)


# ── the rolls ──────────────────────────────────────────────────────────────

def test_morale_holds_at_or_under_the_score():
    assert morale.morale_check(7, rng=_Fixed(3, 4)).success
    broken = morale.morale_check(7, rng=_Fixed(4, 4))
    assert not broken.success and broken.total == 8
    assert broken.outcome == 'flees or surrenders (needs 7 or less)'


def test_a_modifier_adds_to_the_roll():
    check = morale.morale_check(7, modifier=2, rng=_Fixed(3, 3))
    assert (check.notation, check.total, check.success) == ('2d6+2', 8, False)
    with pytest.raises(CheckError):
        morale.morale_check(7, modifier=21)


def test_two_and_twelve_and_two_passes_roll_no_dice():
    assert morale.morale_check(12).dice == [] and morale.morale_check(12).success
    assert morale.morale_check(2).dice == [] and not morale.morale_check(2).success
    tired = morale.morale_check(8, passes=2)
    assert tired.dice == [] and tired.success and 'fights to the death' in tired.outcome
    assert morale.after_check(1, True) == 2 and morale.after_check(1, False) == 1


def test_loyalty_rolls_against_any_score():
    stays = morale.loyalty_check(2, rng=_Fixed(1, 1))
    assert stays.success and stays.outcome == 'stays loyal (needs 2 or less)'
    assert not morale.loyalty_check(7, rng=_Fixed(4, 4)).success
    assert morale.group_score([9, 6, 8]) == 6


# ── retainers and animals ──────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path):
    (tmp_path / 'examples').mkdir()
    app = create_app(data_dir=game_dir('ose'), characters_dir=tmp_path / 'characters',
                     drafts_dir=tmp_path / 'drafts', examples_dir=tmp_path / 'examples',
                     settings_path=tmp_path / 'settings.json')
    c = TestClient(app, follow_redirects=False)
    c._characters_dir = tmp_path / 'characters'
    return c


def test_a_retainer_checks_loyalty_and_rolls_from_its_own_sheet(client):
    cid, rid = _save_char_with_retainer(client)
    loyalty = load_character(cid, client._characters_dir).retainers[0].loyalty
    body = client.post(f'/character/{cid}/retainer/{rid}/roll', headers=SPA,
                       data={'kind': 'loyalty', 'modifier': '-1'}).json()
    total = sum(d['value'] for d in body['dice']) - 1
    verdict = 'stays loyal' if total <= loyalty else 'fails (flees in peril; leaves after an adventure)'
    assert body['rolled'] == (f'Sten: loyalty check: 2d6-1 → {total} '
                              f'({body["dice"][0]["value"]} · {body["dice"][1]["value"]}) — '
                              f'{verdict} (needs {loyalty} or less)')
    # retainers make no morale checks (PB p242)
    assert client.post(f'/character/{cid}/retainer/{rid}/roll',
                       data={'kind': 'morale'}).status_code == 400
    # the retainer's own saves, not the PC's
    ret_sheet = client.get(f'/character/{cid}', headers=SPA).json()['data']['sheet']
    card = ret_sheet['companions']['retainers'][0]
    save = card['sheet']['saves'][0]
    body = client.post(f'/character/{cid}/retainer/{rid}/roll', headers=SPA,
                       data={'kind': 'save', 'key': save['name']}).json()
    assert body['rolled'].startswith(f'Save vs {save["label"]}: 1d20')
    assert f'(needs {save["modified"]})' in body['rolled']
    # the PC's route takes no loyalty check
    assert client.post(f'/character/{cid}/roll', data={'kind': 'loyalty'}).status_code == 400


def test_an_animal_rolls_morale_and_its_attacks(client):
    cid, _ = _save_char_with_retainer(client)
    spec = load_character(cid, client._characters_dir)
    spec.animals = [AnimalInstance(instance_id='h1', catalog_id='war_horse')]
    save_character(cid, spec, client._characters_dir)
    card = client.get(f'/character/{cid}', headers=SPA).json()['data']['sheet']['companions']['animals'][0]
    assert card['attack_rolls'][0]['name'] == 'hoof'
    body = client.post(f'/character/{cid}/animal/h1/roll', headers=SPA, data={'kind': 'morale'}).json()
    total = sum(d['value'] for d in body['dice'])
    assert body['rolled'].startswith(f'{card["name"]}: morale: 2d6 → {total}')
    assert f'(needs {card["morale"]} or less)' in body['rolled']
    damage = client.post(f'/character/{cid}/animal/h1/roll', headers=SPA,
                         data={'kind': 'damage', 'key': '0'}).json()
    assert [d['sides'] for d in damage['dice']] == [6]
    attack = client.post(f'/character/{cid}/animal/h1/roll', headers=SPA,
                         data={'kind': 'attack', 'key': '0'}).json()
    assert [d['sides'] for d in attack['dice']] == [20]
    assert client.post(f'/character/{cid}/animal/nope/roll', data={'kind': 'morale'}).status_code == 404


# ── encounters ─────────────────────────────────────────────────────────────

def test_group_morale_marks_every_monster_and_two_passes_fight_on(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/monsters', data={'csrf': token, 'name': 'Bandit', 'hd': '1',
                                        'count': '3', 'hp_mode': 'average'})
    alice.post(f'{url}/monsters', data={'csrf': token, 'name': 'Wolf', 'hd': '2',
                                        'morale': '8', 'hp_mode': 'average'})
    bandits = [m for m in _page(alice, url)['encounter']['monsters'] if m['base'] == 'Bandit']
    mids = [m['mid'] for m in bandits]
    # typed with no morale score: the referee must give one
    refused = alice.post(f'{url}/morale', headers=SPA, data={'csrf': token, 'mid': mids})
    assert 'no morale score' in refused.text
    passes = 0
    for _ in range(40):                     # until they break or fight to the death
        body = alice.post(f'{url}/morale', headers=SPA, data={
            'csrf': token, 'mid': mids, 'score': '7', 'modifier': '-1'}).json()
        monsters = [m for m in _page(alice, url)['encounter']['monsters'] if m['base'] == 'Bandit']
        assert all(m['morale'] == 7 for m in monsters)
        if body.get('dice'):
            total = sum(d['value'] for d in body['dice']) - 1
            holds = total <= 7
            assert {m['morale_broken'] for m in monsters} == {not holds}
            if not holds:
                break
            passes += 1
            assert {m['morale_passes'] for m in monsters} == {passes}
            if passes == 2:
                assert all(m['fights_to_death'] for m in monsters)
                again = alice.post(f'{url}/morale', headers=SPA, data={'csrf': token, 'mid': mids}).json()
                assert not again.get('dice')
                break
    log = _page(alice, url)['encounter']['log']
    assert any(line['text'].startswith('Bandit ×3: morale: 2d6-1') for line in log)
    first = next(m for m in _page(alice, url)['encounter']['monsters'] if m['mid'] == mids[0])
    if first['morale_broken']:
        # a fled monster rolls no more until it rallies
        refused = alice.post(f'{url}/monsters/{mids[0]}/roll', headers=SPA,
                             data={'csrf': token, 'kind': 'morale'})
        assert 'still standing and fighting' in refused.text
        alice.post(f'{url}/monsters/{mids[0]}/rally', data={'csrf': token})
        first = next(m for m in _page(alice, url)['encounter']['monsters'] if m['mid'] == mids[0])
        assert not first['morale_broken'] and first['morale_passes'] == 0
    else:                                   # only a fled monster rallies
        assert 'has not fled' in alice.post(f'{url}/monsters/{mids[0]}/rally', headers=SPA,
                                            data={'csrf': token}).text
    # the wolf was never part of it
    wolf = next(m for m in _page(alice, url)['encounter']['monsters'] if m['base'] == 'Wolf')
    assert wolf['morale_passes'] == 0 and not wolf['morale_broken']


def test_a_monster_that_flees_on_morale_counts_as_defeated_for_xp(hosted):
    # Monster XP is for monsters "defeated (i.e. slain, outsmarted, captured,
    # scared away, etc.)" (RB p10, DPB p25): one that breaks on morale counts.
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    url = _encounter(alice, cid)
    token = csrf(alice, url)
    alice.post(f'{url}/monsters', data={'csrf': token, 'name': 'Coward', 'hd': '1',
                                        'morale': '2', 'hp_mode': 'average'})
    alice.post(f'{url}/monsters', data={'csrf': token, 'name': 'Wolf', 'hd': '2',
                                        'morale': '8', 'hp_mode': 'average'})
    coward = next(m for m in _page(alice, url)['encounter']['monsters'] if m['base'] == 'Coward')
    alice.post(f'{url}/morale', data={'csrf': token, 'mid': [coward['mid']]})   # ML 2: never fights
    encounter = _page(alice, url)['encounter']
    assert next(m for m in encounter['monsters'] if m['base'] == 'Coward')['morale_broken']
    assert (encounter['standing'], encounter['defeated']) == (1, 1)
    xp = _page(alice, f'/campaigns/{cid}/xp/monsters?encounter={encounter["id"]}')
    assert xp['prefill']['monsters'] == [{'name': 'Coward', 'hd': '1', 'count': 1}]
