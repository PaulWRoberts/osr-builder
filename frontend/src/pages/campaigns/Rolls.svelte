<script>
  // The campaign's dice log (aose/campaigns/rolls.py): rolls made from sheets
  // for everyone, and for the referee the ones made for their eyes only.
  // New rolls arrive live and the page quietly re-reads (lib/live.svelte.js).
  import Shell from './Shell.svelte';
  import { campaignTime } from '../../lib/format.js';
  let { data } = $props();
  const campaign = $derived(data.campaign);
</script>

<Shell title="Campaign rolls">
  <header class="campaign-heading"><h1>Rolls</h1><p>{campaign.name}</p><a class="btn" href="/campaigns/{campaign.id}">Back to roster</a></header>
  <section class="group"><div class="bar">{campaign.is_referee ? 'Every roll shared with the table or with you' : 'Rolls shared with the table'}</div><div class="gbody">
    <ul class="campaign-list rolls-log" data-testid="roll-log">
      {#each data.rolls as r (r.id)}
        <li class={r.visibility}>
          <span><strong>{r.character}</strong>{#if r.roller} <i>({r.roller})</i>{/if} · {r.label}: <span class="num">{r.notation} → {r.total}</span>{#if r.dice.length > 1} <span class="num">({r.dice.join(' · ')})</span>{/if}{#if r.outcome} — {r.outcome}{/if}{#if r.visibility === 'referee'} <span class="tag">referee only</span>{/if}</span>
          <span>{campaignTime(r.created_at)}</span>
        </li>
      {:else}<li>No rolls shared yet. Rolls made from a character's sheet for everyone{campaign.is_referee ? ' or for you' : ''} appear here.</li>{/each}
    </ul>
  </div></section>
</Shell>
