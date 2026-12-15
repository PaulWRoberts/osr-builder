// Ports of the Jinja filters the templates leaned on, kept output-identical
// where tests or layout depend on it.
import { marked } from 'marked';

/** Python '%+d': +0, +3, -2 (integers, truncated). */
export function signed(n) {
  const v = Math.trunc(Number(n) || 0);
  return v < 0 ? `-${Math.abs(v)}` : `+${v}`;
}

/** Jinja |int (truncation toward zero). */
export function int(n) {
  return Math.trunc(Number(n) || 0);
}

/**
 * A gp amount as the app shows it: grouped, copper-exact, decimals only when
 * fractional (5,000 · 6.6 · 7.5 · 0.08). No unit; callers add " gp".
 * (Server twin: aose/engine/detail.py format_gp.)
 */
export function money(n) {
  return Number((Number(n) || 0).toFixed(2)).toLocaleString('en-GB', { maximumFractionDigits: 2 });
}

/** An owned item's shown name: a destroyed one drops its " (destroyed)"
 * suffix where a Destroyed tag already says so. */
export function itemName(row) {
  return row.destroyed ? row.name.replace(/ \(destroyed\)$/, '') : row.name;
}

/** Jinja |capitalize: first letter upper, the rest lower. */
export function capitalize(s) {
  const str = String(s ?? '');
  return str.charAt(0).toUpperCase() + str.slice(1).toLowerCase();
}

/** Jinja |title. */
export function title(s) {
  return String(s ?? '').replace(/\w\S*/g, (w) => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase());
}

/** 's' unless n == 1. */
export function plural(n, suffix = 's') {
  return n === 1 ? '' : suffix;
}

/** campaign_time filter: unix seconds → 'YYYY-MM-DD HH:MM UTC'. */
export function campaignTime(value) {
  const d = new Date(Number(value) * 1000);
  const pad = (x) => String(x).padStart(2, '0');
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} `
    + `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())} UTC`;
}

/** Python range(n) for {#each}. */
export function range(n) {
  return Array.from({ length: Math.max(0, n | 0) }, (_, i) => i);
}

const mdCache = new Map();
/** Trusted game-data Markdown → HTML (the old |markdown filter). */
export function md(text) {
  if (!text) return '';
  let html = mdCache.get(text);
  if (html === undefined) {
    html = marked.parse(String(text), { async: false, gfm: true });
    mdCache.set(text, html);
  }
  return html;
}

/** A container's slot fill as a badge: "4/10 items", or "4 items" with no cap. */
export function slotFill(fill, terms = {}) {
  if (fill.capacity != null) return `${fill.used}/${fill.capacity} ${terms.slots ?? ''}`.trim();
  return `${fill.used} ${fill.used === 1 ? terms.slot : terms.slots}`.trim();
}

/**
 * A game's spell-level and kind-of-magic labels, from its terms
 * (`app.game.terms`). `spell_level` "level" (OSE) reads as ordinal circles:
 * "1st", "1st circle", "Level 1", "L1"; any other word (Dolmenwood "Rank",
 * DPB p78) labels a level "Rank 1", short "R1". `caster(type)` names a kind
 * of magic ("Divine"; Dolmenwood "Holy", DPB p100).
 */
export function spellTerms(terms) {
  const t = terms ?? {};
  const word = t.spell_level ?? 'level';
  const ordinal = word === 'level';
  const Word = word.charAt(0).toUpperCase() + word.slice(1);
  const ord = (n) => `${n}${['th', 'st', 'nd', 'rd'][n] ?? 'th'}`;
  const full = (n) => (n === 0 ? 'Cantrips' : `${Word} ${n}`);
  return {
    ordinal,
    word,
    head: (n) => (n === 0 ? 'Cantrips' : ordinal ? ord(n) : full(n)),
    group: (n) => (n === 0 ? 'Cantrips' : ordinal ? `${ord(n)} circle` : full(n)),
    at: ordinal ? 'circle' : Word,
    full,
    short: (n) => `${Word.charAt(0)}${n}`,
    caster: (type) => t.caster_types?.[type] ?? title(type),
  };
}
