import { test } from 'node:test';
import assert from 'node:assert/strict';
import { usesPer, usesPeriod, usesRemaining } from '../src/lib/uses.js';

test('a daily ability (no period in the payload) reads per day', () => {
  assert.equal(usesPer({ max_uses: 2 }), '2/day');
  assert.equal(usesRemaining({ max_uses: 2, remaining: 1 }), '1 / 2 uses remaining today · resets on rest.');
});

test('other periods name themselves after the count', () => {
  assert.deepEqual(['level', 'week', 'year', 'ever'].map((period) => usesPer({ max_uses: 1, period })),
    ['1 per Level', '1 per week', '1 per year', '1 ever']);
  assert.equal(usesRemaining({ max_uses: 1, remaining: 0, period: 'ever' }), '0 / 1 uses remaining · never restored.');
});

test('an ability card names the period in words, with how the uses come back', () => {
  assert.equal(usesPeriod({ max_uses: 1 }), 'Once a day · restored by a night’s rest.');
  assert.equal(usesPeriod({ max_uses: 2, period: 'week' }), 'Twice a week · restore by hand when the week is out.');
  assert.equal(usesPeriod({ max_uses: 3, period: 'level' }), '3 times per Level · restored at each new Level.');
  assert.equal(usesPeriod({ max_uses: 1, period: 'year' }), 'Once a year · restore by hand when the year is out.');
  assert.equal(usesPeriod({ max_uses: 1, period: 'ever' }), 'Once only · never restored.');
});
