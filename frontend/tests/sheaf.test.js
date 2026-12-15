import { test } from 'node:test';
import assert from 'node:assert/strict';
import { seedFrom, tornPolygon, lean, railState, ringStain } from '../src/lib/sheaf.js';

test('seedFrom is stable and distinguishes keys', () => {
  assert.equal(seedFrom('s1'), seedFrom('s1'));
  assert.notEqual(seedFrom('s1'), seedFrom('s2'));
  assert.ok(Number.isInteger(seedFrom('x')) && seedFrom('x') >= 0);
});

test('tornPolygon is deterministic with 4*(n+1) vertices inside the tear depth', () => {
  const a = tornPolygon(42), b = tornPolygon(42);
  assert.equal(a, b);
  assert.notEqual(a, tornPolygon(43));
  assert.ok(a.startsWith('polygon(') && a.endsWith(')'));
  assert.equal(a.slice(8, -1).split(',').length, 4 * 91);
  const px = [...a.matchAll(/(\d+(?:\.\d+)?)px/g)].map((m) => +m[1]);
  assert.equal(px.length, 4 * 91);
  assert.ok(px.every((d) => d >= 1 && d <= 7 * 2.6 + 1));
});

test('tornPolygon honours points and depth', () => {
  const p = tornPolygon(7, { points: 10, depth: 2 });
  assert.equal(p.slice(8, -1).split(',').length, 4 * 11);
  const px = [...p.matchAll(/(\d+(?:\.\d+)?)px/g)].map((m) => +m[1]);
  assert.ok(px.every((d) => d >= 1 && d <= 2 * 2.6 + 1));
});

test('lean stays within ±0.4deg and is stable', () => {
  const seen = new Set();
  for (const k of ['Equipment', 'Treasure', 'Company', 'Spells', 'Notes', 'Coins']) {
    const v = lean(k);
    assert.ok(v >= -0.4 && v <= 0.4, `${k} → ${v}`);
    assert.equal(v, lean(k));
    assert.equal(v, Math.round(v * 100) / 100);
    seen.add(v);
  }
  assert.ok(seen.size > 1);
});

test('railState reports overflow and edges', () => {
  assert.deepEqual(railState(0, 300, 300), { on: false, ratio: 0, above: false, below: false });
  assert.deepEqual(railState(0, 301, 300), { on: false, ratio: 0, above: false, below: false });
  assert.deepEqual(railState(0, 600, 300), { on: true, ratio: 0, above: false, below: true });
  assert.deepEqual(railState(150, 600, 300), { on: true, ratio: 0.5, above: true, below: true });
  assert.deepEqual(railState(300, 600, 300), { on: true, ratio: 1, above: true, below: false });
  assert.deepEqual(railState(400, 600, 300), { on: true, ratio: 1, above: true, below: false });
});

test('ringStain is seeded: stable per key, varies across keys, sometimes absent', () => {
  const keys = Array.from({ length: 60 }, (_, i) => `sheet:${i}`);
  const styles = keys.map((k) => ringStain(seedFrom(k)));
  assert.deepEqual(styles, keys.map((k) => ringStain(seedFrom(k))));
  const present = styles.filter(Boolean);
  assert.ok(present.length > 30 && present.length < 60, `${present.length} of 60 stained`);
  assert.ok(new Set(present).size === present.length, 'every stain differs');
  for (const s of present) {
    assert.match(s, /^--ring:radial-gradient\(circle [\d.]+px at -?[\d.]+% -?[\d.]+%,/);
    assert.match(s, /;--ring2:radial-gradient\(circle [\d.]+px at /);
  }
});

test('ringStain keeps the cup in the margins and honours the radius range', () => {
  for (let i = 0; i < 200; i++) {
    const s = ringStain(seedFrom(`k${i}`), { r: [40, 50] });
    if (!s) continue;
    const [, r, x, y, a] = /circle ([\d.]+)px at (-?[\d.]+)% (-?[\d.]+)%,transparent [\d.]+px,rgba\(120,72,20,([\d.]+)\)/.exec(s);
    assert.ok(+r >= 40 && +r <= 50, `r ${r}`);
    const nearX = +x <= 6 || +x >= 94, nearY = +y <= 6 || +y >= 94;
    assert.ok(nearX || nearY, `centre ${x}% ${y}% is not in a margin`);
    assert.ok(+a > 0 && +a <= 0.12, `alpha ${a}`);
  }
});
