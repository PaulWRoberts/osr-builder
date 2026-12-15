"""The referee's dungeon turn clock: the pure clock (aose/engine/turn_clock.py),
the game defaults (GameProfile.turn_clock) and the clock's pages
(aose/web/turn_clock_routes.py): turns, light sources, rest, timers and
wandering monster checks."""
import pytest

from aose.data.loader import GameData
from aose.engine import turn_clock as rules
from aose.models.game import TurnClockRules
from aose.paths import game_dir
from tests.test_campaign_routes import _treasure_campaign, csrf, hosted  # noqa: F401

SPA = {'X-AOSE-SPA': '1', 'Accept': 'application/json'}


def _state(**settings):
    state = rules.new_state(TurnClockRules())
    state['settings'].update(settings)
    return state


def _torch(left=6):
    return {'id': 't', 'name': 'Torch 1', 'turns': 6, 'left': left, 'lit': True}


# ── the game defaults ───────────────────────────────────────────────────────

@pytest.mark.parametrize('game', ['ose', 'dolmenwood'])
def test_games_set_the_book_numbers(game):
    clock = GameData.load(game_dir(game)).game.turn_clock
    assert (clock.rest_every, clock.check_every, clock.check_chance) == (6, 2, 1)
    lights = {k.id: k.turns for k in clock.lights}
    assert (lights['torch'], lights['lantern']) == (6, 24)     # OSE PB p97, DPB p117
    assert lights.get('candle') == (6 if game == 'dolmenwood' else None)   # DPB p117


# ── the clock ───────────────────────────────────────────────────────────────

def test_a_torch_burns_out_after_six_turns():
    state = _state()
    state['lights'] = [_torch(), {**_torch(24), 'id': 'l', 'name': 'Lantern 1', 'turns': 24}]
    state, events, unspent = rules.advance(state, 6)
    torch, lantern = state['lights']
    assert (torch['left'], torch['lit'], lantern['left'], lantern['lit']) == (0, False, 18, True)
    assert 'Turn 6: Torch 1 burns out' in events and unspent == 0
    state, _, _ = rules.advance(state, 1)
    assert state['lights'][0]['left'] == 0                 # stays listed, spent


def test_a_doused_light_keeps_what_is_left():
    state = _state()
    state['lights'] = [{**_torch(), 'lit': False}]
    state, _, _ = rules.advance(state, 3)
    assert state['lights'][0]['left'] == 6


def test_rest_one_turn_in_six():
    state = _state()
    state, _, _ = rules.advance(state, 4)
    assert rules.rest_status(state) == {'due': False, 'overdue': False, 'turns_to_rest': 1}
    state, _, _ = rules.advance(state, 1)
    assert rules.rest_status(state)['due']                 # 5 explored: the 6th is rest
    state, events, _ = rules.advance(state, 3)
    assert rules.rest_status(state)['overdue'] and state['since_rest'] == 8
    assert events == ['Turn 6: rest overdue']              # logged once
    state['lights'] = [_torch()]
    state, _, _ = rules.advance(state, 1, resting=True)
    assert state['since_rest'] == 0 and not rules.rest_status(state)['overdue']
    assert state['lights'][0]['left'] == 5                 # resting still burns light
    assert state['turn'] == 9


def test_checks_fall_due_every_two_turns():
    state, _, _ = rules.advance(_state(), 5)
    assert (state['checks_due'], state['since_check']) == (2, 1)
    state, _, _ = rules.advance(state, 1, resting=True)    # rest turns count too
    assert state['checks_due'] == 3
    state, _, _ = rules.advance(state, 144)
    assert state['checks_due'] == rules.MAX_CHECKS_DUE


def test_an_automatic_check_that_finds_monsters_stops_the_clock():
    rolls = iter([False, True])
    state = _state()
    state['lights'] = [_torch()]
    state, events, unspent = rules.advance(state, 6, roll_check=lambda: next(rolls))
    assert state['turn'] == 4 and unspent == 2 and state['checks_due'] == 0
    assert state['lights'][0]['left'] == 2
    assert events[-1] == 'Turn 4: wandering monster check — encounter!'
    assert 'Turn 2: wandering monster check — nothing' in events


