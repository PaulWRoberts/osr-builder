<script>
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import InlineEdit from '../../components/sheaf/InlineEdit.svelte';
  import { campaignTime } from '../../lib/format.js';
  let { data } = $props();
  const campaign = $derived(data.campaign);
  const csrf = $derived(data.csrf);
  const hasOverrides = (row) => row.rules_overrides && Object.keys(row.rules_overrides).length > 0;
  const stash = $derived(data.party_stash ?? null);
  // The campaign's pages grouped by the moment of play (prep, play, after,
  // settings) for the referee; players get their few links. On phones the
  // groups fold behind one menu so the party is the first thing on screen.
  const referee = $derived(campaign.is_referee && campaign.status === 'active');
  const active = $derived(campaign.status === 'active');
  const pendingXp = $derived(referee ? data.pending_xp ?? 0 : 0);   // referee only (spec 7)
  const openSession = $derived(referee ? data.open_session ?? null : null);
  const stashLabel = (e) => (e.category === 'coin' ? `${e.count} ${e.name}` : e.count > 1 ? `${e.name} ×${e.count}` : e.name);
</script>

{#snippet groups(c)}
  <div class="roster-group"><span class="roster-when">Prep</span><div class="campaign-actions"><a class="btn" href="{c}/encounters">Encounters</a><a class="btn" href="{c}/tables">Tables</a><a class="btn" href="{c}/packages">Treasure packages</a><a class="btn" href="{c}/retainers">Retainers for hire{#if data.retainers_for_hire}{' '}({data.retainers_for_hire}){/if}</a></div></div>
  <div class="roster-group"><span class="roster-when">Play</span><div class="campaign-actions">{#if openSession}<a class="btn dark" href="{c}/session">{openSession.label} in progress{#if openSession.adventure}{' '}· {openSession.adventure.name}{/if}</a>{:else}<a class="btn dark" href="{c}/session">Start session</a>{/if}<a class="btn" href="{c}/clock">Turn clock</a><a class="btn" href="{c}/rolls">Rolls</a></div></div>
  <div class="roster-group"><span class="roster-when">After</span><div class="campaign-actions"><a class="btn" href="{c}/town">Back in town{#if pendingXp}{' '}({pendingXp.toLocaleString()} XP pending){/if}</a><a class="btn" href="{c}/awards/new">Award party</a><a class="btn" href="{c}/xp/treasure">Treasure XP</a><a class="btn" href="{c}/xp/monsters">Monster XP</a><a class="btn" href="{c}/activity">Activity</a></div></div>
  <div class="roster-group"><span class="roster-when">Settings</span><div class="campaign-actions"><a class="btn" href="{c}/rules">Rules and content</a><a class="btn" href={c}>Refresh roster</a></div></div>
{/snippet}

{#snippet moments()}
  {@const c = `/campaigns/${campaign.id}`}
  {#if pendingXp}<p class="campaign-notice roster-pending" data-pending-xp><strong class="num">{pendingXp.toLocaleString()} XP</strong> of treasure and monsters not yet home. <a href="{c}/town">Back in town</a></p>{/if}
  {#if referee}
    <!-- Wide screens show the groups; phones fold them behind one menu (CSS
         only, so nothing jumps after the server-rendered page loads). -->
    <nav aria-label="Campaign pages" class="roster-groups roster-wide">{@render groups(c)}</nav>
    <details class="roster-moments roster-narrow">
      <summary class="btn">Campaign menu</summary>
      <nav aria-label="Campaign pages (menu)" class="roster-groups">{@render groups(c)}</nav>
    </details>
  {:else}
    <nav aria-label="Campaign pages" class="roster-groups roster-player"><div class="roster-group"><div class="campaign-actions"><a class="btn" href={c}>Refresh roster</a><a class="btn" href="{c}/activity">Activity</a><a class="btn" href="{c}/rolls">Rolls</a><a class="btn" href="{c}/rules">Rules and content</a>{#if active}<a class="btn" href="{c}/retainers">Retainers for hire{#if data.retainers_for_hire}{' '}({data.retainers_for_hire}){/if}</a>{/if}</div></div></nav>
  {/if}
{/snippet}

<Shell title="{campaign.name}">
  <header class="campaign-heading"><h1>{#if campaign.is_referee && campaign.status === 'active'}<InlineEdit action="/campaigns/{campaign.id}/name" name="name" value={campaign.name} label="Campaign name" extra={{ csrf }} />{:else}{campaign.name}{/if}</h1></header>
  {@render moments()}
  {#if campaign.status === 'archived'}<p class="campaign-notice">Archived. Characters have been detached; the activity ledger remains available.</p>{/if}
  <section class="group"><div class="bar">Party roster<span class="meta">{data.assignments.length} characters</span></div><div class="gbody">
    {#if data.assignments.length}
      <div class="campaign-table-wrap"><table class="campaign-roster"><thead><tr><th>Character</th><th>Player</th><th>Health</th><th>Sharing &amp; membership</th></tr></thead><tbody>
        {#each data.assignments as row (row.id)}
          <tr><td>{#if row.can_view}<a href="/campaigns/{campaign.id}/characters/{row.id}">{row.name}</a>{:else}<strong>{row.name}</strong>{/if}</td><td>{row.display_name}</td><td>
            {#if row.can_view}<strong class="campaign-hp">{row.hp} / {row.max_hp}</strong>{#if row.subduing && row.subdual} <span class="campaign-meta">{row.subdual} subdual{#if row.death_state === 'alive' && row.subdual >= row.hp}{' · Subdued'}{/if}</span>{/if}{#if row.death_state && row.death_state !== 'alive'} <span class="campaign-meta">{({dying: 'Dying', dead: 'Dead', dead_final: 'Dead (final)'})[row.death_state]}</span>{/if}{:else}<span class="campaign-meta">Private</span>{/if}
            {#if row.can_manage}<form method="post" action="/campaigns/{campaign.id}/characters/{row.id}/hp" class="campaign-inline" data-reset><Token {csrf} /><input type="hidden" name="revision" value={row.revision}><input type="hidden" name="operation_id" value={row.operation_id}><label>HP<input type="number" name="amount" min="0" value="1" required aria-label="HP amount for {row.name}"></label><label>Action<select name="action"><option value="damage">Damage</option>{#if row.subduing}<option value="damage_subdual">Subdual damage</option>{/if}<option value="heal">Heal</option><option value="heal_magic">Magical heal</option><option value="set">Set HP</option>{#if row.subduing && row.subdual}<option value="clear_subdual">Clear subdual</option>{/if}{#if row.can_undo_death}<option value="undo_death">Undo death</option>{/if}</select></label><button class="btn">Apply</button></form>{/if}
          </td><td>{#if row.is_owner}<form method="post" action="/campaigns/{campaign.id}/characters/{row.id}/sharing" class="campaign-inline"><Token {csrf} /><input type="hidden" name="shared" value={row.peer_shared ? '0' : '1'}><button class="btn">{row.peer_shared ? 'Stop sharing with players' : 'Share with players'}</button></form>{:else}<span class="campaign-meta">{row.peer_shared ? 'Shared with players' : 'Owner and referee only'}</span>{/if}
            {#if hasOverrides(row)}<span class="tag">Grandfathered choices</span>{/if}
            {#if row.is_owner || campaign.is_referee}<a class="btn danger campaign-inline" href="/campaigns/{campaign.id}/characters/{row.id}/withdraw">{row.is_owner ? 'Review character withdrawal' : 'Review character removal'}</a>{/if}</td></tr>
        {/each}
      </tbody></table></div>
    {:else}<p>No characters assigned.{#if campaign.status === 'active'} Members can add their own characters below.{/if}</p>{/if}
  </div></section>
  {#if stash}
    <section class="group" id="party-stash"><div class="bar">Party stash<span class="meta">{stash.entries.length} {stash.entries.length === 1 ? 'thing' : 'things'}</span></div><div class="gbody">
      {#if stash.entries.length}
        <ul class="campaign-list">
          {#each stash.entries as e (`${e.category}:${e.instance_id}`)}
            <li><span>{stashLabel(e)}{#if e.inside} <span class="campaign-meta">in the {e.inside}</span>{/if}{#if e.unidentified} <span class="tag">Unidentified</span>{/if}{#if e.disguise} <span class="campaign-meta">players see “{e.disguise}”</span>{/if}</span>
              {#if stash.is_referee && e.unidentified}<form method="post" action="/campaigns/{campaign.id}/party-stash/identify"><Token {csrf} /><input type="hidden" name="instance_id" value={e.instance_id}><input type="hidden" name="stash_revision" value={stash.revision}><button class="btn">Identify</button></form>{/if}</li>
          {/each}
        </ul>
      {:else}<p>Empty. Party members put things in from their character sheet: <i>Move to… Party stash</i>.</p>{/if}
      {#if stash.log.length}
        <h2>Recent</h2>
        <ul class="campaign-list">{#each stash.log as entry, i (i)}<li><span><strong>{entry.actor}</strong> {entry.summary}</span><span class="campaign-meta">{campaignTime(entry.created_at)}</span></li>{/each}</ul>
      {/if}
    </div></section>
  {/if}
  {#if campaign.status === 'active'}
    <div class="campaign-columns">
      <section class="group"><div class="bar">Create for this campaign</div><div class="gbody"><form method="post" action="/campaigns/{campaign.id}/characters/new" class="campaign-form"><Token {csrf} />
        <p>Build a new character using the GM's current rules and available content. Existing or imported characters cannot be added.</p>
        <p class="campaign-meta">The character joins automatically on completion, private to you and the GM until you enable player sharing.</p><button class="btn dark">Create a character for this campaign</button></form></div></section>
      <section class="group"><div class="bar">Members</div><div class="gbody"><ul class="campaign-list">{#each data.members as member (member.id)}<li><span>{member.display_name}{#if member.is_referee} <span class="tag">Referee</span>{/if}</span>{#if campaign.is_referee && !member.is_referee}<form method="post" action="/campaigns/{campaign.id}/members/{member.id}/remove"><Token {csrf} /><button class="btn danger">Remove</button></form>{/if}</li>{/each}</ul>
        {#if campaign.is_referee}<form method="post" action="/campaigns/{campaign.id}/invitations"><Token {csrf} /><button class="btn dark">Create invitation</button></form>{:else}<p class="campaign-meta">Leaving withdraws all your characters and ends campaign access. Your award receipts remain available.</p><a class="btn danger" href="/campaigns/{campaign.id}/leave">Review leaving campaign</a>{/if}</div></section>
    </div>
    {#if campaign.is_referee}
      <section class="group"><div class="bar">Join requests</div><div class="gbody">{#if data.closed_to_joins}<p class="campaign-meta">{data.closed_to_joins}</p>{/if}<ul class="campaign-list">
        {#each data.join_requests.filter((e) => e.status === 'pending') as entry (entry.id)}<li><span>{entry.display_name}</span><div class="campaign-actions">{#each data.closed_to_joins ? ['decline'] : ['approve', 'decline'] as decision (decision)}<form method="post" action="/campaigns/{campaign.id}/requests/{entry.id}/{decision}"><Token {csrf} /><button class="btn">{decision === 'approve' ? 'Approve' : 'Decline'}</button></form>{/each}</div></li>
        {:else}<li>No pending requests.</li>{/each}
      </ul></div></section>
      <details class="group"><summary class="bar">Campaign settings</summary><div class="gbody">
        <h2>Invitations</h2><ul class="campaign-list">{#each data.invitations.filter((e) => !e.revoked) as entry (entry.id)}<li><span>Expires {campaignTime(entry.expires_at)}</span><form method="post" action="/campaigns/{campaign.id}/invitations/{entry.id}/revoke"><Token {csrf} /><button class="btn">Revoke</button></form></li>{:else}<li>No active invitations.</li>{/each}</ul>
        <h2>Hand over referee role</h2><p>The nominated member has seven days to accept. You remain referee until then.</p><form method="post" action="/campaigns/{campaign.id}/nominations" class="campaign-inline"><Token {csrf} /><label>New referee<select name="member_id" required>{#each data.members.filter((m) => !m.is_referee) as member (member.id)}<option value={member.id}>{member.display_name}</option>{/each}</select></label><button class="btn">Nominate</button></form>
        <h2>Archive campaign</h2><p>Archiving detaches every character, revokes invitations, and closes the ledger to new actions. This release has no reopen action.</p><form method="post" action="/campaigns/{campaign.id}/archive"><Token {csrf} /><button class="btn danger">Archive campaign</button></form>
      </div></details>
    {/if}
    {#each data.nominations.filter((e) => e.status === 'pending') as entry (entry.id)}<section class="group"><div class="bar">Referee handover</div><div class="gbody"><p>{entry.display_name} is nominated. Expires {campaignTime(entry.expires_at)}.</p><div class="campaign-actions">{#if entry.can_respond}{#each ['accept', 'decline'] as decision (decision)}<form method="post" action="/campaigns/{campaign.id}/nominations/{entry.id}/{decision}"><Token {csrf} /><button class="btn">{decision === 'accept' ? 'Accept' : 'Decline'} nomination</button></form>{/each}{/if}{#if campaign.is_referee}<form method="post" action="/campaigns/{campaign.id}/nominations/{entry.id}/cancel"><Token {csrf} /><button class="btn">Cancel nomination</button></form>{/if}</div></div></section>{/each}
  {/if}
</Shell>

<style>
  .roster-groups{display:grid;gap:8px}
  .roster-wide,.roster-player{margin:-6px 0 18px}
  .roster-narrow{display:none;margin:-6px 0 18px}
  .roster-narrow > summary{display:inline-flex;list-style:none;cursor:pointer}
  .roster-narrow > summary::-webkit-details-marker{display:none}
  .roster-narrow[open] > summary{margin-bottom:8px}
  .roster-group{display:grid;grid-template-columns:7.5em 1fr;align-items:center;gap:10px}
  .roster-player .roster-group{grid-template-columns:1fr}
  .roster-when{font-family:var(--cap);font-size:13px;letter-spacing:.06em;text-transform:uppercase;color:var(--mute)}
  .roster-pending{margin:0 0 12px}
  @media (max-width: 760px){
    .roster-wide{display:none}
    .roster-narrow{display:block}
    .roster-group{grid-template-columns:1fr;gap:4px}
    .roster-group .campaign-actions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
    .roster-group .btn{white-space:normal}
  }
</style>
