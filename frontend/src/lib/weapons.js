// The Record's weapon table (pages/sheet/WeaponTable.svelte): row order and
// the Notes a row carries.

/** Weapons first, in the sheet's order; Unarmed last when anything else is in hand. */
export function orderAttacks(attacks) {
  if (attacks.length < 2) return [...attacks];
  return [...attacks.filter((a) => !a.unarmed), ...attacks.filter((a) => a.unarmed)];
}

// Qualities a row already says: melee is the default, and a missile weapon's
// figures are in its Range.
const SAID = new Set(['melee', 'missile']);

const lower = (s) => s.charAt(0).toLowerCase() + s.slice(1);

/**
 * The tags a weapon row carries, in reading order, as `{text, pen}` (`pen`:
 * set in rubric, a penalty or a weapon that can't fire). `names` maps quality
 * ids to names (`sheet.weapon_qualities_reference`); `proficiency` says the
 * non-proficiency penalty is in play; `withRange` adds the range figure (the
 * matrix table has no Range column).
 */
export function attackNotes(atk, { names = {}, proficiency = false, penalty = null, withRange = false } = {}) {
  const out = [];
  if (!atk.proficient && proficiency) out.push({ text: `non-prof. ${String(penalty ?? '').replace('-', '−')}`.trim(), pen: true });
  if (atk.specialised) out.push({ text: 'spec.' });
  if (atk.hand === 'main') out.push({ text: 'primary −2' });
  else if (atk.hand === 'off') out.push({ text: 'off-hand −4' });
  if (atk.unloaded) out.push({ text: atk.unloaded_label ?? 'unloaded', pen: true });
  else if (atk.loaded_ammo_name) {
    out.push({ text: atk.loaded_ammo_name });
    // attack rolls spend it (aose/engine/ammo.py `fire`): how much is left
    if (atk.loaded_ammo_count != null) out.push({ text: `${atk.loaded_ammo_count} left` });
  }
  if (withRange && atk.range_ft) out.push({ text: `${atk.range_ft[0]}/${atk.range_ft[1]}/${atk.range_ft[2]}′` });
  for (const q of atk.qualities ?? []) {
    if (!SAID.has(q)) out.push({ text: lower(names[q] ?? q.replace(/_/g, ' ')) });
  }
  return out;
}
