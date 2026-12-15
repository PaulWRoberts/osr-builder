// Ability-table cells and movement wording, read from the game's profile
// (the payload's `game` block) rather than from OSE's label text.

const columnsOf = (game, ability) => game?.ability_columns?.[ability] ?? [];

/**
 * The column id of each cell of an ability row, by position. The sheet lists
 * one cell per profile column, in order, then (for a prime ability) a trailing
 * XP-adjustment cell that belongs to no column: its id is `null`.
 */
export function cellIds(game, ability, cells) {
  const columns = columnsOf(game, ability);
  return cells.map((_, i) => columns[i]?.id ?? null);
}

/**
 * The caption of each cell (the column's compact label, else its label) and
 * the full label to show as a tooltip when the caption is a shortened form.
 * The trailing XP cell is captioned "XP", with its own label as the tooltip.
 */
export function cellCaps(game, ability, cells) {
  const columns = columnsOf(game, ability);
  return cells.map((c, i) => {
    const col = columns[i];
    if (!col) return columns.length ? { cap: 'XP', title: c.label } : { cap: c.label, title: undefined };
    const cap = col.short ?? col.label;
    return { cap, title: cap !== col.label ? col.label : undefined };
  });
}

/**
 * Movement as the game words it: feet per turn and per round, or (under
 * `movement_display: speed`) the base rate per turn exploring and "Speed N"
 * for an encounter.
 */
export function speedText(game, base, encounter) {
  if (game?.movement_display === 'speed') {
    return { explore: `${base}′ per turn`, encounter: `Speed ${encounter}` };
  }
  return { explore: `${base}′`, encounter: `${encounter}′` };
}
