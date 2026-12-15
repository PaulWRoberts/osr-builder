// Acquisition lines — the one wire shape every "get a thing" action posts
// (aose/models/acquisition.py). The server owns every rule; these only build
// the line and send it.
import { postForm } from './state.svelte.js';

/**
 * The material option ``materialId`` of a shop row or enchant base ("" =
 * steel), or null when the row has no drop-down or no such option.
 */
export function materialOption(item, materialId = '') {
  return (item.materials ?? []).find((m) => m.id === (materialId ?? '')) ?? null;
}

/** The option a material drop-down starts on (the server marks it). */
export function defaultMaterial(item) {
  return (item.materials ?? []).find((m) => m.default)?.id ?? '';
}

/**
 * A shop-catalog item, in the quantity the shop sells it, in ``materialId``
 * ("" = steel): one purchase is the option's bundle (material ammunition: one).
 */
export function catalogLine(item, materialId = '') {
  const option = materialOption(item, materialId);
  return { kind: 'catalog', catalog_id: item.id,
    count: option?.bundle_count ?? item.default_count ?? 1, material_id: materialId ?? '' };
}

/** An enchanted copy of ``base`` ({id, default_count, materials}) in ``materialId``. */
export function enchantedLine(base, enchantmentId, materialId = '') {
  const option = materialOption(base, materialId);
  return { kind: 'enchanted', catalog_id: base.id, enchantment_id: enchantmentId,
    count: option?.bundle_count ?? base.default_count ?? 1, material_id: materialId ?? '' };
}

/**
 * POST one line to an acquire endpoint. ``mode`` is 'buy' (spends carried
 * coins) or 'add' (free). ``inDrawer`` keeps the shop drawer open afterwards.
 */
export function postLine(url, line, mode, { inDrawer = false } = {}) {
  const form = new FormData();
  form.set('line', JSON.stringify(line));
  form.set('mode', mode);
  return postForm(url, form, { inDrawer });
}

/**
 * Stored lines (a treasure package's, dumped without defaults) as editable
 * lot lines: the defaults the lot's controls need filled back in — above all
 * ``identified``, whose stored default is true while a posted lot without it
 * arrives unidentified — and a client-only ``uid`` for keying.
 */
export function lotLines(lines, prefix = 'saved') {
  return lines.map((line, i) => ({
    ...line, count: line.count ?? 1, identified: line.identified ?? true,
    appearance: line.appearance ?? '', uid: `${prefix}-${i}`,
  }));
}

/** A lot as the JSON a form posts: client-only keys (uid, unavailable) dropped. */
export function postedLines(lines) {
  return JSON.stringify(lines.map(({ uid, unavailable, ...line }) => line));
}
