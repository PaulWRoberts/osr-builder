<script>
  // One encounter (referee only). Add monsters from the catalogue (grouped by
  // source book) or by name and Hit Dice; each monster keeps its own hit
  // points. Attack, damage, save, morale and hit point rolls, and the
  // encounter's surprise, initiative and reaction (EncounterRolls), are made
  // by the server, thrown as dice and kept on the encounter's log. The party
  // joins from the campaign (EncounterParty) and everyone shares one turn
  // order (EncounterTracker).
  //
  // Two modes, kept in the URL (?mode=prep|run, carried back through each
  // POST's 303 by encounter_routes `_back`): Prep (the default before combat)
  // builds the encounter; Run (the default once a round is under way) hides
  // the add-monster panels and the rename/delete form, and puts the monsters
  // right after the turn order, then the party, the rolls and the log. On a
  // phone Run is one column under a sticky bar with the round, whose turn it
  // is and Next turn. Defeated monsters fold into one "Defeated (n)" line.
  // Hit points change through one quick field ("-6", "+3", "=10"); ticked
  // monsters take one change together (POST …/monsters/hp).
  import { SvelteSet } from 'svelte/reactivity';
  import { hpPercent, hpState } from '../../lib/encounter.js';
  import EncounterParty from '../../components/EncounterParty.svelte';
  import EncounterTracker from '../../components/EncounterTracker.svelte';
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import EncounterRolls from '../../components/EncounterRolls.svelte';
  import Overlay from '../../components/Overlay.svelte';
  let { data } = $props();
  const campaign = $derived(data.campaign);
  const encounter = $derived(data.encounter);
  const csrf = $derived(data.csrf);
  const base = $derived(`/campaigns/${data.campaign.id}/encounters/${data.encounter.id}`);

  const signed = (n) => (n >= 0 ? `+${n}` : `${n}`);
  // The campaign's AC system: ascending campaigns (Dolmenwood, OSE's option)
  // type and read ACs ascending; monsters are stored descending, as printed.
  const ascending = $derived(!!data.encounter.ascending);
  const acSystem = $derived(ascending ? 'ascending' : 'descending');
  const acText = (ac, aac) => (ac === null || ac === undefined ? '—' : ascending ? `${aac}` : `${ac} [${aac}]`);

  // ── the catalogue picker ──
  let source = $state('');
  let query = $state('');
  let pickedId = $state('');
  let variant = $state(0);
  const SHOWN = 80;
  const everything = $derived(data.catalogue.flatMap((g) => g.monsters.map((m) => ({ ...m, sourceName: g.name, source: g.source }))));
  const matches = $derived.by(() => {
    const q = query.trim().toLowerCase();
    return everything.filter((m) => (!source || m.source === source) && (!q || m.name.toLowerCase().includes(q)
      || (m.family || '').toLowerCase().includes(q)));
  });
  const picked = $derived(everything.find((m) => m.id === pickedId) ?? null);
  const pick = (m) => { pickedId = m.id; variant = 0; };

  // Attacks may be rolled against a target AC (in the campaign's system); blank shows the AC hit.
  let targetAc = $state('');
  // Who sees a monster roll on the campaign's Rolls page (it is always on this log).
  const SHOW = [
    { id: 'referee', label: 'Only me (on the Rolls page)' },
    { id: 'public', label: 'Everyone (on the Rolls page, live)' },
    { id: 'self', label: 'Nobody else (this log only)' },
  ];
  let visibility = $state('referee');
  // Prep or Run: the URL's choice, else Run once combat has started.
  const fighting = $derived((encounter.round ?? 0) > 0);
  const run = $derived((data.mode ?? (fighting ? 'run' : 'prep')) === 'run');
  const current = $derived((encounter.order ?? []).find((c) => c.id === encounter.turn) ?? null);
  // Defeated monsters fold into one line, shown on demand.
  let showDefeated = $state(false);
  const living = $derived(encounter.monsters.filter((m) => !m.defeated));
  const fallen = $derived(encounter.monsters.filter((m) => m.defeated));
  // Ticked monsters for one hit point change together.
  const ticked = new SvelteSet();
  const tickedLiving = $derived(living.filter((m) => ticked.has(m.mid)));
  const tick = (mid, on) => (on ? ticked.add(mid) : ticked.delete(mid));
  const kinds = $derived.by(() => {
    const groups = new Map();
    for (const m of living) {
      const key = m.base || m.label;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(m.mid);
    }
    return [...groups].filter(([, mids]) => mids.length > 1).map(([name, mids]) => ({ name, mids }));
  });
  const tickAll = (mids) => {
    const all = mids.every((mid) => ticked.has(mid));
    for (const mid of mids) tick(mid, !all);
  };
  const attackLabel = (a) => `${a.count_text ? `${a.count_text} × ` : a.count > 1 ? `${a.count} × ` : ''}${a.name}`;
  // Morale (aose/engine/morale.py): a situational modifier for the next checks,
  // and one check for each group of standing monsters of a kind that still
  // checks (not fled, not fighting to the death).
  let moraleMod = $state(0);
  const MODS = [-2, -1, 0, 1, 2];     // the book's situational adjustments (PB p242)
  const hasMorale = (m) => m.morale !== null && m.morale !== undefined;
  const checks = (m) => !m.defeated && !m.morale_broken && !m.fights_to_death;
  const moraleGroups = $derived.by(() => {
    const groups = new Map();
    for (const m of encounter.monsters) {
      if (!checks(m)) continue;
      const key = m.base || m.label;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(m);
    }
    return [...groups].filter(([, ms]) => ms.length > 1).map(([name, ms]) => ({ name, monsters: ms, scored: ms.every(hasMorale) }));
  });
  // End fight (aose/campaigns/sessions.py): the outcome, who was in it (the
  // encounter's characters and XP-earning retainers ticked, the downed too:
  // dying in a fight still counts as being in it; unticked = held back) and,
  // by the campaign's Monster XP timing, a haul on the adventure tally or an
  // award at once. Ended: "Ended · <outcome>" and Reopen.
  const fight = $derived(data.fight ?? null);
  const ended = $derived(encounter.status === 'ended');
  let outcome = $state('defeated');
  let partialPct = $state(50);
  // Re-derived when the party changes (nothing reloads); ticking overrides it.
  let inFight = $derived((data.fight?.participants ?? []).filter((p) => p.ticked).map((p) => p.key));
  const pctNow = $derived(outcome === 'partial' ? Math.min(100, Math.max(1, Math.floor(Number(partialPct) || 0))) : outcome === 'none' ? 0 : 100);
  const fightXp = $derived(fight?.xp == null ? null : Math.floor((fight.xp * pctNow) / 100));
  const immediate = $derived(fight?.timing === 'immediate');
  const OUTCOMES = { defeated: 'defeated', partial: 'partial XP', none: 'no XP' };
  const endedText = $derived(ended ? `Ended · ${OUTCOMES[encounter.outcome?.outcome] ?? 'over'}${encounter.outcome?.outcome === 'partial' ? ` (${encounter.outcome.partial_pct}%)` : ''}` : '');
  const confirmDelete = (event) => {
    if (!confirm(`Delete ${encounter.name}? Its monsters and log are lost. This cannot be undone.`)) event.preventDefault();
  };
