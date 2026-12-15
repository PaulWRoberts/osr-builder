<script>
  // The weapon table of a Record (the PC's and a retainer's own): the attack
  // line, then one ruled row per weapon in hand.
  //
  // By AC system (docs/ARCHITECTURE.md, "The Record's layout"):
  // - ascending and THAC0: Weapon · Dmg · Hit · [Range] · Notes. Hit already
  //   gives the roll (d20 + Hit against AC, or against THAC0 − AC), so there is
  //   no per-AC grid;
  // - the attack matrix: Weapon · Dmg · Hit · AC 9 … −3, because the matrix is
  //   not linear at its ends (it holds at 20) and the grid carries information.
  //   Phones show it as a strip under each weapon.
  // The table holds three ruled rows; more weapons scroll inside it, so The
  // Record keeps its fixed height. Unarmed sits last, muted, beside a weapon.
  import { getContext } from 'svelte';
  import InkRail from '../../components/sheaf/InkRail.svelte';
  import { signed } from '../../lib/format.js';
  import { attackCells } from '../../lib/sheaf.js';
  import { attackNotes, orderAttacks } from '../../lib/weapons.js';

  let {
    sheet,                 // the Record's sheet (a PC's or a retainer's)
    attacks,               // the rows to show, in the sheet's order
    rowOf,                 // atk → the roll key's row index
    rollOn,                // (kind, key, weapon) → click handler
    modalFor = () => undefined,   // atk → the row's data-modal
    who = '',              // "Mirel's " in a retainer's aria labels
    missile,               // the missile figure the attack line shows
    breakdown = null,      // the attack line's modal (the PC's "modal-matrix")
    proficiency = false,   // the non-proficiency tag is in play
    warning = '',          // "Weakened — cannot attack", a gear warning
    head = undefined,      // a snippet in the Weapon head cell (weapon sets)
  } = $props();

  // Attack rolls spend ammo (the sheet's `ammo_tracking`): a row that can't
  // fire says so on its Hit figure, and the server refuses the roll with why.
  const inv = getContext('inv');
  const tracked = $derived(!!inv?.ammo_tracking?.tracked);
  const dry = (atk) => tracked && atk.unloaded;
  const hitTitle = (atk) => (dry(atk)
    ? `Can't roll: ${atk.unloaded_label === 'unloaded' ? 'no ammunition loaded' : atk.unloaded_label}`
    : 'Roll to hit');

  const asc = $derived(sheet.ac_system === 'ascending');
  const matrix = $derived(sheet.ac_system === 'descending_matrix');
  const rows = $derived(orderAttacks(attacks));
  const ranged = $derived(!matrix && rows.some((a) => a.range_ft || a.thrown?.range_ft));
  const acCells = $derived(matrix ? attackCells(sheet) : []);
  const names = $derived(Object.fromEntries((sheet.weapon_qualities_reference ?? []).map((q) => [q.id, q.name])));
  const extra = $derived(matrix ? acCells.length : 1 + (ranged ? 1 : 0));
  const blanks = $derived(Math.max(0, 3 - rows.length));
  const hit = (atk) => (asc ? signed(atk.to_hit_ascending) : signed(sheet.thac0 - atk.to_hit_thac0));
  const thrownHit = (t) => (asc ? signed(t.to_hit_ascending) : signed(sheet.thac0 - t.to_hit_thac0));
  const range = (r) => (r ? `${r[0]}/${r[1]}/${r[2]}′` : '');
  const ac = (n) => (n < 0 ? `−${-n}` : String(n));
  const muted = (atk) => atk.unarmed && rows.length > 1;

  let scroller = $state();
</script>

