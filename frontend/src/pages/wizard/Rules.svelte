<script>
  import RulesetFields from '../../components/RulesetFields.svelte';
  import { app } from '../../lib/state.svelte.js';
  let { data } = $props();
  const race = $derived((app.game.terms?.race ?? '').toLowerCase());
</script>

<h2>Optional Rules</h2>
<p class="muted">
  These choices set how the rest of the wizard runs for this character. They
  start from the preset you picked; changes here apply to this character only.
  To keep a set of rules for next time, build a preset in
  <a href={app.game.urls?.settings ?? '/settings'}>Settings</a>.
</p>
<p class="muted small">
  Changing the {race}/class mode clears your {race} and class and every later
  choice. Other changes only clear narrowly-affected steps.
</p>

<form method="post" action="/wizard/{data.draft_id}/rules" class="settings-form step-form">
  <RulesetFields {data} />
  <div class="form-actions">
    <button type="submit" class="primary">
      {#if data.draft.abilities !== undefined}Save Rules &rarr;{:else}Continue: Roll Abilities &rarr;{/if}
    </button>
  </div>
</form>
