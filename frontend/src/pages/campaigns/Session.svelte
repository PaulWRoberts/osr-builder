<script>
  // The referee's session hub (spec 2026-12-14-session-xp-flow). No session
  // running: start one, continuing the open adventure or a new named one.
  // A session running: who came (attendance, one Save), the campaign's
  // encounters by status, the XP tally waiting for Back in town and the
  // adventure's timeline (rows are characters with their retainers, columns
  // the adventure's hauls; tapping a pending cell cycles in → back → died → -).
  // Pending XP is referee-only: nothing here reaches a player.
  import { untrack } from 'svelte';
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  let { data } = $props();
  const campaign = $derived(data.campaign);
  const csrf = $derived(data.csrf);
  const session = $derived(data.session);
  const adventure = $derived(data.adventure);
  const openAdventure = $derived(adventure && adventure.status === 'open' ? adventure : null);
  const base = $derived(`/campaigns/${data.campaign.id}`);
  const xp = (n) => `${(n ?? 0).toLocaleString()} XP`;

  const STATES = { present: 'Present', pc_along: 'Player away, PC along', away: 'Not on this adventure' };
  const DEATH = { dying: 'Dying', dead: 'Dead', dead_final: 'Dead (final)' };
  const people = (rows) => rows.flatMap((r) => [r, ...(r.retainers ?? [])]);
  // Who shares tonight: attending, alive and earning XP (the server decides at Back in town).
  const sharing = $derived(people(data.roster ?? []).filter((p) => p.earns_xp !== false && p.alive
    && (p.attendance === 'present' || p.attendance === 'pc_along')).length);
  const pending = $derived(data.pending ?? { monster_xp: 0, treasure_xp: 0, magic_xp: 0, total: 0, hauls: 0 });

  const GROUPS = [
    { status: 'running', label: 'Running' },
    { status: 'planned', label: 'Planned' },
    { status: 'ended', label: 'Ended' },
  ];
  const OUTCOME = { defeated: 'defeated', partial: 'partial XP', none: 'no XP' };
  const byStatus = (status) => (data.encounters ?? []).filter((e) => e.status === status);

  const timeline = $derived(data.timeline);
  const CELL = { in: 'In', back: 'Back', died: 'Died', '-': '–' };
  const CELL_WORD = { in: 'in the fight', back: 'held back', died: 'died', '-': 'not there' };
  const NEXT = { in: 'back', back: 'died', died: '-', '-': 'in' };
  const timelineRows = $derived((timeline?.rows ?? []).flatMap((r) => [r, ...(r.retainers ?? [])
    .filter((x) => x.earns_xp !== false)]));
  let newAdventure = $state(untrack(() => (data.adventure?.status === 'open' ? 'continue' : 'new')));
</script>

