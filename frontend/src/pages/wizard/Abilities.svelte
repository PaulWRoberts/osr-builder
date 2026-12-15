<script>
  import { signed } from '../../lib/format.js';
  import RulesSummary from '../../components/RulesSummary.svelte';
  let { data } = $props();
  // A referee building a retainer may set the six scores instead of rolling.
  const ORDER = ['STR', 'INT', 'WIS', 'DEX', 'CON', 'CHA'];
  const current = (name) => data.ability_rows.find((r) => r.name === name)?.score ?? 10;
</script>

<h2>Abilities</h2>

{#if data.campaign_rules}<RulesSummary summary={data.campaign_rules} />{/if}

{#if !data.abilities_rolled}
  <p class="muted">Roll <strong>3d6 in order</strong>, one score at a time, from
     Strength down to Charisma.</p>
{:else if data.abilities_set}
  <p class="muted">Set by the referee.</p>
{:else}
  <p class="muted">Rolled 3d6 in order.</p>
  {#if data.subpar}
    <p class="creation-warning">
      <strong>Sub-par character:</strong>
      {#if data.all_low}all six scores are lower than 9.{:else}{data.very_low.join(' and ')}
        are lower than 7.{/if} The rules
      let you start over &mdash; use <em>Roll again</em> below for a fresh set, or
      proceed as-is.
    </p>
  {/if}
{/if}

<table class="abilities-roll">
  <thead><tr><th>Ability</th><th>Dice</th><th>Score</th><th>Mod</th></tr></thead>
  <tbody>
    {#each data.ability_rows as ab (ab.name)}
      <tr class:pending={ab.score == null}>
        <td>{ab.name}</td>
        {#if ab.score != null}
          <td class="muted">{#if ab.dice?.length}{ab.dice.join(' + ')}{/if}</td>
          <td class="num">{ab.score}</td>
          <td class="num">{signed(ab.modifier)}</td>
        {:else if ab.name === data.next_ability}
          <td colspan="3">
            <form method="post" action="/wizard/{data.draft_id}/abilities/roll" class="inline-form">
              <button type="submit" class="primary">Roll {ab.name}</button>
            </form>
          </td>
        {:else}
          <td class="muted" colspan="3">&mdash;</td>
        {/if}
      </tr>
    {/each}
  </tbody>
</table>

{#if data.can_set_abilities}
  <details class="set-abilities" open={data.abilities_set || undefined}>
    <summary>Or set the scores</summary>
    <form method="post" action="/wizard/{data.draft_id}/abilities/set" class="inline-form" data-set-abilities>
      {#each ORDER as name (name)}
        <label>{name} <input type="number" name={name} min="3" max="18" required value={current(name)} style="width:3.5rem"></label>
      {/each}
      <button type="submit">Set scores</button>
    </form>
  </details>
{/if}

{#if data.abilities_rolled}
  {#if data.can_reroll}
    <form method="post" action="/wizard/{data.draft_id}/abilities/reset" class="inline-form">
      <button type="submit">{data.abilities_set ? 'Roll instead' : 'Roll again'}</button>
    </form>
  {/if}
  <form method="post" action="/wizard/{data.draft_id}/abilities" class="step-form">
    <button type="submit" class="primary">Continue &rarr;</button>
  </form>
{/if}
