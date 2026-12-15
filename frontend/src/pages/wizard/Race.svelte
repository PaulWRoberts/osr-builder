<script>
  import { app } from '../../lib/state.svelte.js';
  import AbilitySummary from './AbilitySummary.svelte';
  import SelectOne from './SelectOne.svelte';
  let { data } = $props();
  const race = $derived(app.game.terms?.race ?? '');
  const races = $derived(app.game.terms?.races ?? '');
  const aRace = $derived(app.game.terms?.a_race ?? '');
  let picked = $state(data.races.some((r) => r.selected) ? 1 : 0);
  const items = $derived(data.races.map((r) => ({
    ...r, enabled: !!r.meets_requirements, reason: r.select_reason || '',
  })));
</script>

<h2>Choose {race}</h2>
<p class="muted">Highlight {aRace} to read its entry. Struck-through {races.toLowerCase()} need ability scores you don't have.</p>

<AbilitySummary rows={data.ability_summary} />

<form method="post" action="/wizard/{data.draft_id}/race" class="step-form">
  <SelectOne {items} inputName="race_id" required label="Select one {race.toLowerCase()}" bind:count={picked}>
    {#snippet sub(r)}{#if r.infravision}infravision {r.infravision}′{/if}{/snippet}
    {#snippet facts(r)}
      {#if r.requirements && Object.keys(r.requirements).length}
        <span class="card-detail">Requires: {Object.entries(r.requirements).map(([ab, v]) => `${ab} ${v}+`).join(', ')}</span>
      {/if}
      {#if r.ability_changes?.length}
        <span class="card-detail small">{r.ability_changes.map((ch) => `${ch.name} ${ch.delta > 0 ? '+' : ''}${ch.delta}`).join(', ')}</span>
      {/if}
      {#if r.infravision}<span class="card-detail">Infravision: {r.infravision}'</span>{/if}
    {/snippet}
  </SelectOne>
  <div class="form-actions"><button type="submit" class="gbtn" disabled={picked === 0}><span class="gem"></span>Next: Class ☞</button></div>
</form>
