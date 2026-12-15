<script>
  // The sheet's dice dock (lib/rolls.svelte.js): a die that opens the dice box,
  // who sees the rolls (in a campaign), and the next roll's situational
  // modifier. Fixed to the window, so it lives beside the sheaf, never in it
  // (STYLE-GUIDE §6.2); the box is a popover rendered here too.
  import Overlay from './Overlay.svelte';
  import { app } from '../lib/state.svelte.js';
  import { signed } from '../lib/format.js';
  import { VISIBILITIES, expression, nudgeModifier, roll, rolls, setVisibility } from '../lib/rolls.svelte.js';

  let { cid, campaign = null } = $props();

  const SIDES = [4, 6, 8, 10, 12, 20, 100];
  let counts = $state({});
  let flat = $state(0);
  const expr = $derived(expression(counts, flat));
  const inCampaign = $derived(!!campaign);
  const shown = $derived(VISIBILITIES.find((v) => v.id === rolls.visibility) ?? VISIBILITIES[0]);

  const add = (sides) => { counts[sides] = Math.min(30, (counts[sides] ?? 0) + 1); };
  const drop = (sides) => { counts[sides] = Math.max(0, (counts[sides] ?? 0) - 1); };
  function clear() { counts = {}; flat = 0; }
  function rollBox() {
    if (!expr) return;
    roll(cid, 'dice', '', { expr, inCampaign, keepOpen: true });
  }
  const die = (sides) => (sides === 100 ? 'd%' : `d${sides}`);
</script>

<div class="dicedock" data-testid="dice-dock">
  {#if inCampaign}
    <div class="dd-vis" role="radiogroup" aria-label="Who sees your rolls">
      {#each VISIBILITIES as v (v.id)}
        <button type="button" role="radio" aria-checked={rolls.visibility === v.id} title={v.title}
                class={['dd-opt', rolls.visibility === v.id && 'on']} onclick={() => setVisibility(v.id)}>{v.label}</button>
      {/each}
    </div>
  {/if}
  {#if rolls.modifier}
    <button type="button" class="dd-mod" title="Situational modifier on your next roll (touch to clear)"
            onclick={() => { rolls.modifier = 0; }}>next roll {signed(rolls.modifier)}</button>
  {/if}
  <button type="button" class="dd-die" data-pop="pop-dicebox" aria-label="Dice box"
          title={inCampaign ? `Dice box · rolls seen by: ${shown.label}` : 'Dice box'}>
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="M12 2.5 20.5 7.4v9.2L12 21.5 3.5 16.6V7.4Z" class="body" />
      <path d="M12 2.5 12 12M3.5 7.4 12 12l8.5-4.6M12 12v9.5" class="edge" />
    </svg>
    <span class="dd-label">Dice</span>
    {#if inCampaign}<span class="dd-who" aria-hidden="true">{shown.short}</span>{/if}
  </button>
</div>

<Overlay id="pop-dicebox" kind="pop" label="Dice box" class="dicebox">
  <h4>Dice box</h4>
  <div class="db-dice">
    {#each SIDES as sides (sides)}
      <div class="db-die">
        <button type="button" class="db-add" onclick={() => add(sides)} aria-label="Add a {die(sides)}">
          <span class="db-face">{die(sides)}</span>
          {#if counts[sides]}<span class="db-n num">×{counts[sides]}</span>{/if}
        </button>
        {#if counts[sides]}<button type="button" class="db-less" onclick={() => drop(sides)} aria-label="One fewer {die(sides)}">−</button>{/if}
      </div>
    {/each}
  </div>
  <div class="db-row">
    <span class="k">Add</span>
    <button type="button" class="db-step" onclick={() => { flat = Math.max(-100, flat - 1); }} aria-label="Lower the bonus">−</button>
    <span class="num db-val" data-testid="dicebox-flat">{signed(flat)}</span>
    <button type="button" class="db-step" onclick={() => { flat = Math.min(100, flat + 1); }} aria-label="Raise the bonus">+</button>
    <span class="db-expr num" data-testid="dicebox-expr">{expr || 'choose dice'}</span>
  </div>
  <div class="row-actions">
    <button type="button" class="gbtn" onclick={rollBox} disabled={!expr}><span class="gem"></span>Roll</button>
    <button type="button" class="gbtn plain" onclick={clear} disabled={!expr && !flat}>Clear</button>
  </div>

  <div class="db-row db-next">
    <span class="k" title="Added to the next roll you make from the sheet (an easy task +, a hard one −)">Next sheet roll</span>
    <button type="button" class="db-step" onclick={() => nudgeModifier(-1)} aria-label="Lower the next roll's modifier">−</button>
    <span class="num db-val" data-testid="next-modifier">{signed(rolls.modifier)}</span>
    <button type="button" class="db-step" onclick={() => nudgeModifier(1)} aria-label="Raise the next roll's modifier">+</button>
  </div>

  {#if inCampaign}
    <div class="db-row db-vis">
      <span class="k">Seen by</span>
      {#each VISIBILITIES as v (v.id)}
        <label title={v.title}><input type="radio" name="dicebox-visibility" value={v.id}
               checked={rolls.visibility === v.id} onchange={() => setVisibility(v.id)}> {v.label}</label>
      {/each}
    </div>
    <p class="hint">In {campaign.name}. <a href="/campaigns/{campaign.id}/rolls">Campaign rolls ☞</a></p>
  {:else}
    <p class="hint">Touch a score, save, skill, hit or damage figure on the sheet to roll it.</p>
  {/if}

  {#if app.recentRolls.length}
    <h4 class="db-recent-h">Recent</h4>
    <ul class="db-recent" data-testid="recent-rolls">
      {#each app.recentRolls as r (r.id)}<li class={r.kind}>{r.text}</li>{/each}
    </ul>
  {/if}
</Overlay>
