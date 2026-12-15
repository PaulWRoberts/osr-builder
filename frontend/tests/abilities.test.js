import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cellIds, cellCaps, speedText } from '../src/lib/abilities.js';

test('cells map to column ids by position; the trailing XP cell has none', () => {
  const game = { ability_columns: { DEX: [{ id: 'ac' }, { id: 'missile' }] } };
  assert.deepEqual(cellIds(game, 'DEX', [{}, {}, { label: 'XP Modifier' }]), ['ac', 'missile', null]);
});

test('captions use the column short label, else its label; the XP cell reads XP', () => {
  const game = { ability_columns: { INT: [
    { id: 'spoken_languages', label: 'Spoken Languages', short: 'Languages' },
    { id: 'literacy', label: 'Literacy', short: null }] } };
  const cells = [{ label: 'Spoken Languages' }, { label: 'Literacy' }, { label: 'XP Modifier' }];
  assert.deepEqual(cellCaps(game, 'INT', cells), [
    { cap: 'Languages', title: 'Spoken Languages' },
    { cap: 'Literacy', title: undefined },
    { cap: 'XP', title: 'XP Modifier' }]);
});

test('speed display shows Speed 40 for a speed game', () => {
  assert.equal(speedText({ movement_display: 'speed' }, 120, 40).encounter, 'Speed 40');
  assert.equal(speedText({ movement_display: 'speed' }, 120, 40).explore, '120′ per turn');
});

test('feet display is unchanged', () => {
  assert.deepEqual(speedText({ movement_display: 'feet' }, 120, 40), { explore: '120′', encounter: '40′' });
});
