<script>
  // "+ Hire a retainer…" (was the companions.js hire filter). The race filters
  // the class list and caps the level. Remounted on every data refresh by the
  // parent, so a finished hire starts from a clean, closed form like a reload.
  import { offerLabel, reactionHint, shareOptions } from '../../lib/shares.js';
  import { app } from '../../lib/state.svelte.js';

  let { sheet, base, bare = false } = $props();

  // svelte-ignore state_referenced_locally
  const raceOptions = sheet.retainer_race_options ?? [];
  let raceId = $state(raceOptions[0]?.id ?? '');
  let classPick = $state('');
  // A96: the game's applicants' Level (DPB p134: Level 1) is the default,
  // and under Strict Mode the most the player may hire.
  const hireLevel = app.game?.retainer_terms?.hire_level ?? null;
  let level = $state(hireLevel ?? 1);
  let open = $state(false);

  // "random" (class, race or alignment) is settled by the server from what
  // this character may hire; a random race offers every class it might take.
  const RANDOM = 'random';
  const race = $derived(raceOptions.find((r) => r.id === raceId) ?? null);
  const classes = $derived((sheet.retainer_class_options ?? [])
    .filter((c) => raceId === RANDOM ? !c.monster
      : (!race || !race.allowed?.length || race.allowed.includes(c.id))));
  const classId = $derived(classPick === RANDOM || classes.some((c) => c.id === classPick)
    ? classPick : (classes[0]?.id ?? ''));
  const pick = $derived((sheet.retainer_class_options ?? []).find((c) => c.id === classId) ?? null);
  const raceCap = $derived(race?.caps?.[classId] ?? null);
  const cap = $derived(sheet.strict_mode && hireLevel
    ? Math.min(raceCap ?? hireLevel, hireLevel) : raceCap);
  const levelValue = $derived(cap && level > cap ? cap : level);
  // a class may restrict alignment (a paladin is lawful): offer only what it allows
  const ALIGN = { law: 'Lawful', neutral: 'Neutral', chaos: 'Chaotic' };
  let alignPick = $state('neutral');
  const aligns = $derived([...((sheet.retainer_class_options ?? []).find((c) => c.id === classId)?.alignments
    ?? ['law', 'neutral', 'chaos']), RANDOM]);
  const alignment = $derived(aligns.includes(alignPick) ? alignPick : aligns[0]);
  // A game with wage offers (DPB p135) hires on an offer, read by kind: a
  // townsfolk (monster) takes its daily rate, an adventurer its share.
  const offers = app.game?.retainer_terms?.offers ?? [];
  let offerId = $state(app.game?.retainer_terms?.default_offer ?? offers[0]?.id ?? '');
  const offer = $derived(offers.find((o) => o.id === offerId) ?? null);
</script>

{#snippet hireForm()}
  <form method="post" action="{base}/retainer/add" class="retainer-add-expanded">
    <!-- A blank name is rolled for the race; the retainer is saved as a
         character for hire in your list, and comes back there when dismissed. -->
    <input type="text" name="name" aria-label="Retainer name" placeholder="name (blank: random)">
    <select name="class_id" aria-label="Class" value={classId} onchange={(e) => { classPick = e.currentTarget.value; }}>
      {#each classes as c (c.id)}<option value={c.id}>{c.name}</option>{/each}
      <option value={RANDOM}>Random class</option>
    </select>
    {#if !pick?.monster}<!-- a monster (0-level normal human) has no level -->
      <label class="ctl-label">Level <input type="number" name="level" value={levelValue} min="1" max={cap ?? undefined}
        oninput={(e) => { level = parseInt(e.currentTarget.value, 10) || 1; }} style="width:3rem"></label>
    {/if}
    {#if raceOptions.length}
      <select name="race_id" class="ret-race-sel" aria-label="Race" bind:value={raceId}>
        {#each raceOptions as ro (ro.id)}
          <option value={ro.id} data-allowed={(ro.allowed ?? []).join(',')}
            data-caps={Object.entries(ro.caps ?? {}).map(([cid, c]) => `${cid}:${c}`).join(',')}>{ro.name}</option>
        {/each}
        <option value={RANDOM}>Random race</option>
      </select>
    {/if}
    <select name="alignment" value={alignment} aria-label="Alignment"
            onchange={(e) => { alignPick = e.currentTarget.value; }}>
      {#each aligns as a (a)}<option value={a}>{a === RANDOM ? 'Random alignment' : (ALIGN[a] ?? a)}</option>{/each}
    </select>
    {#if offers.length && !sheet.strict_mode}<!-- Strict Mode: the default offer -->
      <label class="ctl-label">Offer <select name="offer" bind:value={offerId}>
        {#each offers as o (o.id)}<option value={o.id}>{offerLabel(o, !!pick?.monster)}</option>{/each}
      </select></label>
      {#if offer && reactionHint(offer.reaction)}<span class="hint">{reactionHint(offer.reaction)}</span>{/if}
    {:else if !offers.length && !sheet.strict_mode}<!-- pay: Strict Mode leaves it to the referee -->
      <label class="ctl-label">Fee <input type="number" name="wage_gp" value="1" min="0" max="1000000" style="width:4rem"> gp a day</label>
      <select name="share" aria-label="Share of treasure">
        {#each shareOptions(app.game) as [v, label] (v)}<option value={v}>{label}</option>{/each}
      </select>
    {/if}
    <button class={bare ? 'gbtn' : 'btn solid'} type="submit">{#if bare}<span class="gem"></span>{/if}Hire</button>
    {#if !bare}<button class="btn" type="button" onclick={() => { open = false; }}>Cancel</button>{/if}
  </form>
{/snippet}

{#if bare}
  {@render hireForm()}
{:else}
<details class="retainer-add-wrap" bind:open>
  <summary class="retainer-add-trigger">+ Hire a retainer…</summary>
  {@render hireForm()}
</details>
{/if}
