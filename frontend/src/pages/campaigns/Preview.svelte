<script>
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import AwardDetails from './AwardDetails.svelte';
  import TownBreakdown from './TownBreakdown.svelte';
  import { campaignTime } from '../../lib/format.js';
  let { data } = $props();
  const preview = $derived(data.preview);
  // An award made from a one-off treasure package may hand out only part of
  // it: offer to save what is left as a new package. Kept packages stay ready
  // anyway, so they get no offer. True names: this is the referee's page.
  const DENOMS = $derived(data.denoms);   // the campaign's game's coins
  const pkg = $derived(preview.package ?? null);
  const leftover = $derived.by(() => {
    const left = pkg?.leftovers;
    if (!left || pkg.keep) return [];
    const parts = [];
    if (left.xp) parts.push(`${left.xp} XP`);
    for (const d of DENOMS) if (left.coins?.[d]) parts.push(`${left.coins[d]} ${d}`);
    const named = left.names ?? (left.lines ?? []).map(() => ({ name: 'an item', count: 1 }));
    for (const line of named) parts.push(line.count > 1 ? `${line.name} × ${line.count}` : line.name);
    return parts;
  });
</script>

<Shell title="Preview award">
  <header class="campaign-heading"><h1>Preview award</h1><p>{[preview.session_label, preview.reason].filter(Boolean).join(' · ')}</p>{#if pkg}<p data-awarding-package>From the treasure package {pkg.name}{pkg.keep ? ' (kept: it stays ready)' : ''}</p>{/if}<p>Review every recipient before confirming. This preview expires {campaignTime(preview.expires_at)}.</p></header>
  {#if preview.source?.kind === 'town'}<TownBreakdown source={preview.source} recipients={preview.recipients} />{/if}
  <AwardDetails recipients={preview.recipients} stash={preview.stash?.details ?? null} />
  {#if preview.pending_treasure}
    {@const t = preview.pending_treasure}
    <section class="group" data-pending-treasure><div class="bar">Pending treasure XP<span class="meta">{t.total.toLocaleString()} XP</span></div><div class="gbody">
      <p>On confirming, “{t.name}” is recorded as found treasure: {t.treasure_xp.toLocaleString()} XP for treasure{#if t.magic_xp}{' '}and {t.magic_xp.toLocaleString()} XP for magic items{/if}, to share between {t.names.join(', ')} when you return it to base.</p>
    </div></section>
  {/if}
  <form method="post" action="/campaigns/{preview.campaign_id}/awards/{preview.id}/confirm" class="campaign-form"><Token csrf={data.csrf} />
    {#if leftover.length}
      <section class="group" data-leftovers><div class="bar">What is left of the package</div><div class="gbody campaign-form">
        <p>Not in this award: {leftover.join(' · ')}</p>
        <label class="campaign-check"><input type="checkbox" name="save_leftovers" value="1">Save what's left as a new package <span class="campaign-meta">“Rest of {pkg.name}”, ready to award later</span></label>
      </div></section>
    {/if}
    <div class="campaign-actions"><button class="btn dark">Confirm award</button><a class="btn" href="/campaigns/{preview.campaign_id}/awards/new{pkg ? `?package=${pkg.id}` : ''}">Start a new allocation</a><a class="btn" href="/campaigns/{preview.campaign_id}">Cancel</a></div>
  </form>
</Shell>
