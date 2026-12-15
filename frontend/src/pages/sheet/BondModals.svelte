<script>
  // Bond a companion (engine/bonds.py), from the Company ribbon's "Bond
  // companion": one section per grant the character has (a beast master's
  // animals, a hunter's companion, a summoned steed, a familiar), with its
  // limits and what may be bonded next. Any-animal grants pick from the
  // referee's monster catalogue (searchable) or the catalogue animals, or
  // describe one the referee made up; the server checks the limits and rolls
  // its hit points in the dice tray.
  import Overlay from '../../components/Overlay.svelte';
  import { app } from '../../lib/state.svelte.js';

  let { sheet, characterId } = $props();
  const base = $derived(`/character/${characterId}`);
  const grants = $derived(sheet.bonds?.grants ?? []);
  const catalogue = $derived(app.data?.bond_catalogue ?? { monsters: [], animals: [] });
  const num = (v) => (Number.isInteger(v) ? `${v}` : `${v}`.replace(/\.0+$/, ''));

  // Per-grant picker state, cleared on every data refresh (a bond re-renders).
  let query = $state({});
  let picked = $state({});
  let mode = $state({});
  $effect(() => { void app.dataVersion; query = {}; picked = {}; mode = {}; });

  const MAX = 40;
  function matches(key) {
    const q = (query[key] ?? '').trim().toLowerCase();
    if (!q) return [];
    return catalogue.monsters.filter((m) => m.name.toLowerCase().includes(q)
      || m.family.toLowerCase().includes(q)).slice(0, MAX);
  }
  const pickedMonster = (key) => catalogue.monsters.find((m) => m.id === picked[key]) ?? null;

  function limitsText(g) {
    const parts = [];
    if (g.max_count != null) parts.push(`${g.count} of ${g.max_count}`);
    else parts.push(`${g.count} bonded`);
    if (g.max_total_hd != null) parts.push(`${num(g.total_hd)} of ${num(g.max_total_hd)} HD`);
    if (g.max_hd != null) parts.push(`each at most ${g.max_hd} HD`);
    return parts.join(' · ');
  }
</script>

