import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spellTerms } from '../src/lib/format.js';

// OSE's terms (game.yaml): spell levels are "level", read as circles.
const OSE = { spell_level: 'level', caster_types: { arcane: 'Arcane', divine: 'Divine' } };
// Dolmenwood's (DPB p78, p100): Ranks, and holy magic.
const DW = { spell_level: 'Rank', caster_types: { arcane: 'Arcane', divine: 'Holy' } };

test('OSE keeps its ordinal circles and Level labels', () => {
  const t = spellTerms(OSE);
  assert.deepEqual([t.head(1), t.head(3), t.group(2), t.group(0), t.at], ['1st', '3rd', '2nd circle', 'Cantrips', 'circle']);
  assert.deepEqual([t.full(1), t.short(4), t.caster('divine'), t.ordinal], ['Level 1', 'L4', 'Divine', true]);
});

test('Dolmenwood reads Rank and Holy', () => {
  const t = spellTerms(DW);
  assert.deepEqual([t.head(1), t.group(2), t.at, t.full(5), t.short(4)], ['Rank 1', 'Rank 2', 'Rank', 'Rank 5', 'R4']);
  assert.deepEqual([t.caster('divine'), t.caster('arcane'), t.ordinal], ['Holy', 'Arcane', false]);
});

test('no terms fall back to OSE', () => {
  const t = spellTerms(undefined);
  assert.deepEqual([t.head(1), t.full(2), t.short(1), t.caster('divine')], ['1st', 'Level 2', 'L1', 'Divine']);
});
