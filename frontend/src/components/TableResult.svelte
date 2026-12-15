<script>
  // One kept table result (a roll, a wandering monster check or a treasure
  // type): its title and lines, and for each monster it turned up a form that
  // adds them to an encounter (a new one, or one the referee already has).
  import Token from '../pages/campaigns/Token.svelte';
  import { campaignTime } from '../lib/format.js';
  let { result, campaignId, csrf, encounters = [] } = $props();
</script>

<article class="table-result" data-result={result.id}>
  <header><strong>{result.title}</strong>{#if result.at}<span class="campaign-meta"> · {campaignTime(result.at)}</span>{/if}</header>
  {#if result.lines?.length}<ul class="table-result-lines">{#each result.lines as line, i (i)}<li>{line}</li>{/each}</ul>{/if}
  {#if result.gp_value}<p class="campaign-meta">Worth about {result.gp_value.toLocaleString()} gp</p>{/if}
  {#each result.monsters ?? [] as m, i (i)}
    <form method="post" action="/campaigns/{campaignId}/tables/results/{result.id}/encounter" class="campaign-inline" data-add-encounter><Token {csrf} />
      <input type="hidden" name="index" value={i}>
      <label>Encounter<select name="encounter_id" aria-label="Encounter for {m.name}">
        <option value="">New encounter</option>
        {#each encounters as e (e.id)}<option value={e.id}>{e.name}</option>{/each}
      </select></label>
      <button class="btn">Add {m.count} × {m.name} to encounter</button>
    </form>
  {/each}
</article>

<style>
  .table-result{padding:10px 0;border-bottom:1px solid var(--hair)}
  .table-result:last-child{border-bottom:0}
  .table-result-lines{margin:6px 0;padding-left:1.2em}
</style>
