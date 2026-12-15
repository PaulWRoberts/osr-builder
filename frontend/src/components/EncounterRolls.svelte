<script>
  // The rolls that open an encounter (aose/campaigns/encounters.py
  // encounter_roll): surprise for both sides and the monsters' reaction
  // (initiative is rolled from the turn order's strip, EncounterTracker).
  // The server rolls; the dice tumble, and each lands on the
  // encounter's log and, by `visibility`, the campaign's Rolls page.
  import Token from '../pages/campaigns/Token.svelte';

  // `visibility` is the page's one "Rolls seen by" choice: it is set here
  // only while the Monsters panel (which shows it otherwise) is empty.
  let { base, csrf, rules, individual = false, visibility = $bindable('referee'), show = [], chooser = true } = $props();
  const seenBy = $derived(show.find((v) => v.id === visibility)?.label ?? visibility);

  let partyOn = $state('');
  let monstersOn = $state('');
    let reactionMod = $state('');
  const bands = $derived(rules.reaction_table.map((b, i, all) => {
    const low = i === 0 ? null : all[i - 1].max + 1;
    const range = low === null ? (b.max === null ? 'any' : `${b.max} or less`)
      : b.max === null ? `${low}+` : `${low}–${b.max}`;
    return `${range} ${b.result.toLowerCase()}`;
  }).join(' · '));
</script>

<section class="group" data-encounter-rolls><div class="bar">Encounter rolls<span class="meta">{rules.page}</span></div><div class="gbody">
  {#if chooser}
  <div class="enc-inline enc-toolbar">
    <label>Rolls seen by<select bind:value={visibility} aria-label="Who sees encounter rolls">{#each show as v (v.id)}<option value={v.id}>{v.label}</option>{/each}</select></label>
  </div>
  {:else}<p class="campaign-meta">Rolls seen by: {seenBy} (set under Monsters).</p>{/if}
  <form method="post" action="{base}/rolls" class="enc-inline enc-opening" data-roll-surprise><Token {csrf} />
    <input type="hidden" name="kind" value="surprise"><input type="hidden" name="visibility" value={visibility}>
    <label>Party surprised on<input type="number" name="party_on" min="0" max={rules.surprise_die} bind:value={partyOn} placeholder={String(rules.surprised_on)} aria-label="Party surprised on, in {rules.surprise_die}"></label>
    <label>Monsters surprised on<input type="number" name="monsters_on" min="0" max={rules.surprise_die} bind:value={monstersOn} placeholder={String(rules.surprised_on)} aria-label="Monsters surprised on, in {rules.surprise_die}"></label>
    <button class="btn">Roll surprise</button>
  </form>
  <form method="post" action="{base}/rolls" class="enc-inline enc-opening" data-roll-reaction><Token {csrf} />
    <input type="hidden" name="kind" value="reaction"><input type="hidden" name="visibility" value={visibility}>
    <label>Speaker's CHA modifier<input type="number" name="modifier" min="-10" max="10" bind:value={reactionMod} placeholder="0" aria-label="Reaction modifier"></label>
    <button class="btn">Roll reaction ({rules.reaction_dice})</button>
  </form>
  <p class="campaign-meta">Initiative is rolled in the turn order. Reaction: {bands}.</p>
</div></section>