{#snippet line()}
  <span class="g"><span class="k">{asc ? 'Attack' : matrix ? 'Matrix row' : 'THAC0'}</span>
    <b class="num">{asc ? signed(sheet.attack_bonus) : matrix ? `THAC0 ${sheet.thac0}` : sheet.thac0}</b>{#if sheet.attack_has_conditional}<span class="dag">†</span>{/if}</span>
  <span class="g">· <span class="k">Missile</span> <b class="num">{signed(missile)}</b></span>
  <span class="g">· <span class="k">Attacks</span> <b class="num">{sheet.attacks_per_round ?? 1}</b><i>/round</i>{#if breakdown} <i>☞</i>{/if}</span>
{/snippet}

{#snippet thrownFig(atk, i, tid = 'thrown-figure')}<span data-testid={tid}>{atk.thrown.label} <button type="button" class="rollfig" onclick={rollOn('attack', `${i}:thrown`, atk.weapon_id)}
    aria-label="Roll {who}{atk.name} {atk.thrown.label} attack" title="Roll the {atk.thrown.label} attack">{thrownHit(atk.thrown)}</button> · <button type="button" class="rollfig" onclick={rollOn('damage', `${i}:thrown`, atk.weapon_id)}
    aria-label="Roll {who}{atk.name} {atk.thrown.label} damage" title="Roll the {atk.thrown.label} damage">{atk.thrown.damage}</button>{#if matrix && atk.thrown.range_ft} · {range(atk.thrown.range_ft)}{/if}</span>{/snippet}

<div class="atkline">
  {#if warning}<p class="hint warn" role="note">{warning}</p>{/if}
  {#if breakdown}
    <button type="button" class="atkf hot" data-modal={breakdown} data-testid="attack-line">{@render line()}</button>
  {:else}
    <span class="atkf" data-testid="attack-line">{@render line()}</span>
  {/if}
</div>
<div class={['weapsa', rows.length > 3 && 'scrolls']}>
  <div class="weapscroll" bind:this={scroller}>
    <table class={['weap', matrix ? 'matrix' : 'flat']}>
      <thead>
        <tr><th class="l">Weapon in hand{@render head?.()}</th><th class="dmg">Dmg</th><th class="hit" title={asc ? 'Attack bonus' : 'Bonus to the roll'}>Hit</th>
          {#if matrix}
            {#each acCells as c (c.desc)}<th class="acn" title="Roll needed to hit armour class {ac(c.desc)}">{ac(c.desc)}</th>{/each}
          {:else}
            {#if ranged}<th class="rng" title="Short / medium / long range">Range</th>{/if}
            <th class="nts">Notes</th>
          {/if}
        </tr>
        {#if matrix}
          <tr class="mxhead" aria-hidden="true"><th colspan="3"><span class="mxcap">roll needed vs armour class</span>
            <span class="mxstrip">{#each acCells as c (c.desc)}<span>{ac(c.desc)}</span>{/each}</span></th></tr>
        {/if}
      </thead>
      <tbody>
        {#each rows as atk (atk)}
          {@const i = rowOf(atk)}
          {@const notes = attackNotes(atk, { names, proficiency, penalty: sheet.proficiencies?.penalty, withRange: matrix })}
          <tr class={['w', modalFor(atk) && 'hot', muted(atk) && 'muted']} data-modal={modalFor(atk)}>
            <td class="l">{atk.name}{#if atk.count > 1} ×{atk.count}{/if}{#if atk.notes?.length}<em class="note" role="img" title={atk.notes.join(' · ')} aria-label={atk.notes.join(' · ')}>†</em>{/if}
              {#if matrix}{#each notes as n, j (j)}<em class={n.pen && 'pen'}>{n.text}</em>{/each}{#if atk.thrown}<em>{@render thrownFig(atk, i)}</em>{/if}
              {:else}<!-- phones drop the Notes and Range columns: the tags ride under the name -->
                <span class="pnotes">{#each notes as n, j (j)}<em class={n.pen && 'pen'}>{n.text}</em>{/each}{#if atk.range_ft ?? atk.thrown?.range_ft}<em>{range(atk.range_ft ?? atk.thrown?.range_ft)}</em>{/if}{#if atk.thrown}<em>{@render thrownFig(atk, i, 'thrown-figure-phone')}</em>{/if}</span>{/if}</td>
            <td class="m">{#if atk.damage}<button type="button" class="rollfig" onclick={rollOn('damage', String(i), atk.weapon_id)}
                aria-label="Roll {who}{atk.name} damage" title="Roll damage">{atk.damage}</button>{/if}</td>
            <td class="m"><button type="button" class={['rollfig', dry(atk) && 'dry']} onclick={rollOn('attack', String(i), atk.weapon_id)}
                aria-label="Roll {who}{atk.name} attack" title={hitTitle(atk)}>{hit(atk)}</button></td>
            {#if matrix}
              {#each attackCells(sheet, atk) as c (c.desc)}<td class="m acn">{c.roll}</td>{/each}
            {:else}
              {#if ranged}<td class="m rng">{range(atk.range_ft ?? atk.thrown?.range_ft)}</td>{/if}
              <td class="nts">{#each notes as n, j (j)}{#if j}<span class="sep">{' · '}</span>{/if}<span class={n.pen && 'pen'}>{n.text}</span>{/each}{#if atk.thrown}{#if notes.length}<span class="sep">{' · '}</span>{/if}{@render thrownFig(atk, i)}{/if}</td>
            {/if}
          </tr>
          {#if matrix}
            <!-- phones: the matrix as a strip under the weapon (sheet.css) -->
            <tr class="mxrow" aria-hidden="true"><td colspan="3"><span class="mxstrip">{#each attackCells(sheet, atk) as c (c.desc)}<span>{c.roll}</span>{/each}</span></td></tr>
          {/if}
        {/each}
        {#each { length: blanks } as _, j (j)}
          <tr class="blank"><td class="l">&nbsp;</td><td></td><td></td>{#each { length: extra } as _c, k (k)}<td></td>{/each}</tr>
        {/each}
      </tbody>
    </table>
  </div>
  {#if scroller && rows.length > 3}<InkRail target={scroller} />{/if}
</div>
