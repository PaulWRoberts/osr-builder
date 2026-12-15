<script>
  // Death's door, Resurrect / Undo and the Weakened status for one character
  // (the PC in the HP popover, or a retainer on their sheet). Renders nothing
  // for a healthy character. Routes: aose/web/routes.py "Death" section.
  let { sheet, base, strict = false } = $props();
  const res = $derived(sheet.resurrection);
  const dead = $derived(sheet.death_state === 'dead' || sheet.death_state === 'dead_final');
</script>

{#if sheet.is_dying}
  <div class="death-panel">
    <h4>Unconscious — {sheet.current_hp} hp</h4>
    {#if sheet.dying_round === 'roll'}
      <p class="hint">Each round: {sheet.death_chance_text} chance of dying.</p>
    {:else}
      <p class="hint">Loses 1 hp each round; dies at −10.</p>
    {/if}
    <div class="row-actions">
      <form method="post" action="{base}/death/next-round"><button class="btn" type="submit">Next round</button></form>
      {#if sheet.can_bind_wounds !== false}
        <form method="post" action="{base}/death/bind"><button class="btn solid" type="submit">Bind wounds</button></form>
      {/if}
    </div>
    {#if sheet.revival === 'ability_loss'}
      <p class="hint">Healing magic brings them back at 1 HP, at the cost of a point from one ability score, chosen at random.</p>
    {:else}
      <p class="hint">Magical healing wakes them with 1 hp, weakened.</p>
    {/if}
  </div>
{/if}

{#if dead}
  <div class="death-panel">
    <h4>{sheet.death_state === 'dead_final' ? 'Dead — final' : 'Dead'}</h4>
    {#if res.allowed}
      <form method="post" action="{base}/death/resurrect">
        <button class="btn solid" type="submit">Resurrect</button>
      </form>
      <p class="hint">
        {#if res.chance !== null}{res.chance}% to survive · {res.remaining} left · {/if}CON −1 · weakened until two weeks' bed rest
      </p>
    {:else if sheet.death_state === 'dead'}
      <p class="hint">{res.reason}</p>
    {/if}
  </div>
{/if}

{#if sheet.can_undo_death}
  <div class="death-panel">
    {#if strict}
      <p class="hint">Ask your referee to undo this death.</p>
    {:else}
      <form method="post" action="{base}/death/undo">
        <button class="btn danger" type="submit">Undo death</button>
      </form>
      <p class="hint">Mistake — no penalty. Gone once a resurrection is tried.</p>
    {/if}
  </div>
{/if}

{#if sheet.weakened && sheet.death_state === 'alive'}
  <div class="death-panel">
    <h4>Weakened</h4>
    {#if sheet.revive_turns}<p class="hint">Wakes in {sheet.revive_turns} turns.</p>{/if}
    <p class="hint">For 14 days of bed rest: 1 hp, half movement, no heavy
      items, and no attacks, spells or class abilities. Magic can't hasten it.</p>
    <form method="post" action="{base}/death/bed-rest">
      <button class="btn" type="submit">Completed bed rest</button>
    </form>
  </div>
{/if}

