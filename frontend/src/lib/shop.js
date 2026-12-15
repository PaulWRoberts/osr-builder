// Shop helpers shared by every host's footer (components/ShopFoot.svelte):
// the purse in words, the load line, and the category index. Pure functions,
// unit-tested in frontend/tests/shop.test.js.

const ORDER = ['pp', 'gp', 'ep', 'sp', 'cp'];

/** "34 gp 6 sp": every coin in the purse, highest first ("0 gp" when empty). */
export function purseText(purse) {
  const parts = ORDER.map((d) => [d, (purse ?? []).filter((c) => c.denom === d)
    .reduce((n, c) => n + c.count, 0)]).filter(([, n]) => n > 0);
  return parts.length ? parts.map(([d, n]) => `${n.toLocaleString('en-GB')} ${d}`).join(' ') : '0 gp';
}

/**
 * The load in one line for the shop footer, from a sheet-shaped payload
 * (carried_weight_cn, movement_base, slot_encumbrance): "Load 640 cn · 60′",
 * "Equipped 3/10 · Stowed 9/16 · Speed 40", or null when no encumbrance rule
 * counts weight.
 */
export function loadText(sheet, game) {
  if (!sheet) return null;
  const speed = game?.movement_display === 'speed';
  const move = sheet.movement_base === 0 ? 'over-encumbered'
    : speed ? `${game?.terms?.movement ?? 'Speed'} ${sheet.movement_encounter ?? sheet.movement_base}`
      : `${sheet.movement_base}′`;
  const se = sheet.slot_encumbrance;
  if (se) {
    const last = (bands) => bands[bands.length - 1];
    return `${game?.terms?.equipped ?? 'Equipped'} ${se.equipped}/${last(se.equipped_bands)} · `
      + `${game?.terms?.packed ?? 'Stowed'} ${se.packed}/${last(se.packed_bands)} · ${move}`;
  }
  if (sheet.carried_weight_cn === null || sheet.carried_weight_cn === undefined) return null;
  if (sheet.encumbrance_table?.mode === 'basic') return null;
  return `Load ${sheet.carried_weight_cn.toLocaleString('en-GB')} cn · ${move}`;
}

/**
 * The category index: everyday categories first, then the rarely bought
 * after a bar, each with its row count. ``shown`` filters the rows counted
 * (the Market leaves out what can't be bought); empty categories drop out.
 */
export function categoryIndex(categories, shown = () => true) {
  const entries = (categories ?? []).map((c) => ({
    id: c.id, name: c.name, rarely: !!c.rarely, count: c.items.filter(shown).length,
  })).filter((c) => c.count > 0);
  return { everyday: entries.filter((c) => !c.rarely), rarely: entries.filter((c) => c.rarely) };
}

/** A receipt line in words: "Arrows ×20 (Silver)". */
export function receiptName(line) {
  return `${line.name}${line.units > 1 ? ` ×${line.units}` : ''}`;
}

const named = (row) => `${row.name ?? row.item_name}${(row.count ?? 1) > 1 ? ` ×${row.count}` : ''}`;

/**
 * The wizard's "Your gear" summary: one line per place, from the inventory
 * groups the sheet panes use (Worn, Carried, Stashed, each animal and
 * vehicle). A container lists what is inside it. Empty places drop out.
 */
export function gearSummary(groups) {
  const lines = [];
  for (const g of groups ?? []) {
    const worn = [...(g.equipped_attacks ?? []).filter((a) => !a.unarmed), ...(g.equipped_worn ?? [])].map(named);
    const kept = [
      ...(g.loose ?? []).map(named),
      ...(g.ammo ?? []).map(named),
      ...(g.containers ?? []).map((c) => (c.contents?.length
        ? `${c.name} (${c.contents.map(named).join(', ')})` : c.name)),
    ];
    if (g.kind === 'carried') {
      if (worn.length) lines.push({ key: 'worn', label: 'Worn', text: worn.join(', ') });
      if (kept.length) lines.push({ key: 'carried', label: g.caps?.bucket_label ?? 'Carried', text: kept.join(', ') });
    } else if (g.kind === 'animal' || g.kind === 'vehicle') {
      lines.push({ key: `${g.kind}-${g.id}`, label: g.label, text: [...worn, ...kept].join(', ') || 'carrying nothing' });
    } else if (worn.length + kept.length) {
      lines.push({ key: `${g.kind}-${g.id ?? ''}`, label: g.label, text: [...worn, ...kept].join(', ') });
    }
  }
  return lines;
}
