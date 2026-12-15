<script>
  // Treasure XP (Referee's Tome p10): treasure the party has found is pending
  // here until it is brought back to safety. "Return to base" splits its XP
  // evenly between the participants still ticked (untick anyone who did not
  // make it back), however the loot itself was divided, as an award preview.
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import XpParticipants from './XpParticipants.svelte';
  let { data } = $props();
  const campaign = $derived(data.campaign);
  const csrf = $derived(data.csrf);
  const xp = (n) => `${n.toLocaleString()} XP`;
  const survivors = (h) => h.participants.filter((p) => p.present !== false && p.alive).map((p) => p.key);
  const isMonsters = (h) => h.entries.some((e) => e.kind === 'monsters');
  // Recorded by hand (not made by an award, not yet divided): Award party can
  // hand out its coins without recording it a second time.
  const dividable = (h) => !h.found_operation_id && !h.divided_operation_id && !isMonsters(h);
  const confirmDelete = (h) => (event) => {
    if (!confirm(`Delete ${h.name}? Its pending XP is lost. This cannot be undone.`)) event.preventDefault();
  };
</script>

{#snippet summary(h)}
  <span class="campaign-meta campaign-item-detail" data-haul-summary>{#if h.monster_xp}{xp(h.monster_xp)} for monsters{#if h.treasure_xp || h.entries.some((e) => e.kind !== 'monsters')}{' '}· {/if}{/if}{#if !h.monster_xp || h.entries.some((e) => e.kind !== 'monsters')}{xp(h.treasure_xp)} for treasure{/if}{#if h.magic_xp} · {xp(h.magic_xp)} for magic items{:else if h.entries.some((e) => e.kind === 'magic')} · magic items earn no XP (optional rule off){/if} · <strong>{xp(h.total)}</strong> in all</span>
  <span class="campaign-meta campaign-item-detail">{isMonsters(h) ? 'Fought by' : 'Found by'} {h.participants.map((p) => p.name).join(', ') || 'nobody yet'}</span>
  {#if h.note}<span class="campaign-meta campaign-item-detail">{h.note}</span>{/if}
{/snippet}

<Shell title="Treasure XP — {campaign.name}">
  <header class="campaign-heading"><h1>Treasure XP</h1><p>{campaign.name} · 1 XP per 1 gp of treasure{#if data.magic_item_xp}, plus XP for magic items (optional rule on){/if}. Characters earn it, with the XP for monsters defeated, only once the party is back at a safe base: Back in town divides everything brought home evenly between the survivors, retainers included.</p>
    <div class="campaign-actions"><a class="btn dark" href="/campaigns/{campaign.id}/town">Back in town</a><a class="btn" href="/campaigns/{campaign.id}/xp/treasure/new">Record treasure</a><a class="btn" href="/campaigns/{campaign.id}/xp/monsters">Monster XP</a><a class="btn" href="/campaigns/{campaign.id}">Back to roster</a></div></header>
  <section class="group" data-shelf="pending"><div class="bar">Pending: not yet back at base<span class="meta">{data.pending.length}</span></div><div class="gbody">
    {#each data.pending as h (h.id)}
      <article class="xp-haul" data-haul={h.id}>
        <h2>{h.name}{#if isMonsters(h)}{' '}<span class="tag">Monsters</span>{/if}</h2>
        {@render summary(h)}
        <div class="campaign-actions">{#if h.found_operation_id}<a class="btn" href="/campaigns/receipts/{h.found_operation_id}">Award that gave it</a>{/if}{#if dividable(h)}<a class="btn" href="/campaigns/{campaign.id}/awards/new?haul={h.id}" aria-label="Divide this treasure: {h.name}">Divide this treasure</a>{/if}{#if h.divided_operation_id}<a class="btn" href="/campaigns/receipts/{h.divided_operation_id}">Award that divided it</a>{/if}<a class="btn" href="/campaigns/{campaign.id}/xp/treasure/{h.id}">Edit</a>
          <form method="post" action="/campaigns/{campaign.id}/xp/treasure/{h.id}/delete" onsubmit={confirmDelete(h)}><Token {csrf} /><button class="btn danger" aria-label="Delete {h.name}">Delete</button></form></div>
        <details class="xp-return"><summary class="btn dark">Return to base</summary>
          <form method="post" action="/campaigns/{campaign.id}/xp/treasure/{h.id}/return" class="campaign-form"><Token {csrf} />
            <p>Who made it back? Only they share the {xp(h.total)}.</p>
            <XpParticipants participants={h.participants} checked={survivors(h)} />
            <label>Session<input name="session_label" maxlength="200" list="xp-sessions" value={data.current_session}></label>
            <button class="btn dark">Preview award</button>
          </form>
        </details>
      </article>
    {:else}<p>Nothing pending. Treasure you hand out with Award party or a treasure package lands here automatically; use Record treasure for anything awarded outside the app. Its XP waits here until they get it home.</p>{/each}
    <datalist id="xp-sessions">{#each data.sessions as s (s)}<option value={s}></option>{/each}</datalist>
  </div></section>
  <section class="group" data-shelf="awarded"><div class="bar">Awarded<span class="meta">{data.awarded.length}</span></div><div class="gbody">
    {#if data.awarded.length}<ul class="campaign-list">{#each data.awarded as h (h.id)}
      <li data-haul={h.id}><span><strong>{h.name}</strong>{@render summary(h)}</span>
        {#if h.awarded_operation_id}<a class="btn" href="/campaigns/receipts/{h.awarded_operation_id}">Receipt</a>{/if}</li>{/each}</ul>{/if}
    <p class="campaign-meta">Reversing a treasure award puts its treasure back to pending.</p>
  </div></section>
</Shell>
