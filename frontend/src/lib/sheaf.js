// Pure, deterministic helpers for the Sheaf look. SSR-safe: no DOM access.

/** Unsigned 32-bit FNV-1a hash of a string — a stable seed per key. */
export function seedFrom(key) {
  let h = 0x811c9dc5;
  const s = String(key);
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

/** mulberry32 — the same stream the C5 mockup's tear() used. */
function rng(seed) {
  let s = seed | 0;
  return () => {
    s = (s + 0x6d2b79f5) | 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * A torn-edge CSS polygon(): 4 × (points + 1) vertices, walking
 * top → right → bottom → left, each inset 1…depth px (rarely ×2.6).
 */
export function tornPolygon(seed, { points = 90, depth = 7 } = {}) {
  const r = rng(seed || 1);
  const j = () => ((r() < 0.05 ? depth * 2.6 : depth) * r() + 1).toFixed(1);
  const at = (i) => ((i / points) * 100).toFixed(2);
  const p = [];
  for (let i = 0; i <= points; i++) p.push(`${at(i)}% ${j()}px`);
  for (let i = 0; i <= points; i++) p.push(`calc(100% - ${j()}px) ${at(i)}%`);
  for (let i = points; i >= 0; i--) p.push(`${at(i)}% calc(100% - ${j()}px)`);
  for (let i = points; i >= 0; i--) p.push(`${j()}px ${at(i)}%`);
  return `polygon(${p.join(',')})`;
}

/**
 * A cup-ring stain for one sheet, as inline custom properties for `.parch`
 * (`--ring`, `--ring2`), or '' when this sheet escaped the cup (about one in three).
 * The cup sits in a margin — its centre within 6% of an edge, often half off the
 * paper — so the ring crosses little ink; its faint echo (the cup set down twice)
 * lies at a seeded angle, which is what turns one sheet's ring from the next.
 */
export function ringStain(seed, { r: [rMin, rMax] = [52, 78], absent = 0.32 } = {}) {
  const n = rng((seed ^ 0x5bd1e995) || 1);
  if (n() < absent) return '';
  const f = (v) => +v.toFixed(1);
  const r = f(rMin + (rMax - rMin) * n());
  const along = 10 + 80 * n(); // somewhere along the chosen edge
  const into = -3 + 9 * n(); // -3%…6% in from it
  const edge = Math.floor(n() * 4); // 0 top, 1 right, 2 bottom, 3 left
  const [x, y] = [[along, into], [100 - into, along], [along, 100 - into], [into, along]][edge].map(f);
  const a = +(0.07 + 0.05 * n()).toFixed(3);
  const ring = (cr, cx, cy, ca) =>
    `radial-gradient(circle ${cr}px at ${cx}% ${cy}%,transparent ${f(cr - 7)}px,` +
    `rgba(120,72,20,${ca}) ${f(cr - 5)}px,transparent ${f(cr - 1)}px)`;
  const turn = n() * 2 * Math.PI, d = r * (0.14 + 0.12 * n());
  const ex = f(x + (Math.cos(turn) * d) / 11), ey = f(y + (Math.sin(turn) * d) / 8.5); // px → % of a 1100 × 850 sheet
  return `--ring:${ring(r, x, y, a)};--ring2:${ring(f(r * 0.96), ex, ey, +(a * 0.45).toFixed(3))}`;
}

/** A banner's hand-placed tilt: degrees in [-0.4, 0.4], 2 decimals, stable per key. */
export function lean(key) {
  return Math.round((rng(seedFrom(key))() * 0.8 - 0.4) * 100) / 100;
}

/** Ink scroll-rail state for a fixed list area. */
export function railState(scrollTop, scrollHeight, clientHeight) {
  const max = scrollHeight - clientHeight;
  if (!(max > 2)) return { on: false, ratio: 0, above: false, below: false };
  return {
    on: true,
    ratio: Math.min(1, Math.max(0, scrollTop / max)),
    above: scrollTop > 2,
    below: scrollTop < max - 2,
  };
}

/** Fit-to-window scale for the 1180 × 890 stage (spec §5.2), clamped to [0.8, 1.25]. */
export function fitScale(width, height, plaque) {
  const k = Math.min((width - 40) / 1180, (height - plaque - 34) / 890);
  return Math.min(1.25, Math.max(0.8, k));
}

/** The sheet d steps from `top` in reading order, or null past either end. */
export function stepSheet(ids, top, d) {
  const j = ids.indexOf(top) + d;
  return j >= 0 && j < ids.length ? ids[j] : null;
}

/** A `#sheet-n` fragment → that sheet's id, when n is in range. */
export function sheetFromHash(hash, ids) {
  const m = /^#sheet-(\d+)$/.exec(hash || '');
  if (!m) return null;
  const n = Number(m[1]);
  return n >= 1 && n <= ids.length ? ids[n - 1] : null;
}

/** The pile with `id` laid on top; the others keep their relative order. */
export function pileOrder(order, id) {
  return order.includes(id) ? [id, ...order.filter((x) => x !== id)] : [...order];
}

/**
 * Roll needed to hit each armour class for a THAC0, under THAC0 or ascending AC: AC 9..0 with
 * the roll as plain `thac0 - ac` (ascending 10..19 labels). The attack matrix is not computed
 * here; see `attackCells`.
 */
export function toHitRow(thac0) {
  return [9, 8, 7, 6, 5, 4, 3, 2, 1, 0].map((desc) => ({ desc, asc: 19 - desc, roll: thac0 - desc }));
}

/**
 * The sheet's to-hit cells `{desc, asc, roll}`: the header row (no `atk`) or one weapon's row.
 * With the attack matrix (`descending_matrix`) the server sends both: `sheet.attack_matrix` is
 * the THAC0 row for AC 9..-3 and `atk.matrix` the natural roll each weapon needs, its modifier
 * taken off the row's entry after the lookup (PB p239, p245). Other systems use `toHitRow`.
 */
export function attackCells(sheet, atk) {
  if (sheet.ac_system === 'descending_matrix') {
    return sheet.attack_matrix.map((c, i) => ({ desc: c.ac, asc: 19 - c.ac, roll: atk ? atk.matrix[i] : c.roll }));
  }
  return toHitRow(atk ? atk.to_hit_thac0 : sheet.thac0);
}

/** Encumbrance threshold marks as percentages of the maximum load. */
export function encMarks(limits, max) {
  if (!(max > 0)) return [];
  return limits.map((cn) => ({ cn, pct: Math.round((cn / max) * 1000) / 10 }));
}

/** Phone list cap: is the area clipped, and how many rows start at or below the clip line? */
export function capState(scrollHeight, clientHeight, rowTops, limit) {
  if (!(scrollHeight - clientHeight > 2)) return { capped: false, hidden: 0 };
  return { capped: true, hidden: rowTops.filter((top) => top + 20 > limit).length };
}