def test_timers_count_down_and_end():
    state = _state()
    state['timers'] = [{'id': 'a', 'name': 'Light', 'kind': 'spell', 'left': 2, 'turns': 2, 'source': ''},
                       {'id': 'b', 'name': 'Bless', 'kind': 'spell', 'left': 6, 'turns': 6, 'source': ''}]
    state, events, _ = rules.advance(state, 2)
    assert [t['name'] for t in state['timers']] == ['Bless']
    assert 'Turn 2: Light ends' in events


def test_advance_bounds():
    for turns in (0, rules.MAX_ADVANCE + 1):
        with pytest.raises(ValueError):
            rules.advance(_state(), turns)


@pytest.mark.parametrize('text,turns', [
    ('6 turns', 6), ('1 turn', 1), ('1 hour', 6), ('2 hours', 12), ('12 rounds', 1),
    ('90 rounds', 2), ('30 minutes', 3), ('1d6 turns', '1d6'), ('2d4+1 turns', '2d4+1'),
    ('1 turn per level', None), ('permanent', None), ('instant', None), ('1d4 hours', None)])
def test_spell_durations_as_turns(text, turns):
    assert rules.duration_turns(text) == turns


def test_a_wandering_roll_is_one_d6():
    import random
    rolled = [rules.wandering_roll(1, 6, random.Random(seed)) for seed in range(40)]
    assert all(r['encounter'] == (r['total'] <= 1) for r in rolled)
    assert {r['total'] for r in rolled} <= set(range(1, 7))


def test_elapsed():
    assert (rules.elapsed(0), rules.elapsed(3), rules.elapsed(15)) == ('0m', '30m', '2h 30m')


# ── the pages ───────────────────────────────────────────────────────────────

def _clock(client, cid):
    return client.get(f'/campaigns/{cid}/clock', headers=SPA).json()['data']['clock']


