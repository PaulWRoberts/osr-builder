<script>
  // Book-style detail (race/class modal, spell cards). `entry` comes from
  // aose/web/book.py. Markdown is trusted local game data.
  import { md } from '../lib/format.js';
  let { entry } = $props();
</script>

<div class="book-entry">
  {#if entry?.stats?.length}
    <dl class="book-stats">
      {#each entry.stats as s, i (i)}
        <div><dt>{s.label}</dt><dd>{s.value}</dd></div>
      {/each}
    </dl>
  {/if}
  {#if entry?.body}
    <div class="book-body prose">{@html md(entry.body)}</div>
  {/if}
  {#each entry?.features ?? [] as f, i (i)}
    <section class="book-feature">
      <h4 class="book-feature-head">{f.name}</h4>
      <div class="book-feature-body prose">{@html md(f.text)}</div>
    </section>
  {/each}
</div>
