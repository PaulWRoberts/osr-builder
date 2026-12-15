<script>
  // The referee's encounters: each one holds monsters from the game's catalogue
  // or typed by name and Hit Dice, with their own hit points and rolls.
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  let { data } = $props();
  const campaign = $derived(data.campaign);
  // Running first, then planned, then ended (End fight on the encounter page).
  const GROUPS = [{ status: 'running', label: 'Running' }, { status: 'planned', label: 'Planned' }, { status: 'ended', label: 'Ended' }];
  const OUTCOME = { defeated: 'defeated', partial: 'partial XP', none: 'no XP' };
</script>

<Shell title="Encounters — {campaign.name}">
  <header class="campaign-heading"><h1>Encounters</h1><p>{campaign.name} · Build an encounter from the monster books or by name and Hit Dice, track each monster's hit points and roll its attacks, damage, saves and morale. Only you see your encounters. When the fight is over, End fight on the encounter puts the defeated monsters' XP on the adventure tally.</p>
    <div class="campaign-actions"><a class="btn" href="/campaigns/{campaign.id}/session">Session</a><a class="btn" href="/campaigns/{campaign.id}/tables">Tables</a><a class="btn" href="/campaigns/{campaign.id}/xp/monsters">Monster XP</a><a class="btn" href="/campaigns/{campaign.id}">Back to roster</a></div></header>
  <div class="campaign-columns">
    <section class="group" data-shelf="encounters"><div class="bar">Your encounters<span class="meta">{data.encounters.length}</span></div><div class="gbody">
      {#if data.encounters.length}{#each GROUPS as g (g.status)}{@const list = data.encounters.filter((e) => (e.status ?? 'planned') === g.status)}{#if list.length}<h2>{g.label}</h2><ul class="campaign-list" aria-label="{g.label} encounters">{#each list as e (e.id)}
        <li data-encounter={e.id} data-status={g.status}><span><strong>{e.name}</strong> <span class="tag">{g.label}</span>
          <span class="campaign-meta campaign-item-detail">{e.monsters} {e.monsters === 1 ? 'monster' : 'monsters'}{#if e.monsters && g.status !== 'ended'}{' '}· {e.standing} still standing{/if}{#if g.status === 'ended' && e.outcome?.outcome}{' '}· {OUTCOME[e.outcome.outcome] ?? e.outcome.outcome}{/if}</span>
          {#if e.note}<span class="campaign-meta campaign-item-detail">{e.note}</span>{/if}</span>
          <a class="btn" href="/campaigns/{campaign.id}/encounters/{e.id}">Open</a></li>{/each}</ul>{/if}{/each}
      {:else}<p>No encounters yet.</p>{/if}
    </div></section>
    <section class="group"><div class="bar">New encounter</div><div class="gbody">
      <form method="post" action="/campaigns/{campaign.id}/encounters" class="campaign-form"><Token csrf={data.csrf} />
        <label>Name<input name="name" maxlength="120" required placeholder="Goblin ambush"></label>
        <label>Note (optional)<input name="note" maxlength="2000" placeholder="Room 12, the old shrine"></label>
        <button class="btn dark">Create encounter</button>
      </form>
    </div></section>
  </div>
</Shell>