{#snippet cell(row, haul, state)}
  {#if haul.status === 'pending'}
    <form method="post" action="{base}/session/timeline" class="sess-cellform"><Token {csrf} />
      <input type="hidden" name="haul_id" value={haul.id}><input type="hidden" name="key" value={row.key}>
      <input type="hidden" name="state" value={NEXT[state]}>
      <button class="sess-cell sess-{state === '-' ? 'none' : state}" aria-label="{row.name} at {haul.name}: {CELL_WORD[state]}. Change to {CELL_WORD[NEXT[state]]}">{CELL[state]}</button>
    </form>
  {:else}<span class="sess-cell sess-{state === '-' ? 'none' : state} sess-fixed" title="Awarded">{CELL[state]}</span>{/if}
{/snippet}

<Shell title="{session ? session.label : 'Session'} — {campaign.name}">
  <header class="campaign-heading">
    <h1>{session ? [session.label, adventure?.name].filter(Boolean).join(' · ') : 'Play a session'}</h1>
    <p>{campaign.name} · {#if session}Who came, the fights and finds of the night, and the XP waiting until the party is back in town.{:else}No session is running. Start one to keep attendance, fights and finds together until the party gets home.{/if}</p>
    <div class="campaign-actions">
      {#if session}
        <a class="btn dark" href="{base}/town">Back in town</a>
        <form method="post" action="{base}/session/end"><Token {csrf} /><input type="hidden" name="session_id" value={session.id}><button class="btn">End session</button></form>
      {/if}
      <a class="btn" href="{base}">Back to roster</a>
    </div>
  </header>

  {#if !session}
    <div class="campaign-columns">
      <section class="group"><div class="bar">Start session</div><div class="gbody">
        <form method="post" action="{base}/session/start" class="campaign-form"><Token {csrf} />
          <fieldset class="sess-choice"><legend class="campaign-meta">Adventure</legend>
            {#if openAdventure}<label class="campaign-check"><input type="radio" name="adventure" value="continue" bind:group={newAdventure}>Continue {openAdventure.name} <span class="campaign-meta">{openAdventure.sessions.length} {openAdventure.sessions.length === 1 ? 'session' : 'sessions'} so far</span></label>{/if}
            <label class="campaign-check"><input type="radio" name="adventure" value="new" bind:group={newAdventure}>A new adventure</label>
          </fieldset>
          {#if newAdventure === 'new'}<label>Adventure name<input name="adventure_name" maxlength="120" placeholder="The Goblin Warren"></label>{/if}
          {#if openAdventure && newAdventure === 'new'}<p class="campaign-meta">{openAdventure.name} closes unpaid: bring its XP home first with Back in town.</p>{/if}
          <button class="btn dark">Start session</button>
        </form>
      </div></section>
      <section class="group"><div class="bar">Recent adventures</div><div class="gbody">
        {#if data.adventures?.length}<ul class="campaign-list">{#each data.adventures as a (a.id)}
          <li><span><strong>{a.name}</strong> <span class="tag">{a.status === 'open' ? 'Open' : 'Closed'}</span>
            <span class="campaign-meta campaign-item-detail">{a.sessions.join(', ') || 'No sessions yet'}</span></span>
            {#if a.closed_operation_id}<a class="btn" href="/campaigns/receipts/{a.closed_operation_id}">Receipt</a>{/if}</li>{/each}</ul>
        {:else}<p>No adventures yet.</p>{/if}
      </div></section>
    </div>
  {:else}
    <div class="campaign-columns">
      <section class="group" data-attendance><div class="bar">Tonight's party<span class="meta">{sharing} sharing XP</span></div><div class="gbody">
        <form method="post" action="{base}/session/attendance" class="sess-attendance"><Token {csrf} /><input type="hidden" name="session_id" value={session.id}>
          <ul class="sess-people">
            {#each people(data.roster ?? []) as p (p.key)}
              <li class:sess-retainer={p.kind === 'retainer'}>
                <span class="sess-name"><strong>{p.name}</strong>
                  <span class="campaign-meta">{p.kind === 'retainer' ? 'retainer' : p.player}{#if p.death_state && p.death_state !== 'alive'}{' '}· <span class="sess-dead">{DEATH[p.death_state] ?? p.death_state}</span>{/if}{#if p.earns_xp === false}{' '}· no XP{/if}</span></span>
                <select name="att_{p.key}" aria-label="{p.name} attendance" value={p.attendance ?? 'away'}>
                  {#each data.attendance_states as s (s)}<option value={s}>{STATES[s] ?? s}</option>{/each}
                </select>
              </li>
            {:else}<li>No characters are assigned yet.</li>{/each}
          </ul>
          <button class="btn">Save attendance</button>
        </form>
      </div></section>
      <section class="group" data-session-encounters><div class="bar">Encounters</div><div class="gbody">
        {#each GROUPS as g (g.status)}
          {@const list = byStatus(g.status)}
          {#if list.length}
            <ul class="campaign-list" aria-label="{g.label} encounters">
              {#each list as e (e.id)}
                <li data-encounter={e.id}><span><strong>{e.name}</strong> <span class="tag">{g.label}</span>
                  <span class="campaign-meta campaign-item-detail">{e.monsters} {e.monsters === 1 ? 'monster' : 'monsters'}{#if e.status !== 'ended' && e.monsters}{' '}· {e.standing} standing{/if}{#if e.status === 'ended' && e.outcome?.outcome}{' '}· {OUTCOME[e.outcome.outcome] ?? e.outcome.outcome}{#if e.outcome.outcome === 'partial'}{' '}({e.outcome.partial_pct}%){/if}{#if e.outcome.haul_id}{' '}· on the tally{:else if e.outcome.operation_id}{' '}· awarded at once{/if}{/if}</span></span>
                  <a class="btn" href="{base}/encounters/{e.id}" aria-label="Open {e.name}">Open</a></li>
              {/each}
            </ul>
          {/if}
        {/each}
        {#if !data.encounters?.length}<p>No encounters yet.</p>{/if}
        <a class="btn" href="{base}/encounters">+ New encounter</a>
      </div></section>
    </div>
  {/if}

  <section class="group" data-tally><div class="bar">Tally<span class="meta">lands in town</span></div><div class="gbody">
    <dl class="sess-tally">
      <div><dt>Monster XP</dt><dd class="num">{xp(pending.monster_xp)}</dd></div>
      <div><dt>Treasure XP</dt><dd class="num">{xp(pending.treasure_xp + pending.magic_xp)}</dd></div>
      <div><dt>Total</dt><dd class="num"><strong>{xp(pending.total)}</strong></dd></div>
      {#if session && sharing}<div><dt>Each</dt><dd class="num">~{Math.floor(pending.total / sharing).toLocaleString()} <span class="campaign-meta">for {sharing} after the split</span></dd></div>{/if}
    </dl>
    <p class="campaign-meta">{pending.hauls} {pending.hauls === 1 ? 'haul' : 'hauls'} not yet home. Characters gain this XP only when the party is back in town. <a href="{base}/xp/treasure">Treasure XP</a> · <a href="{base}/xp/treasure/new">Record treasure</a></p>
  </div></section>

  {#if timeline?.hauls?.length}
    <section class="group" data-timeline><div class="bar">Party timeline{#if adventure}<span class="meta">{adventure.name}</span>{/if}</div><div class="gbody">
      <div class="campaign-table-wrap"><table class="sess-timeline">
        <thead><tr><th>Character</th>{#each timeline.hauls as h (h.id)}<th><span class="sess-haul">{h.name}</span><span class="campaign-meta num">{xp(h.total)}{#if h.status !== 'pending'}{' '}· awarded{/if}</span></th>{/each}</tr></thead>
        <tbody>
          {#each timelineRows as row (row.key)}
            <tr class:sess-retainer={row.kind === 'retainer'}><th scope="row">{row.name}{#if row.kind === 'retainer'}{' '}<span class="campaign-meta">(ret.)</span>{/if}</th>
              {#each timeline.hauls as h, i (h.id)}<td>{@render cell(row, h, row.cells[i])}</td>{/each}</tr>
          {/each}
        </tbody>
      </table></div>
      <p class="campaign-meta">Tap a cell to change it: in, held back, died, not there. By the book, only who made it home matters; per fight, every cell counts.</p>
    </div></section>
  {/if}
</Shell>

<style>
  .sess-choice{border:0;padding:0;margin:0;display:grid;gap:6px}
  .sess-people{list-style:none;margin:0 0 var(--gap);padding:0}
  .sess-people li{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:6px 12px;padding:6px 0;border-bottom:1.5px solid var(--rule)}
  .sess-people li.sess-retainer{padding-left:22px}
  .sess-name{display:flex;flex-direction:column}
  .sess-dead{color:var(--rubric-dk);font-family:var(--sc)}
  .sess-people select{max-width:100%}
  .sess-tally{display:flex;flex-wrap:wrap;gap:8px 28px;margin:0 0 6px}
  .sess-tally dt{font-family:var(--cap);font-size:13px;color:var(--mute)}
  .sess-tally dd{margin:0;font-size:20px}
  .sess-timeline{width:auto;min-width:50%}
  .sess-timeline th, .sess-timeline td{text-align:center;white-space:nowrap}
  .sess-timeline th[scope=row], .sess-timeline thead th:first-child{text-align:left}
  .sess-timeline tr.sess-retainer th[scope=row]{padding-left:22px}
  .sess-haul{display:block;font-family:var(--sc)}
  .sess-cellform{margin:0}
  .sess-cell{display:inline-block;min-width:4.2em;min-height:32px;padding:2px 6px;font-family:var(--sc);font-size:14px;
    border:1.5px solid var(--ink);background:rgba(255,250,230,.35);color:var(--ink);cursor:pointer}
  .sess-cell.sess-back{border-style:dashed;color:var(--mute)}
  .sess-cell.sess-died{border-color:var(--rubric-dk);color:var(--rubric-dk)}
  .sess-cell.sess-none{border-color:var(--rule);color:var(--mute)}
  .sess-fixed{cursor:default;opacity:.75}
  @media (pointer: coarse), (max-width: 600px){ .sess-cell{min-height:44px} }
</style>
