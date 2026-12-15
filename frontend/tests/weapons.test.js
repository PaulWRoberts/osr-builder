import { test } from 'node:test';
import assert from 'node:assert/strict';
import { attackNotes, orderAttacks } from '../src/lib/weapons.js';

test('Unarmed goes last once a weapon is in hand, and stays when alone', () => {
  const un = { name: 'Unarmed', unarmed: true };
  const sw = { name: 'Sword' };
  const dg = { name: 'Dagger' };
  assert.deepEqual(orderAttacks([un, sw, dg]).map((a) => a.name), ['Sword', 'Dagger', 'Unarmed']);
  assert.deepEqual(orderAttacks([un]).map((a) => a.name), ['Unarmed']);
});

test('notes: penalties in rubric, hands, ammunition, and only the qualities the row does not already say', () => {
  const atk = { proficient: false, hand: 'off', loaded_ammo_name: 'Arrows',
    qualities: ['melee', 'missile', 'two_handed', 'brace'] };
  const names = { two_handed: 'Two-handed' };
  assert.deepEqual(attackNotes(atk, { names, proficiency: true, penalty: -2 }), [
    { text: 'non-prof. −2', pen: true }, { text: 'off-hand −4' }, { text: 'Arrows' },
    { text: 'two-handed' }, { text: 'brace' }]);
  // without the proficiency rule there is no penalty to show
  assert.equal(attackNotes({ proficient: false }, {}).length, 0);
});

test('an unloaded launcher says so instead of its ammunition; the matrix table adds the range', () => {
  const bow = { proficient: true, unloaded: true, unloaded_label: 'no arrows', loaded_ammo_name: 'Arrows', range_ft: [50, 100, 150] };
  assert.deepEqual(attackNotes(bow, { withRange: true }), [{ text: 'no arrows', pen: true }, { text: '50/100/150′' }]);
});

test('loaded ammunition that attack rolls spend says how much is left; endless ammo does not', () => {
  const bow = { proficient: true, loaded_ammo_name: 'Arrows (quiver of 20)', loaded_ammo_count: 12 };
  assert.deepEqual(attackNotes(bow), [{ text: 'Arrows (quiver of 20)' }, { text: '12 left' }]);
  assert.deepEqual(attackNotes({ proficient: true, loaded_ammo_name: 'Void Cell' }), [{ text: 'Void Cell' }]);
});
