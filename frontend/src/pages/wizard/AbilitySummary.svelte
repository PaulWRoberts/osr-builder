<script>
  import { signed } from '../../lib/format.js';
  let { rows } = $props();
</script>

{#if rows?.length}
  <table class="ability-strip">
    <tbody>
      <tr>{#each rows as ab (ab.name)}<th>{ab.name}</th>{/each}</tr>
      <tr>{#each rows as ab (ab.name)}<td class="num">{ab.score} <span class="muted">({signed(ab.modifier)})</span></td>{/each}</tr>
    </tbody>
  </table>
{/if}
