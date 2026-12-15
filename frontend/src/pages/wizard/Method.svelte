<script>
  // Demihuman method (only when the rules let each player decide, PB p13):
  // race and class chosen separately, or one demihuman class that replaces
  // both (PB p18). Two radio cards in the preset-picker style.
  import { app } from '../../lib/state.svelte.js';
  import AbilitySummary from './AbilitySummary.svelte';
  let { data } = $props();
  const race = $derived(app.game.terms?.race ?? '');
  const aRace = $derived(app.game.terms?.a_race ?? '');
  const demihumans = $derived(app.game.terms?.demihumans ?? '');
  const raceClass = $derived(app.game.terms?.race_class ?? '');
  const chosen = $derived(data.methods.find((m) => m.selected)?.id ?? '');
  // A pick resets to the server's view whenever the step data refreshes.
  let picked = $derived(chosen);
  const label = $derived(
    picked === 'demihuman_class' ? 'Next: Class ☞' : picked ? `Next: ${race} ☞` : 'Next ☞');
</script>

<h2>How to Play {demihumans}</h2>
<p class="muted">
  These rules let you decide. Pick {aRace} and then a class it allows, or play
  a {raceClass.toLowerCase()}, which is both your {race.toLowerCase()} and your class.
</p>
{#if chosen}
  <p class="muted small">Changing this clears your {race.toLowerCase()}, class and everything after them.</p>
{/if}

<AbilitySummary rows={data.ability_summary} />

<form method="post" action="/wizard/{data.draft_id}/method" class="step-form method-pick">
  <ul class="preset-cards" data-methods>
    {#each data.methods as m (m.id)}
      <li>
        <label class={['preset-card', picked === m.id && 'selected']} data-method={m.id}>
          <input type="radio" name="race_method" value={m.id} required checked={picked === m.id}
                 onchange={() => (picked = m.id)}>
          <span class="gem" aria-hidden="true"></span>
          <span class="preset-text">
            <span class="preset-title">{m.name}</span>
            <span class="preset-summary">{m.summary}</span>
          </span>
        </label>
      </li>
    {/each}
  </ul>
  <div class="form-actions">
    <button type="submit" class="gbtn" disabled={!picked}><span class="gem"></span>{label}</button>
  </div>
</form>
