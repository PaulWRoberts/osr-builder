<script>
  // One spell line (was spell_row). It leads with C5's circles: one per use —
  // filled while ready, struck once spent. A book spell not yet memorised shows
  // a hollow circle that memorises it in place (the drawer's own POST); with no
  // free slot at its circle it opens the spell drawer instead. The line itself
  // opens the spell's modal (cast / restore / detail). The circle sits outside
  // the modal trigger: the overlay listener would otherwise swallow its submit.
  import { range, spellTerms } from '../../lib/format.js';
  import { app } from '../../lib/state.svelte.js';
  // idp: overlay-id prefix, so a retainer's grimoire opens its own drawer/modals
  let { row, showLabels = false, base = '', free = 0, idp = '' } = $props();
  const st = $derived(spellTerms(app.game?.terms));
  const uses = $derived(row.ready + row.spent);
  const tag = $derived(row.source_kind !== 'class' ? null
    : row.ready > 0 ? 'READY' : row.spent > 0 ? 'SPENT' : row.known ? 'KNOWN' : null);
</script>

{#if uses === 0 && row.known && row.source_kind === 'class'}
  {#if free > 0}
    <form method="post" action="{base}/spells/assign" class="mem-f">
      <input type="hidden" name="class_id" value={row.class_id}>
      <input type="hidden" name="level" value={row.level}>
      <input type="hidden" name="spell_id" value={row.spell_id}>
      <input type="hidden" name="reversed" value="false">
      <button type="submit" class="mem" title="Memorise {row.display_name}" aria-label="Memorise {row.display_name}"></button>
    </form>
  {:else}
    <button type="button" class="mem" data-drawer="{idp}drawer-spells" title="No free slot at this {st.ordinal ? 'circle' : st.word} — manage spells" aria-label="Memorise {row.display_name} (no free slot: opens the spell drawer)"></button>
  {/if}
{/if}
<div class={['spell', row.ready === 0 && row.spent > 0 && 'allspent', !row.castable && 'locked']}
     data-modal={idp + row.modal_id}>
  {#if uses > 0}
    <span class="pips lead" title={row.block_reason || `${row.ready} ready · ${row.spent} spent`}>
      {#each range(row.ready) as i (i)}<i class={row.castable ? 'mem on' : 'mem on locked-pip'}></i>{/each}
      {#each range(row.spent) as i (i)}<i class="mem spent"></i>{/each}
    </span>
  {:else if !(row.known && row.source_kind === 'class')}
    <span class="mem-gap" aria-hidden="true"></span>
  {/if}
  <span class="snm">{row.display_name}{#if showLabels} <em class="src-tag">{row.source_label}</em>{/if}</span>
  {#if !row.castable && row.block_reason}
    <span class="hint scroll-reason">{row.block_reason}</span>
  {/if}
  {#if tag}<span class={['tag', tag === 'READY' && 'r']}>{tag}</span>{/if}
</div>