<Overlay id="modal-bond" label="Bond a companion">
  <div class="ov-head"><h3>Companions</h3><button class="x" data-close>×</button></div>
  <div class="ov-body bond-body">
    {#each grants as g (g.key)}
      <section class="bond-grant" data-grant={g.key}>
        <h4>{g.name} <em class="hint">{g.source}{#if g.level} · level {g.level}{/if}</em></h4>
        <p class="mgear" data-testid="bond-limits-{g.key}"><span class="cap">Bonded</span> {limitsText(g)}</p>
        {#if g.text}<p class="hint">{g.text}</p>{/if}
        {#if g.refusal}
          <p class="hint" role="status">{g.refusal}</p>
        {:else if g.fixed_animal}
          <form method="post" action="{base}/companion/bond" class="inline-form mbard">
            <input type="hidden" name="grant" value={g.key}>
            <input type="text" name="name" aria-label="Name of the {g.noun}" placeholder="name (optional)">
            <button class="gbtn" type="submit"><span class="gem"></span>Summon {g.noun}</button>
            <span class="hint">{g.fixed_animal}; hit points rolled.</span>
          </form>
        {:else if g.monsters.length}
          <form method="post" action="{base}/companion/bond" class="inline-form mbard">
            <input type="hidden" name="grant" value={g.key}>
            <select name="monster_id" aria-label="Which {g.noun}">
              {#each g.monsters as [id, name, hd] (id)}<option value={id}>{name} ({hd} HD)</option>{/each}
            </select>
            <input type="text" name="name" aria-label="Name of the {g.noun}" placeholder="name (optional)">
            <button class="gbtn" type="submit"><span class="gem"></span>Bond {g.noun}</button>
          </form>
          {#if g.owner_hp}<p class="hint">While it serves, your maximum hit points rise by {g.owner_hp} (rolled now).</p>{/if}
        {:else if g.open_choice}
          <div class="bond-modes" role="group" aria-label="Where the {g.noun} comes from">
            {#each [['monster', 'Monster catalogue'], ['animal', 'Animal catalogue'], ...(g.custom ? [['custom', 'Describe one']] : [])] as [m, label] (m)}
              <button type="button" class={['mini', (mode[g.key] ?? 'monster') === m && 'on']}
                      aria-pressed={(mode[g.key] ?? 'monster') === m}
                      onclick={() => { mode[g.key] = m; }}><span class="gem"></span>{label}</button>
            {/each}
          </div>
          <form method="post" action="{base}/companion/bond" class="bond-form">
            <input type="hidden" name="grant" value={g.key}>
            {#if (mode[g.key] ?? 'monster') === 'monster'}
              {@const found = matches(g.key)}
              <input type="search" aria-label="Search the monster catalogue" placeholder="search: wolf, hawk, bear…"
                     value={query[g.key] ?? ''} oninput={(e) => { query[g.key] = e.currentTarget.value; }}>
              {#if found.length}
                <ul class="bond-results">
                  {#each found as m (m.id)}
                    <li><label><input type="radio" name="monster_id" value={m.id}
                                      checked={picked[g.key] === m.id}
                                      onchange={() => { picked[g.key] = m.id; }}>
                      {m.name} <em class="hint">{m.hd} HD · {m.source}{#if m.page} {m.page}{/if}</em></label></li>
                  {/each}
                </ul>
              {:else if query[g.key]}
                <p class="hint">Nothing in the catalogue matches.</p>
              {/if}
              {#if pickedMonster(g.key)?.variants.length}
                <label class="ctl-label">Size <select name="variant">
                  {#each pickedMonster(g.key).variants as hd, i (i)}<option value={i}>{hd} HD</option>{/each}
                </select></label>
              {/if}
            {:else if mode[g.key] === 'animal'}
              <select name="animal_id" aria-label="Catalogue animal">
                {#each catalogue.animals as a (a.id)}<option value={a.id}>{a.name} ({a.hd} HD)</option>{/each}
              </select>
            {:else}
              <div class="bond-custom">
                <label class="ctl-label">Creature <input type="text" name="custom_name" required placeholder="giant otter"></label>
                <label class="ctl-label">Hit Dice <input type="text" name="custom_hd" required value="1" style="width:3.5rem"></label>
                <label class="ctl-label">AC <input type="number" name="custom_ac" value="7" min="-10" max="12" style="width:3.5rem"></label>
                <label class="ctl-label">Move <input type="text" name="custom_movement" value="120' (40')" style="width:6rem"></label>
                <label class="ctl-label">Morale <input type="number" name="custom_morale" value="7" min="2" max="12" style="width:3.5rem"></label>
                <label class="ctl-label">Attack <input type="text" name="custom_attack" placeholder="bite" style="width:5rem"></label>
                <label class="ctl-label">Damage <input type="text" name="custom_damage" placeholder="1d4" style="width:4rem"></label>
              </div>
            {/if}
            <div class="inline-form mbard">
              <input type="text" name="name" aria-label="Name of the {g.noun}" placeholder="name (optional)">
              <button class="gbtn" type="submit"
                      disabled={(mode[g.key] ?? 'monster') === 'monster' && !picked[g.key]}><span class="gem"></span>Bond {g.noun}</button>
            </div>
            <p class="hint">The referee judges what counts as an animal; the {g.noun}'s hit points are rolled on its Hit Dice.</p>
          </form>
        {/if}
        {#if g.note}<p class="hint">{g.note}</p>{/if}
      </section>
    {/each}
  </div>
</Overlay>

<style>
  .bond-grant + .bond-grant { margin-top: 0.8rem; border-top: 1px solid var(--rule, rgba(0, 0, 0, 0.2)); padding-top: 0.6rem; }
  .bond-grant h4 { margin: 0 0 0.2rem; }
  .bond-modes { display: flex; flex-wrap: wrap; gap: 0.3rem 0.8rem; margin: 0.3rem 0; }
  .bond-modes .on { text-decoration: underline; }
  .bond-results { list-style: none; margin: 0.3rem 0; padding: 0; max-height: 14rem; overflow-y: auto; }
  .bond-results li { padding: 0.1rem 0; }
  .bond-custom { display: grid; grid-template-columns: repeat(auto-fill, minmax(9rem, 1fr)); gap: 0.3rem 0.6rem; }
  .bond-form input[type='search'] { width: 100%; }
</style>
