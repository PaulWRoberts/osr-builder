<script>
  // Structured detail renderer for row expanders and modals:
  // card = { stats: [{label, value}], description, notes }; `extraNotes`
  // (e.g. a loaded arrow's) follow the card's own material notes.
  import { md } from '../lib/format.js';
  let { card, extraNotes = [] } = $props();
  const notes = $derived([...new Set([...(card?.notes ?? []), ...extraNotes])]);
</script>

{#if card}
  <div class="detail-card">
    {#if card.stats?.length}
      <dl class="detail-stats">
        {#each card.stats as s, i (i)}
          <div><dt>{s.label}</dt><dd>{s.value}</dd></div>
        {/each}
      </dl>
    {/if}
    {#if notes.length}
      <p class="detail-notes">{#each notes as n, i (i)}{#if i} · {/if}{n}{/each}</p>
    {/if}
    {#if card.description}<div class="detail-desc prose">{@html md(card.description)}</div>{/if}
  </div>
{/if}
