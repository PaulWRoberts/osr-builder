<script>
  // The encounter's turn order (referee only): every combatant, party and
  // monsters, by initiative high to low (a tie with the other side acts at
  // once); the round and whose turn it is. The initiative strip on top rolls
  // initiative (POST …/rolls, kind initiative: a die per side, or per monster
  // group under individual initiative) and says what is still to do: "Roll
  // initiative", "Initiative rolled · Start combat", "Round N: roll
  // initiative". Group initiative sets a whole side; a value per combatant
  // covers individual initiative, and a PC's roll on their own sheet lands
  // here marked "from sheet" until the referee sets it. "Next turn" skips
  // anyone down and starts a new round past the last, which clears
  // initiative: it is rolled again each round. In Run mode on a phone the
  // page's sticky bar holds Next turn (`nextInBar`).
  import Token from '../pages/campaigns/Token.svelte';
  import { hpState, initiativePrompt } from '../lib/encounter.js';
  let { encounter, base, csrf, rules = null, individual = false, visibility = 'referee',
        run = false, nextInBar = false } = $props();
  const order = $derived(encounter.order ?? []);
  const fighting = $derived((encounter.round ?? 0) > 0);
  const current = $derived(order.find((c) => c.id === encounter.turn) ?? null);
  const rolled = $derived(order.some((c) => c.initiative !== null && c.initiative !== undefined));
  const prompt = $derived(initiativePrompt(encounter.round ?? 0, order));
  let monsterMod = $state('');
</script>

{#snippet turnButton(action, label, cls = '')}
  <form method="post" action="{base}/turn" class="enc-roll"><Token {csrf} /><input type="hidden" name="revision" value={encounter.revision}><button class="btn {cls}" name="action" value={action}>{label}</button></form>
{/snippet}

<section class="group" data-tracker><div class="bar">Turn order<span class="meta">{#if fighting}Round {encounter.round}{#if current}{' · '}{current.name}'s turn{/if}{:else if rolled}Initiative rolled · Start combat{:else}Not started{/if}</span></div><div class="gbody">
  {#if rules && (!run || prompt)}
    <div class="enc-initstrip" class:due={!!prompt && fighting} data-initiative-strip>
      {#if prompt}<p class="enc-prompt">{prompt}</p>{/if}
      <form method="post" action="{base}/rolls" class="enc-inline"><Token {csrf} />
        <input type="hidden" name="kind" value="initiative"><input type="hidden" name="visibility" value={visibility}>
        <label>Monster mod<input type="number" name="modifier" min="-10" max="10" bind:value={monsterMod} placeholder="0" aria-label="Monster initiative modifier"></label>
        <button class="btn" class:dark={!!prompt && (fighting || !rolled)}>{individual ? 'Roll monster initiative' : 'Roll initiative'}</button>
      </form>
      {#if !run}<p class="campaign-meta">{#if individual}A d{rules.initiative_die} for each group of standing monsters; players roll their own from their sheets and it lands here.{:else}A d{rules.initiative_die} for each side, higher acts first; tied, {rules.initiative_tie}. A player's party roll on their sheet lands here too.{/if}</p>{/if}
    </div>
  {/if}
  {#if order.length}
    <div class="enc-inline enc-toolbar">
      {#if fighting}
        {#if !nextInBar}{@render turnButton('next', 'Next turn', 'dark')}{/if}
        {@render turnButton('round', 'New round')}
        {@render turnButton('end', 'End combat')}
      {:else}
        {@render turnButton('start', 'Start combat', 'dark')}
      {/if}
    </div>
    {#key encounter.revision}
    <form method="post" action="{base}/initiative" class="campaign-form" data-initiative><Token {csrf} /><input type="hidden" name="revision" value={encounter.revision}>
      {#snippet sides()}
        <div class="enc-inline">
          <label>Party initiative<input type="number" name="side_party" min="-99" max="99" placeholder="d6" aria-label="Party initiative"></label>
          <label>Monsters initiative<input type="number" name="side_monsters" min="-99" max="99" placeholder="d6" aria-label="Monsters initiative"></label>
        </div>
      {/snippet}
      {#if run}<details class="enc-sides"><summary>Set a whole side</summary>{@render sides()}</details>{:else}{@render sides()}{/if}
      <ol class="enc-order">
        {#each order as c (c.id)}
          {@const state = hpState(c.hp, c.hp_max, { fled: c.fled })}
          <li class="enc-turn hp-{state}" class:on={c.id === encounter.turn} class:down={c.down} data-combatant={c.id} data-hp-state={state}>
            <span class="enc-side">{c.side === 'party' ? 'Party' : 'Foe'}</span>
            <span class="enc-who"><span class="enc-name">{c.name}</span>{#if c.hp !== null && c.hp !== undefined}{' '}<span class="enc-rowhp num">{c.hp}/{c.hp_max}</span>{/if}{#if c.fled}{' '}<span class="enc-down">fled</span>{:else if c.down}{' '}<span class="enc-down">down</span>{/if}{#if c.tied}{' '}<span class="enc-tie">acts at once</span>{/if}{#if c.from_sheet}{' '}<span class="enc-tie enc-sheet">from sheet</span>{/if}</span>
            <input type="number" name="init_{c.id}" min="-99" max="99" value={c.initiative ?? ''} aria-label="{c.name} initiative">
          </li>
        {/each}
      </ol>
      {#if !run}<p class="campaign-meta">A side's value sets all of that side (group initiative); otherwise each combatant keeps its own. Blank clears.</p>{/if}
      <button class="btn">Set initiative</button>
    </form>
    {/key}
  {:else}<p class="campaign-meta">Add monsters and bring in the party to track turns.</p>{/if}
</div></section>
