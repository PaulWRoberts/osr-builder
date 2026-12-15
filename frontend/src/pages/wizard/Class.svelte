<script>
  import { app } from '../../lib/state.svelte.js';
  import AbilitySummary from './AbilitySummary.svelte';
  import SelectOne from './SelectOne.svelte';
  let { data } = $props();
  const race = $derived(app.game.terms?.race ?? '');
  const demihumans = $derived(app.game.terms?.demihumans ?? '');
  const raceClass = $derived((app.game.terms?.race_class ?? '').toLowerCase());
  let picked = $state(data.classes.filter((c) => c.selected).length);
  // A prime-requisite XP adjustment as the book prints it: +5%, ±0%, −10%.
  const pct = (n) => (n > 0 ? `+${n}%` : n < 0 ? `−${-n}%` : '±0%');
  const primes = (cls) => (cls.prime_scores ?? []).map((p) => `${p.ability} ${p.score}`).join(', ');
  const items = $derived(data.classes.map((c) => ({
    ...c, enabled: !!c.available, reason: c.select_reason || '',
  })));
</script>

<h2>{#if data.race_as_class_mode}Choose Class &amp; {race}{:else}Choose Class{/if}</h2>
{#if data.race_as_class_mode}
  <p class="muted">{race}-as-Class mode is active &mdash; {demihumans.toLowerCase()} are full classes.
     Picking one (e.g. <em>Dwarf</em>) sets both class and {race.toLowerCase()} in one step.</p>
{:else}
  <p class="muted">Filtered by your {race.toLowerCase()} ({data.race_name}) and ability scores. Highlight a class to read its entry.</p>
{/if}

{#if data.multiclass_enabled}
  <p class="hint">Multi-classing is on: pick up to {data.max_classes} classes. The character
     tracks XP and level separately per class and uses the best benefits of each.
     Picking a single class is still fine.</p>
{/if}

<AbilitySummary rows={data.ability_summary} />

<form method="post" action="/wizard/{data.draft_id}/class" class="step-form">
  <SelectOne {items} inputName="class_id" multi={!!data.multiclass_enabled} cap={data.max_classes}
             required={!data.multiclass_enabled} label={data.multiclass_enabled ? 'Select classes' : 'Select one class'}
             bind:count={picked}>
    {#snippet sub(cls)}{#if cls.prime_scores?.length}<span class="so-prime">{app.game.terms?.prime_short} <span class="num">{primes(cls)}</span>{' · '}XP <span class="num">{pct(cls.xp_pct)}</span>{#if cls.xp_best_pct != null}<span class="so-better">{' '}(<span class="num">{pct(cls.xp_best_pct)}</span> by adjusting)</span>{/if}</span>{' · '}{/if}HD {cls.hit_die}{#if cls.race_locked} · {raceClass}{/if}{/snippet}
    {#snippet facts(cls)}
      {#if cls.race_locked}
        <span class="rule-pending" title="{race}-as-class entry — selecting this also locks your {race.toLowerCase()}.">{raceClass} — sets your {race.toLowerCase()} too</span>
      {/if}
      <span class="card-detail">HD: {cls.hit_die}</span>
      <span class="card-detail">{app.game.terms?.prime_short}: {primes(cls) || cls.prime_requisites.join(', ')}</span>
      {#if cls.prime_scores?.length}
        <span class="card-detail">XP adjustment: <span class="num">{pct(cls.xp_pct)}</span>{#if cls.xp_best_pct != null}, <span class="num">{pct(cls.xp_best_pct)}</span> if you adjust your scores next{/if}</span>
      {/if}
      {#if cls.level_cap}<span class="card-detail">{data.race_name} max level: {cls.level_cap}</span>{/if}
    {/snippet}
  </SelectOne>
  <div class="form-actions"><button type="submit" class="gbtn" disabled={picked === 0}><span class="gem"></span>Next: Adjustments ☞</button></div>
</form>