def test_the_clock_through_its_pages(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    url = f'/campaigns/{cid}/clock'
    clock = _clock(alice, cid)
    assert (clock['turn'], clock['revision']) == (0, 0)     # read without a row
    token = csrf(alice, url)

    def post(path, **data):
        return alice.post(url + path, data={'csrf': token, 'revision': str(_clock(alice, cid)['revision']),
                                             **data})

    assert post('/lights', kind='torch', count='2').status_code == 303
    post('/timers', name='Light', turns='12', kind='spell', source='Brother Ambrose')
    assert post('/advance', turns='6').status_code == 303
    clock = _clock(alice, cid)
    assert clock['turn'] == 6 and clock['elapsed'] == '1h 00m'
    assert [(light['name'], light['left'], light['lit']) for light in clock['lights']] == \
        [('Torch 1', 0, False), ('Torch 2', 0, False)]
    assert clock['rest']['overdue'] and clock['checks_due'] == 3
    assert clock['timers'][0]['left'] == 6
    assert clock['log'][0]['text'] == 'Turn 6: rest overdue'

    # A rest turn clears the debt; a roll uses up one due check.
    post('/advance', turns='1', rest='1')
    checked = alice.post(url + '/check', headers=SPA, data={
        'csrf': token, 'revision': str(_clock(alice, cid)['revision'])})
    assert checked.status_code == 200, checked.text
    assert [d['sides'] for d in checked.json()['dice']] == [6]
    clock = _clock(alice, cid)
    assert clock['since_rest'] == 0 and clock['checks_due'] == 2
    assert 'wandering monster check' in clock['log'][0]['text']

    # A renewed torch is back to full.
    torch = clock['lights'][0]['id']
    post(f'/lights/{torch}', action='relight')
    assert _clock(alice, cid)['lights'][0] == {**clock['lights'][0], 'left': 6, 'lit': True}

    # A stale revision moves nothing.
    stale = alice.post(url + '/advance', data={'csrf': token, 'revision': '1', 'turns': '1'})
    assert stale.status_code == 409
    toasted = alice.post(url + '/advance', headers=SPA, data={'csrf': token, 'revision': '1', 'turns': '1'})
    assert toasted.status_code == 409 and 'moved on' in toasted.json()['detail']   # a toast, not a page
    missing = alice.post(url + '/advance', data={'csrf': token, 'turns': '1'})
    assert missing.status_code == 400
    assert _clock(alice, cid)['turn'] == 7

    post('/reset')
    clock = _clock(alice, cid)
    assert (clock['turn'], clock['lights'], clock['timers']) == (0, [], [])


def test_settings_and_automatic_checks(hosted):
    app, clients = hosted
    alice = clients['alice']
    _, cid, _ = _treasure_campaign(app)
    url = f'/campaigns/{cid}/clock'
    token = csrf(alice, url)
    rev = lambda: str(_clock(alice, cid)['revision'])  # noqa: E731
    bad = alice.post(url + '/settings', data={'csrf': token, 'revision': rev(), 'rest_every': '1',
                                               'check_every': '2', 'check_chance': '1'})
    assert bad.status_code == 400
    alice.post(url + '/settings', data={'csrf': token, 'revision': rev(), 'rest_every': '6',
                                        'check_every': '1', 'check_chance': '6', 'auto_check': '1'})
    advanced = alice.post(url + '/advance', headers=SPA, data={'csrf': token, 'revision': rev(),
                                                               'turns': '5'})
    assert advanced.status_code == 200
    clock = _clock(alice, cid)
    assert clock['turn'] == 1 and clock['checks_due'] == 0       # 6-in-6: stops at once
    assert clock['log'][0]['text'] == 'Stopped for the encounter: 4 of 5 turns not spent'


def test_only_the_referee_sees_the_clock(hosted):
    app, clients = hosted
    _, cid, _ = _treasure_campaign(app)
    bob = clients['bob']
    assert bob.get(f'/campaigns/{cid}/clock', headers=SPA).status_code in (403, 404)
    assert bob.post(f'/campaigns/{cid}/clock/advance',
                    data={'csrf': csrf(bob), 'turns': '1'}).status_code in (403, 404)


def test_the_clock_runs_down_character_effects(hosted):
    """Moving the clock on is game time for the campaign's characters too:
    their timed effects (aose/engine/effects.py) run down by the turns spent."""
    from aose.data.games import load_pinned
    from aose.models.effect import ActiveEffect
    app, clients = hosted
    alice = clients['alice']
    thorin, cid, _ = _treasure_campaign(app)
    database = app.state.database
    data = GameData.load(game_dir('ose'))
    with database.transaction() as conn:
        row = conn.execute('SELECT spec FROM characters WHERE id=?', (thorin,)).fetchone()
        spec = load_pinned(row['spec'], data)
        spec.active_effects = [ActiveEffect(id='e1', name='Bless', source='custom', rounds_left=120),
                               ActiveEffect(id='e2', name='Shield', source='custom', rounds_left=60),
                               ActiveEffect(id='e3', name='Blinded', source='custom')]
        conn.execute('UPDATE characters SET spec=? WHERE id=?', (spec.model_dump_json(), thorin))
    url = f'/campaigns/{cid}/clock'
    token = csrf(alice, url)
    assert alice.post(url + '/advance', data={'csrf': token, 'revision': '0', 'turns': '1'}).status_code == 303
    with database.transaction() as conn:
        spec = load_pinned(conn.execute('SELECT spec FROM characters WHERE id=?', (thorin,)).fetchone()['spec'], data)
    # Shield's 1 turn is spent, Bless has 1 turn (60 rounds) left, Blinded has no duration.
    assert [(e.name, e.rounds_left) for e in spec.active_effects] == [('Bless', 60), ('Blinded', None)]
    assert any(line['text'] == 'Thorin: Shield ended' for line in _clock(alice, cid)['log'])
