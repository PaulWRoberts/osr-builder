<script>
  // The Rules tab (unnumbered, before abilities) of an independent character:
  // it starts on the player's default preset, and here they can pick another
  // whole set of table rules (built-in presets, then their own), or Customise
  // to open the rule form seeded from the preset picked last (`seed`; empty
  // keeps the draft's current rules). Cards show a one-line summary of the
  // preset's content and choices — never the book's B/X / AD&D rule tags.
  import Ribbon from '../../components/sheaf/Ribbon.svelte';
  import { app } from '../../lib/state.svelte.js';
  let { data } = $props();
  const builtin = $derived(data.presets.filter((p) => p.builtin));
  const mine = $derived(data.presets.filter((p) => !p.builtin));
  // A pick resets to the server's view whenever the step data refreshes.
  let picked = $derived(
    data.customise.selected ? data.customise.id : (data.presets.find((p) => p.selected)?.id ?? ''));
  let seed = $derived(data.presets.find((p) => p.selected)?.id ?? '');
  function choose(id) {
    picked = id;
    if (id !== data.customise.id) seed = id;
  }
  const label = $derived(
    picked === data.customise.id ? 'Customise the rules ☞'
      : data.draft.abilities !== undefined ? 'Use these rules ☞' : 'Next: Roll Abilities ☞');
</script>

<h2>Rules of the Table</h2>
<p class="muted">
  The rules and books this character is made under. It starts with your default
  preset; pick another here, or Customise to choose every optional rule and book,
  starting from a preset. Not sure? Beginner is the book's advice for new players.
</p>
{#if data.draft.abilities !== undefined}
  <p class="muted small">Changing the rules now clears any later choices they affect.</p>
{/if}

{#snippet card(p)}
  <li>
    <label class={['preset-card', picked === p.id && 'selected']} data-preset={p.id}>
      <input type="radio" name="preset_id" value={p.id} required checked={picked === p.id}
             onchange={() => choose(p.id)}>
      <span class="gem" aria-hidden="true"></span>
      <span class="preset-text">
        <span class="preset-title">{p.name}{#if p.default}<span class="preset-default-tag">your default</span>{/if}</span>
        <span class="preset-summary">{p.summary}</span>
      </span>
    </label>
  </li>
{/snippet}

<form method="post" action="/wizard/{data.draft_id}/preset" class="step-form preset-pick">
  <input type="hidden" name="seed" value={seed}>
  <Ribbon text="Built-in" />
  <ul class="preset-cards" data-presets="builtin">
    {#each builtin as p (p.id)}{@render card(p)}{/each}
  </ul>
  {#if mine.length}
    <Ribbon text="My presets" />
    <ul class="preset-cards" data-presets="mine">
      {#each mine as p (p.id)}{@render card(p)}{/each}
    </ul>
  {/if}
  <ul class="preset-cards preset-custom">
    {@render card({ id: data.customise.id, name: 'Customise',
                    summary: 'Choose every optional rule and book yourself, starting from the preset picked above.' })}
  </ul>
  <div class="form-actions">
    <button type="submit" class="gbtn" disabled={!picked}><span class="gem"></span>{label}</button>
    <a href={app.game.urls?.settings ?? '/settings'} class="mini"><span class="gem"></span>Manage presets and my default</a>
  </div>
</form>
