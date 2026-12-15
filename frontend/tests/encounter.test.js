import { test } from 'node:test';
import assert from 'node:assert/strict';
import { hpState, hpPercent, initiativePrompt } from '../src/lib/encounter.js';

test('hit point states: calm above half, wounded at half, critical at a quarter, out at 0', () => {
  assert.equal(hpState(8, 8), 'calm');
  assert.equal(hpState(5, 8), 'calm');
  assert.equal(hpState(4, 8), 'wounded');
  assert.equal(hpState(3, 8), 'wounded');
  assert.equal(hpState(2, 8), 'critical');
  assert.equal(hpState(1, 8), 'critical');
  assert.equal(hpState(0, 8), 'out');
  assert.equal(hpState(-3, 8), 'out');
  assert.equal(hpState(8, 8, { fled: true }), 'out');
  assert.equal(hpState(undefined, undefined), 'calm');
});

test('the bar fill is clamped to 0–100', () => {
  assert.equal(hpPercent(-3, 8), 0);
  assert.equal(hpPercent(4, 8), 50);
  assert.equal(hpPercent(12, 8), 100);
});

test('the initiative strip asks for a roll before combat and after a new round', () => {
  const unset = [{ initiative: null }];
  const set = [{ initiative: 4 }];
  assert.equal(initiativePrompt(0, unset), 'Roll initiative, then start combat');
  assert.equal(initiativePrompt(0, set), 'Initiative rolled · Start combat');
  assert.equal(initiativePrompt(2, unset), 'Round 2: roll initiative');
  assert.equal(initiativePrompt(2, set), '');
});