</script>

{#snippet roll(m, label, fields, aria, cls = '')}
  <form method="post" action="{base}/monsters/{m.mid}/roll" class="enc-roll"><Token {csrf} />
    {#each Object.entries(fields) as [k, v] (k)}<input type="hidden" name={k} value={v}>{/each}
    {#if fields.kind === 'attack'}<input type="hidden" name="target_ac" value={targetAc}>{/if}
    <input type="hidden" name="visibility" value={visibility}>
    <button class="btn {cls}" aria-label={aria}>{label}</button>
  </form>
{/snippet}

{#snippet monsterCard(m)}
    {@const block = m.monster_id ? encounter.blocks[m.monster_id] : null}
    {@const state = hpState(m.hp, m.hp_max, { fled: m.morale_broken })}
    <article class="enc-monster hp-{state}" class:down={m.defeated} data-monster={m.mid} aria-label={m.label}>
      <header>
        <h3>{m.label}{#if m.defeated}{' '}<span class="enc-down">defeated</span>{:else if m.morale_broken}{' '}<span class="enc-down">fled or surrendered</span>{:else if m.fights_to_death}{' '}<span class="enc-down enc-fierce">fights to the death</span>{:else if m.morale_passes}{' '}<span class="campaign-meta">passed {m.morale_passes} morale</span>{/if}</h3>
        {#if !m.defeated}<label class="campaign-check enc-tick"><input type="checkbox" checked={ticked.has(m.mid)} onchange={(e) => tick(m.mid, e.currentTarget.checked)} aria-label="Tick {m.label}">{' '}Tick</label>{/if}
        <span class="campaign-meta">HD {m.hd} · AC {acText(m.ac, m.aac)}{#if m.thac0 !== null && m.thac0 !== undefined}{' · '}{#if ascending}Attack {signed(m.attack_bonus)}{:else}THAC0 {m.thac0} [{signed(m.attack_bonus)}]{/if}{/if}{#if m.morale !== null && m.morale !== undefined}{' · '}ML {m.morale}{/if}</span>
      </header>
      <div class="enc-hp">
        <span class="enc-hpnum"><span class="campaign-hp" data-hp>{m.hp}</span><span class="campaign-meta">{' '}/ {m.hp_max} hp</span></span>
        <form method="post" action="{base}/monsters/{m.mid}/hp" class="enc-quickhp" data-reset><Token {csrf} />
          <input type="text" name="change" required maxlength="12" autocomplete="off" aria-label="{m.label} hit points change" placeholder="-6, +3, =10">
          <button class="btn" aria-label="Apply hit points to {m.label}">Apply</button>
        </form>
        <span class="enc-hpbar hp-{state}" aria-hidden="true"><span style="width:{hpPercent(m.hp, m.hp_max)}%"></span></span>
      </div>
      {#if m.attacks.length}
        <div class="enc-attacks">
          {#each m.attacks as routine, r (r)}
            {#if r > 0}<span class="enc-or">or</span>{/if}
            <div class="enc-routine">
              {#each routine as a, i (i)}
                <div class="enc-attack"><span>{attackLabel(a)}{#if a.damage}{` (${a.damage})`}{/if}{#if a.effect}{' '}<em>{a.effect}</em>{/if}</span>
                  {#if m.thac0 !== null && m.thac0 !== undefined}{@render roll(m, 'Hit', { kind: 'attack', routine: r, attack: i }, `${m.label} ${a.name} attack roll`)}{/if}
                  {#if a.damage}{@render roll(m, 'Dmg', { kind: 'damage', routine: r, attack: i }, `${m.label} ${a.name} damage roll`)}{/if}
                </div>
              {/each}
            </div>
          {/each}
        </div>
      {/if}
      <div class="enc-saves">
        {#if m.saves}{#each data.saves as s (s.key)}{#if m.saves[s.key] !== undefined}{@render roll(m, `${s.short} ${m.saves[s.key]}`, { kind: 'save', save: s.key }, `${m.label} save versus ${s.label}`)}{/if}{/each}{/if}
        {#if m.morale_broken}
          <form method="post" action="{base}/monsters/{m.mid}/rally" class="enc-roll"><Token {csrf} /><button class="btn" aria-label="Rally {m.label}">Rally</button></form>
        {:else if !m.defeated}
          <form method="post" action="{base}/monsters/{m.mid}/roll" class="enc-roll enc-inline"><Token {csrf} />
            <input type="hidden" name="kind" value="morale">
            <input type="hidden" name="modifier" value={moraleMod}>
            <input type="hidden" name="visibility" value={visibility}>
            {#if !hasMorale(m)}<input type="number" name="score" min="2" max="12" required placeholder="ML" aria-label="{m.label} morale score" class="enc-ml">{/if}
            <button class="btn" aria-label="{m.label} morale check">Morale</button>
          </form>
        {/if}
        {#if !run}{@render roll(m, `Re-roll hp (${m.hp_dice})`, { kind: 'hp' }, `Re-roll ${m.label} hit points`)}{/if}
      </div>
      {#if block}
        <details class="enc-block"><summary>Stat block · {block.source_name}{#if block.page}, {block.page}{/if}</summary>
          {#if block.description}<p>{block.description}</p>{/if}
          <p class="enc-statline"><strong>AC</strong> {block.ac_text ?? acText(m.ac, m.aac)} <strong>HD</strong> {block.hd_text ?? m.hd} <strong>Att</strong> {block.attacks_text} <strong>MV</strong> {block.movement} <strong>SV</strong> {block.saves_text ?? `${data.saves.map((s) => `${s.short}${m.saves?.[s.key] ?? '—'}`).join(' ')} (${block.save_as})`} <strong>ML</strong> {block.morale_text ?? block.morale ?? '—'} <strong>AL</strong> {block.alignment} <strong>XP</strong> {block.xp_text ?? block.xp.toLocaleString()} <strong>NA</strong> {block.number_appearing || '—'} <strong>TT</strong> {block.treasure_type || '—'}</p>
          {#each block.abilities as ab (ab.name)}<p><strong>{ab.name}:</strong> {ab.text}</p>{/each}
        </details>
      {/if}
      {#if !run}<form method="post" action="{base}/monsters/{m.mid}/remove" class="enc-remove"><Token {csrf} /><button class="btn danger" aria-label="Remove {m.label}">Remove</button></form>{/if}
    </article>
{/snippet}

{#snippet monstersSection()}
  <section class="group" data-monsters><div class="bar">Monsters<span class="meta">{encounter.standing} standing</span></div><div class="gbody">
    {#if encounter.monsters.length}
    <div class="enc-inline enc-toolbar enc-opts">
      <label>Morale modifier<select bind:value={moraleMod} aria-label="Morale modifier">{#each MODS as n (n)}<option value={n}>{n === 0 ? '±0' : signed(n)}</option>{/each}</select></label>
      {#if run}{@render rollOptions()}{/if}
    </div>
    {#if living.length}
      <div class="enc-multi" data-multi-hp>
        <div class="enc-inline">
          <span class="campaign-meta">{tickedLiving.length} ticked</span>
          {#each kinds as k (k.name)}<button type="button" class="btn" onclick={() => tickAll(k.mids)} aria-label="Tick all {k.name}">All {k.name} ({k.mids.length})</button>{/each}
          {#if ticked.size}<button type="button" class="btn" onclick={() => ticked.clear()}>Clear ticks</button>{/if}
        </div>
        <form method="post" action="{base}/monsters/hp" class="enc-quickhp" data-reset><Token {csrf} />
          {#each tickedLiving as m (m.mid)}<input type="hidden" name="mid" value={m.mid}>{/each}
          <input type="text" name="change" required maxlength="12" autocomplete="off" aria-label="Hit points change for ticked monsters" placeholder="-6, +3, =10">
          <button class="btn dark" disabled={!tickedLiving.length}>Apply to ticked</button>
        </form>
      </div>
    {/if}
    {#if moraleGroups.length}
      <div class="enc-inline enc-toolbar" data-morale-groups>
        <span class="campaign-meta">Group morale (one roll, the lowest score):</span>
        {#each moraleGroups as g (g.name)}
          <form method="post" action="{base}/morale" class="enc-inline"><Token {csrf} />
            {#each g.monsters as m (m.mid)}<input type="hidden" name="mid" value={m.mid}>{/each}
            <input type="hidden" name="modifier" value={moraleMod}>
            <input type="hidden" name="visibility" value={visibility}>
            {#if !g.scored}<input type="number" name="score" min="2" max="12" required placeholder="ML" aria-label="Morale score for {g.name}" class="enc-ml">{/if}
            <button class="btn" aria-label="Morale check for {g.monsters.length} {g.name}">Morale: {g.name} ×{g.monsters.length}</button>
          </form>
        {/each}
      </div>
    {/if}
    <div class="enc-grid">
      {#each living as m (m.mid)}{@render monsterCard(m)}{/each}
    </div>
    {#if fallen.length}
      <button type="button" class="enc-fallen" aria-expanded={showDefeated} onclick={() => (showDefeated = !showDefeated)} data-defeated-toggle>
        Defeated ({fallen.length}){' '}<span class="campaign-meta">{showDefeated ? 'hide' : 'show'}</span>
      </button>
      {#if showDefeated}<div class="enc-grid enc-fallen-grid">{#each fallen as m (m.mid)}{@render monsterCard(m)}{/each}</div>{/if}
    {/if}
    {:else}<p>No monsters yet. Add some from the monster books or by name and Hit Dice.</p>{/if}
  </div></section>
{/snippet}

{#snippet logSection()}
  <section class="group" data-log><div class="bar">Log<span class="meta">newest first</span></div><div class="gbody">
    {#if encounter.log.length}<ol class="enc-log">{#each encounter.log as line, i (i)}<li>{line.text}</li>{/each}</ol>
    {:else}<p class="campaign-meta">Rolls and hit point changes appear here.</p>{/if}
  </div></section>
{/snippet}

{#snippet rollOptions()}
    <label>Attacks against AC ({acSystem})<input type="number" min={ascending ? -1 : -20} max={ascending ? 39 : 20} bind:value={targetAc} placeholder="any" aria-label="Target AC ({acSystem})"></label>
    <label>Rolls seen by<select bind:value={visibility} aria-label="Who sees monster rolls">{#each SHOW as v (v.id)}<option value={v.id}>{v.label}</option>{/each}</select></label>
{/snippet}

<Shell title="{encounter.name} — {campaign.name}">
  <header class="campaign-heading"><h1>{encounter.name}</h1>
    <p>{campaign.name} · {encounter.monsters.length} {encounter.monsters.length === 1 ? 'monster' : 'monsters'}{#if encounter.monsters.length} · {encounter.standing} standing, {encounter.defeated} defeated{/if}{#if encounter.note} · {encounter.note}{/if}</p>
    <div class="campaign-actions">{#if encounter.monsters.length && !ended && fight?.xp == null}<a class="btn" href="/campaigns/{campaign.id}/xp/monsters?encounter={encounter.id}">Monster XP for this encounter</a>{/if}{#if ended}<span class="tag enc-status" data-encounter-status>{endedText}</span><form method="post" action="{base}/reopen"><Token {csrf} /><button class="btn">Reopen</button></form>{:else if fight}<button type="button" class="btn dark" data-modal="modal-end-fight">End fight</button>{/if}<a class="btn" href="/campaigns/{campaign.id}/encounters">All encounters</a><a class="btn" href="/campaigns/{campaign.id}">Back to roster</a></div>
    <nav class="enc-modes" aria-label="Page mode">
      <a href="{base}?mode=prep" class="btn" class:dark={!run} aria-current={!run ? 'page' : undefined}>Prep</a>
      <a href="{base}?mode=run" class="btn" class:dark={run} aria-current={run ? 'page' : undefined}>Run</a>
    </nav></header>
  {#if run && fighting}
    <div class="enc-runbar" data-runbar>
      <span class="enc-runround">Round <span class="num">{encounter.round}</span></span>
      <span class="enc-runturn">{#if current}{current.name}'s turn{:else}No one standing{/if}</span>
      <form method="post" action="{base}/turn" class="enc-roll"><Token {csrf} /><input type="hidden" name="revision" value={encounter.revision}><button class="btn dark" name="action" value="next">Next turn</button></form>
    </div>
  {/if}
  <EncounterTracker {encounter} {base} {csrf} rules={data.encounter_rolls} individual={!!encounter.individual_initiative} {visibility} {run} nextInBar={run && fighting} />
  {#if run}
  {@render monstersSection()}

  <EncounterParty {encounter} {base} {csrf} {ascending} {targetAc} {visibility} saves={data.saves} picker={!run} />
  {#if data.encounter_rolls}<EncounterRolls {base} {csrf} rules={data.encounter_rolls} individual={!!encounter.individual_initiative} show={SHOW} chooser={!encounter.monsters.length && !encounter.party.length} bind:visibility />{/if}
  {@render logSection()}

  {:else}
  <div class="campaign-columns enc-columns">
    <section class="group" data-catalogue><div class="bar">Add from the monster books<span class="meta">{everything.length} monsters</span></div><div class="gbody">
      {#if everything.length}
      <div class="enc-filter">
        <label>Book<select bind:value={source} aria-label="Source book">
          <option value="">All books</option>
          {#each data.catalogue as g (g.source)}<option value={g.source}>{g.name} ({g.monsters.length})</option>{/each}
        </select></label>
        <label>Search<input type="search" bind:value={query} placeholder="Goblin, dragon…" aria-label="Search monsters"></label>
      </div>
      <div class="enc-results scroll" role="listbox" aria-label="Monsters">
        {#each matches.slice(0, SHOWN) as m (m.id)}
          <button type="button" role="option" aria-selected={m.id === pickedId} class="enc-result" class:on={m.id === pickedId} onclick={() => pick(m)} data-pick={m.id}>
            <strong>{m.name}</strong> <span class="campaign-meta">HD {m.hd} · AC {m.ac_text ?? acText(m.ac, m.aac)} · {m.sourceName}{#if m.page}, {m.page}{/if}</span>
          </button>
        {:else}<p class="campaign-meta">No monster matches.</p>{/each}
        {#if matches.length > SHOWN}<p class="campaign-meta">{matches.length - SHOWN} more: narrow the search.</p>{/if}
      </div>
      {#if picked}
        <form method="post" action="{base}/monsters" class="campaign-form enc-add" data-add-catalogue><Token {csrf} />
          <input type="hidden" name="monster_id" value={picked.id}>
          <p><strong>{picked.name}</strong> · {picked.attacks} · NA {picked.number_appearing || '—'} · {picked.xp.toLocaleString()} XP</p>
          {#if picked.variants.length}
            <label>Size<select name="variant" bind:value={variant} aria-label="Hit Dice">
              {#each picked.variants as v, i (i)}<option value={i}>HD {v.hd} ({v.hp} hp, {v.xp.toLocaleString()} XP)</option>{/each}
            </select></label>
          {/if}
          <div class="enc-inline">
            <label>Number<input type="number" name="count" min="1" max="50" value="1" aria-label="Number to add"></label>
            <label>Hit points<select name="hp_mode" aria-label="Hit points"><option value="roll">Roll each</option><option value="average">Average ({picked.variants.length ? picked.variants[variant]?.hp : picked.hp})</option></select></label>
          </div>
          <button class="btn dark">Add {picked.name}</button>
        </form>
      {/if}
      {:else}<p>This game has no monster catalogue yet: add monsters by name and Hit Dice.</p>{/if}
    </div></section>

    <section class="group"><div class="bar">Add by name and Hit Dice</div><div class="gbody">
      <form method="post" action="{base}/monsters" class="campaign-form" data-add-manual><Token {csrf} />
        <label>Name<input name="name" maxlength="120" required placeholder="Orc" aria-label="Monster name"></label>
        <div class="enc-inline">
          <label>Hit Dice<input name="hd" maxlength="40" required placeholder="1, 4+1, ½" size="6" aria-label="Hit Dice"></label>
          <label>AC ({acSystem})<input name="ac" type="number" min={ascending ? -1 : -20} max={ascending ? 39 : 20} placeholder={ascending ? '13' : '6'} aria-label="AC ({acSystem})"></label>
          <label>Damage<input name="damage" maxlength="20" placeholder="1d6" size="6" aria-label="Damage"></label>
          <label>Morale<input name="morale" type="number" min="2" max="12" placeholder="8" aria-label="Morale"></label>
          {#if !data.tables}<label>Attack bonus<input name="attack_bonus" type="number" min="-10" max="30" placeholder="+1" aria-label="Attack bonus"></label>{/if}
          <label>Number<input type="number" name="count" min="1" max="50" value="1" aria-label="Number"></label>
          <label>Hit points<select name="hp_mode" aria-label="Hit points for typed monsters"><option value="roll">Roll each</option><option value="average">Average</option></select></label>
        </div>
        <p class="campaign-meta">{#if data.tables}THAC0 and saving throws come from the monster tables at its Hit Dice.{:else}Give its attack bonus to roll its attacks.{/if} AC, damage and morale are optional.</p>
        <button class="btn">Add monster</button>
      </form>
    </div></section>
  </div>

  {#if data.encounter_rolls}<EncounterRolls {base} {csrf} rules={data.encounter_rolls} individual={!!encounter.individual_initiative} show={SHOW} chooser={!encounter.monsters.length && !encounter.party.length} bind:visibility />{/if}
  {#if encounter.monsters.length || encounter.party.length}<div class="enc-inline enc-toolbar enc-opts" data-roll-options>{@render rollOptions()}</div>{/if}
  <EncounterParty {encounter} {base} {csrf} {ascending} {targetAc} {visibility} saves={data.saves} picker={!run} />
  {@render monstersSection()}

  {@render logSection()}

  <section class="group"><div class="bar">Encounter</div><div class="gbody">
    <form method="post" action={base} class="campaign-form"><Token {csrf} />
      <label>Name<input name="name" maxlength="120" required value={encounter.name}></label>
      <label>Note<input name="note" maxlength="2000" value={encounter.note}></label>
      <button class="btn">Save</button>
    </form>
    <form method="post" action="{base}/delete" onsubmit={confirmDelete} class="campaign-actions"><Token {csrf} /><button class="btn danger">Delete encounter</button></form>
  </div></section>
  {/if}
</Shell>

{#if fight && !ended}
<Overlay id="modal-end-fight" label="End fight: {encounter.name}">
  <div class="ov-head"><h3>End fight: {encounter.name}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <form method="post" action="{base}/end" class="enc-end" data-end-fight><Token {csrf} />
      <fieldset class="enc-end-set"><legend>Outcome</legend>
        <label class="campaign-check"><input type="radio" name="outcome" value="defeated" bind:group={outcome}>Defeated <span class="campaign-meta">slain, fled, captured, outsmarted…</span></label>
        <label class="campaign-check"><input type="radio" name="outcome" value="partial" bind:group={outcome}>Partial XP
          <input type="number" name="partial_pct" min="1" max="100" bind:value={partialPct} aria-label="Partial award (%)" disabled={outcome !== 'partial'} class="enc-end-pct">%</label>
        <label class="campaign-check"><input type="radio" name="outcome" value="none" bind:group={outcome}>No XP</label>
      </fieldset>
      {#if outcome !== 'none'}
      <fieldset class="enc-end-set"><legend>In this fight</legend>
        {#each fight.participants as p (p.key)}
          <label class="campaign-check"><input type="checkbox" name="participant" value={p.key} checked={inFight.includes(p.key)}
            onchange={(e) => { inFight = e.currentTarget.checked ? [...inFight, p.key] : inFight.filter((k) => k !== p.key); }}>
            {p.name}{#if p.kind === 'retainer'}{' '}<span class="campaign-meta">retainer</span>{/if}{#if p.down}{' '}<span class="campaign-meta">{p.alive ? 'down' : 'dead'}: still counted as in the fight</span>{/if}</label>
        {:else}<p class="campaign-meta">Nobody from the party is in this encounter.</p>{/each}
        <p class="campaign-meta">Untick anyone held back.</p>
      </fieldset>
      {/if}
      <p data-end-fight-xp>{#if outcome === 'none'}No XP for this fight.{:else}<strong>{fightXp == null ? 'The monsters\' XP' : `${fightXp.toLocaleString()} XP`}</strong>{immediate ? ' is awarded now.' : ' goes to the adventure tally.'}{/if}</p>
      {#if outcome !== 'none'}<p class="campaign-meta">{immediate ? 'Ending the fight opens the award preview, divided between those in it.' : 'It lands at Back in town for whoever makes it home.'}</p>{/if}
      {#if immediate}<input type="hidden" name="session_label" value={fight.session_label}>{/if}
      <div class="enc-end-actions"><button type="button" class="gbtn plain" data-close>Cancel</button><button class="gbtn" disabled={outcome !== 'none' && !inFight.length}><span class="gem"></span>End fight</button></div>
    </form>
  </div>
</Overlay>
{/if}

<style>
  .enc-end-set{border:0;padding:0;margin:0;display:grid;gap:6px}
  .enc-end-set legend{font-family:var(--cap);color:var(--mute);margin-bottom:4px;padding:0}
  .enc-end-pct{width:6ch;margin-left:6px}
  .enc-status{align-self:center}
  .enc-end{display:grid;gap:12px;font-family:var(--body)}
  .enc-end :global(.campaign-check){display:flex;align-items:center;gap:8px;min-height:32px;font-family:var(--body);font-size:16px}
  .enc-end-actions{display:flex;justify-content:flex-end;gap:12px}
  .enc-end p{margin:0}
  .enc-end :global(.campaign-meta){font-style:italic;font-size:13.5px;color:var(--mute)}
</style>
