<script>
  // Companion cards, laid over the sheaf from their Company row.
  //  • Animals and vehicles: the whole companion on one card — stats, what it
  //    carries (the same InvPane and item overlays as Possessions; an item
  //    opened here returns to this card when it closes), rename, sell/release.
  //  • Retainers: the at-a-glance card for play (HP, AC, THAC0, saves,
  //    loyalty); "Full sheet ☞" opens the retainer's own sheet in place of the
  //    PC's (Sheet.svelte owns that view).
  import { getContext } from 'svelte';
  import Overlay from '../../components/Overlay.svelte';
  import InlineEdit from '../../components/sheaf/InlineEdit.svelte';
  import { signed } from '../../lib/format.js';
  import { bandNote, cn, horses, stopFlag } from '../../lib/carriers.js';
  import { app } from '../../lib/state.svelte.js';
  import { closeOverlay } from '../../lib/overlay.svelte.js';
  import ForHireList from './ForHireList.svelte';
  import HireRetainer from './HireRetainer.svelte';
  import InvPane from './InvPane.svelte';
  import { rollClick } from '../../lib/rolls.svelte.js';

  let { sheet, characterId, inCampaign = false } = $props();
  // Rolls for the company (roll_routes.py): a retainer's loyalty,
  // an animal's attacks, damage, saves and morale. The card stays open.
  const rollFor = (sub, kind, key = '') => rollClick(characterId, kind, key, { inCampaign, keepOpen: true, sub });
  const comp = $derived(sheet.companions);
  const base = $derived(`/character/${characterId}`);
  const view = getContext('companion-view');
  // Attack wording follows the sheet's AC system: THAC0, or an attack bonus when AC ascends.
  const asc = $derived(sheet.ac_system === 'ascending');
  // A game with one AC system (Dolmenwood) prints only that figure; else the
  // descending AC with the ascending in brackets.
  const acText = (c) => (app.game.ac_system_pinned
    ? `${asc ? c.ac_ascending : c.ac_descending}`
    : `${c.ac_descending} [${c.ac_ascending}]`);
  // A stored rate ("120' (40')") as the game words it: "Speed 40" (feet per
  // turn ÷ 3) under movement_display: speed, else as printed.
  const moveText = (text) => {
    if (app.game.movement_display !== 'speed' || text == null) return text;
    const feet = parseInt(String(text), 10);
    return Number.isNaN(feet) ? text : `Speed ${Math.floor(feet / 3)}`;
  };
  const canHire = $derived(sheet.retainer_class_options?.length && comp.retainers.length < comp.max_retainers);
  const groupOf = (kind, id) => sheet.inventory_groups.find((g) => g.kind === kind && g.id === id);
  const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
  const cap1 = (w) => w.charAt(0).toUpperCase() + w.slice(1);
  // "Ram 1/1 · Catapults 1/2"
  const slotSummary = (slots) => slots
    .map(([kind, used, max]) => `${cap1(kind)}${max === 1 ? '' : 's'} ${used}/${max}`).join(' · ');

  function openFull(rid) {
    closeOverlay({ restoreFocus: false, back: false });
    view?.open(rid);
  }
  // Growing a bought raft costs gold that shrinking never gives back: say how much.
  function confirmResize(event, v) {
    const to = Number(new FormData(event.currentTarget).get('sections'));
    if (to === v.sections) { event.preventDefault(); return; }
    const cost = Math.max(0, to - v.sections) * v.section_cost_gp;
    const msg = cost ? `Grow ${v.name} to ${to} sections for ${cost} gp?`
      : to < v.sections && v.section_cost_gp
        ? `Shrink ${v.name} to ${to} sections? Nothing is refunded.` : null;
    if (msg && !confirm(msg)) event.preventDefault();
  }
  // Selling or releasing is permanent; the server also refuses a loaded carrier.
  // Parting with a bonded companion: dismissed, or dead (a familiar's death
  // costs a level, DG p143).
  function confirmRelease(event, a) {
    const died = event.submitter?.value === '1';
    const msg = died
      ? `Record ${a.name}'s death?${a.level_lost_on_death ? ' You lose a level.' : ''} This cannot be undone.`
      : `Dismiss ${a.name}? This cannot be undone.`;
    if (!confirm(msg)) event.preventDefault();
  }
  function confirmRemove(event, name) {
    const mode = event.submitter?.value;
    const verb = mode === 'drop' ? 'Release' : mode === 'refund' ? 'Refund' : 'Sell';
    if (!confirm(`${verb} ${name}? This cannot be undone.`)) event.preventDefault();
  }
</script>

{#snippet stat(label, value)}
  <div class="mstat"><span class="cap">{label}</span><span class="num">{value}</span></div>
{/snippet}
{#snippet saves(s, sub = '', who = '')}
  <div class="msaves" aria-label="Saving throws">
    {#each app.game.saves ?? [] as sv (sv.key)}
      <span class="msave" title={sv.label}><span class="cap">{sv.short}</span>{#if sub}<button type="button" class="circ num roll" onclick={rollFor(sub, 'save', sv.key)}
        aria-label="Roll {who}'s save vs {sv.label} ({s[sv.key]})">{s[sv.key]}</button>{:else}<span class="circ num">{s[sv.key]}</span>{/if}</span>
    {/each}
  </div>
{/snippet}
{#snippet check(label, value, sub, kind, who)}
  <div class="mstat"><span class="cap">{label}</span><button type="button" class="num rollfig" onclick={rollFor(sub, kind)}
    aria-label="Roll a {kind} check for {who} ({value})" title="Roll a {kind} check: 2d6, {value} or less">{value}</button></div>
{/snippet}
{#snippet stepper(action, label, cur, max)}
  <form method="post" {action} class="mstep">
    <button name="delta" value="-1" class="mstep-b" type="submit" aria-label="{label} down one">−</button>
    <span class="trap small"><span class="num">{cur}<small>/{max}</small></span></span>
    <button name="delta" value="1" class="mstep-b" type="submit" aria-label="{label} up one">+</button>
    <span class="cap mstep-k">{label}</span>
  </form>
{/snippet}
{#snippet hold(kind, id, name, noLoad = false, hitchedTo = '')}
  {@const group = groupOf(kind, id)}
  <div class="sheaf mhold">
    {#if group}
      <InvPane {group} prefix="{kind}-{id}" open={true} meta={sheet.item_meta ?? {}} weighed={!sheet.slot_encumbrance} />
    {/if}
    <p class="hint">{#if hitchedTo}Hitched to {hitchedTo}: no pack load.{:else if noLoad}{name} carries no load: only what it wears.{:else}To load {name}, open any item and <i>Move</i> it to {name}.{/if}</p>
  </div>
{/snippet}
{#snippet weaponry(v)}
  <div class="mweap">
    <p class="mgear"><span class="cap">Weaponry</span> {slotSummary(v.weapon_slots)}</p>
    {#each v.weapons as w, i (w.row_id ?? `built-${i}`)}
      <div class="mweapon">
        <p class="mweapon-h"><strong>{w.name}</strong>
          {#if w.built_in}<span class="tag stamp">built in</span>
          {:else}
            <form method="post" action="{base}/vehicle/{v.instance_id}/unequip" class="inline-form">
              <input type="hidden" name="category" value="item">
              <input type="hidden" name="instance_id" value={w.row_id}>
              <button class="btn btn-inline" type="submit" title="Into {v.name}'s hold"
                      aria-label="Unmount {w.name} into {v.name}'s hold">Unmount</button>
            </form>
          {/if}
        </p>
        {#if w.crew_table.length}
          <table class="mcrew">
            <thead><tr><th>Crew</th><th>{asc ? 'Attack' : 'THAC0'}</th><th>Fires every</th></tr></thead>
            <tbody>
              {#each w.crew_table as r (r.crew)}
                <tr><td class="num">{r.crew}</td><td class="num">{r.thac0} [{signed(r.attack_bonus)}]</td><td>{r.fires_every_rounds} rounds</td></tr>
              {/each}
            </tbody>
          </table>
        {:else}
          <p class="mgear"><span class="cap">{asc ? 'Attack' : 'THAC0'}</span> {w.thac0} [{signed(w.attack_bonus)}]</p>
        {/if}
        {#if w.range}<p class="mgear"><span class="cap">Range</span> {w.range}</p>{/if}
        {#if w.damage_vs_monsters}
          <p class="mgear"><span class="cap">Damage</span> {w.damage_vs_ships} hull vs ships · {w.damage_vs_monsters} hp vs monsters</p>
        {/if}
        {#if w.notes.length}<p class="hint">{w.notes.join(' · ')}</p>{/if}
      </div>
    {/each}
    {#if v.weapon_options.length}
      <form method="post" action="{base}/vehicle/{v.instance_id}/weapon" class="inline-form mbard">
        <select name="instance_id" aria-label="Weapon to mount on {v.name}">
          {#each v.weapon_options as [iid, nm, where] (iid)}<option value={iid}>{nm} ({where})</option>{/each}
        </select>
        <button class="btn" type="submit">Mount</button>
      </form>
    {:else if !v.weapons.some((w) => !w.built_in)}
      <p class="hint">Buy a ship weapon that fits; it can be mounted from your pack or {v.name}'s hold.</p>
    {/if}
  </div>
{/snippet}
<!-- Can it move? A rubric flag when not (over capacity, no team); the load
     line shows how far over. -->
{#snippet flag(status)}
  {@const stop = stopFlag(status)}
  {#if stop}<p class="mflag" role="status">{stop}</p>{/if}
{/snippet}
{#snippet load(label, used, cap, status)}
  {#if status?.slots}
    <span class={['mload', status?.state === 'over_capacity' && 'over']}>{label} {status.slots.load}{#if status.slots.capacity != null}{' / '}{status.slots.capacity}{/if} {app.game.terms?.slots}{#if status.slots.over_by}{' · '}{status.slots.over_by} over{/if}</span>
  {:else}
    <span class={['mload', status?.state === 'over_capacity' && 'over']}>{label} {cn(used)}{#if cap != null}{' / '}{cn(cap)}{/if} cn{#if status?.over_by_cn}{' · '}{cn(status.over_by_cn)} over{/if}</span>
  {/if}
{/snippet}
<!-- Movement for the load band: struck through, 0, when it cannot move. -->
{#snippet move(book, bookMiles, status)}
  {#if status && !status.can_move}
    <div class="mstat stopped"><span class="cap">Move</span><span class="num"><s>{moveText(book)}</s> {moveText("0'")}</span></div>
    {#if bookMiles != null}<div class="mstat stopped"><span class="cap">Miles/day</span><span class="num"><s>{bookMiles}</s> 0</span></div>{/if}
  {:else}
    {@render stat('Move', moveText(status?.movement ?? book))}
    {#if (status?.miles_per_day ?? bookMiles) != null}{@render stat('Miles/day', status?.miles_per_day ?? bookMiles)}{/if}
  {/if}
{/snippet}
{#snippet remove(kind, c, name)}
  <form method="post" action="{base}/{kind}/remove" class="inline-form mremove" onsubmit={(e) => confirmRemove(e, name)}>
    <input type="hidden" name="instance_id" value={c.instance_id}>
    <button class="gbtn plain" name="mode" value="sell" disabled={c.holds > 0}
            title="Sell at half price">Sell · +{Math.floor(c.cost_gp / 2)} gp</button>
    <button class="gbtn danger" name="mode" value="drop" disabled={c.holds > 0}
            title="Let it go — no gold back"><span class="gem"></span>Release</button>
  </form>
  {#if c.holds > 0}<p class="hint">Unload {name} first — it still carries {plural(c.holds, 'thing')}{#if c.weapons?.some((w) => !w.built_in)}{' '}(unmount its weapons too){/if}.</p>{/if}
{/snippet}

{#each comp.retainers as r (r.id)}
  <Overlay id="modal-companion-{r.id}" class="mini-sheet" data-keep-open label="{r.name} — retainer">
    <div class="ov-head"><h3>{r.name}</h3><button class="x" data-close>×</button></div>
    <div class="ov-body">
      <p class="mdesc"><i>{r.descriptor}</i>{#if r.role} · {r.role}{/if}</p>
      <div class="mrow">
        {@render stepper(`${base}/retainer/${r.id}/hp`, 'Hit points', r.hp_current, r.hp_max)}
        {@render stat('AC', acText(r))}
        {@render stat(asc ? 'Attack' : 'THAC0', asc ? signed(19 - r.thac0) : r.thac0)}
        {#if r.alive}{@render check('Loyalty', r.loyalty, `retainer/${r.id}`, 'loyalty', r.name)}{:else}{@render stat('Loyalty', r.loyalty)}{/if}
      </div>
      {@render saves(r.saves)}
      {#if r.equipped && Object.keys(r.equipped).length}
        <p class="mgear"><span class="cap">Gear</span> {Object.values(r.equipped).join(' · ')}</p>
      {/if}
      <p class="mgear" data-retainer-pay><span class="cap">Pay</span> {r.terms_text}{#if r.wages_paid_gp || r.shares_paid_gp}<span class="hint"> — paid {#if r.wages_paid_gp}{r.wages_paid_gp.toLocaleString('en-GB')}gp over {r.days_paid} day{r.days_paid === 1 ? '' : 's'}{/if}{#if r.wages_paid_gp && r.shares_paid_gp}{' '}and{' '}{/if}{#if r.shares_paid_gp}{r.shares_paid_gp.toLocaleString('en-GB')}gp in shares{/if}</span>{/if}</p>
      <div class="mctl">
        <button type="button" class="gbtn mfull" onclick={() => openFull(r.id)}><span class="gem"></span>Full sheet ☞</button>
        <p class="hint">Experience, levels, loyalty, role, pay and everything {r.name} carries are on the full sheet.</p>
      </div>
    </div>
  </Overlay>
{/each}

{#each comp.animals as a (a.instance_id)}
  <Overlay id="modal-companion-{a.instance_id}" class="mini-sheet" data-keep-open label="{a.name} — {a.bond ? a.bond_noun : 'animal'}">
    <div class="ov-head">
      <h3><InlineEdit action="{base}/animal/{a.instance_id}/rename" name="name" value={a.custom_name || a.name} label="name of this {a.species.toLowerCase()}">{a.name}</InlineEdit></h3>
      <button class="x" data-close>×</button>
    </div>
    <div class="ov-body">
      {@render flag(a.status)}
      <p class="mdesc"><i>{a.species}</i>{#if a.bond}{' · '}{a.bond_noun}{/if}{#if a.load_capacity}{' · '}{@render load('load', a.load_used, a.load_capacity, a.status)}{/if}{#if bandNote(a.status)}{' · '}<span class="mband">{bandNote(a.status)}</span>{/if}</p>
      <div class="mrow">
        {@render stepper(`${base}/animal/${a.instance_id}/hp`, 'Hit points', a.hp_current, a.hp_max)}
        {@render stat('AC', acText(a))}
        {@render stat(asc ? 'Attack' : 'THAC0', asc ? signed(a.attack_bonus) : `${a.thac0} [${signed(a.attack_bonus)}]`)}
        {@render move(a.movement, a.status?.state === 'hitched' ? null : a.miles_per_day, a.status)}
        {#if a.hp_current > 0}{@render check('Morale', a.morale, `animal/${a.instance_id}`, 'morale', a.name)}{:else}{@render stat('Morale', a.morale)}{/if}
      </div>
      {@render saves(a.saves, a.hp_current > 0 ? `animal/${a.instance_id}` : '', a.name)}
      {#if a.attack_rolls?.length}
        <p class="mgear" data-testid="animal-attacks"><span class="cap">Attacks</span>
          {#each a.attack_rolls as atk, i (i)}{#if i}, {/if}{atk.text}{#if a.hp_current > 0}{' '}<button type="button" class="gbtn plain" onclick={rollFor(`animal/${a.instance_id}`, 'attack', String(i))}
              aria-label="Roll {a.name}'s {atk.name} attack">hit</button>{#if /^\d+d\d+/.test(atk.damage)}<button type="button" class="gbtn plain" onclick={rollFor(`animal/${a.instance_id}`, 'damage', String(i))}
              aria-label="Roll {a.name}'s {atk.name} damage">dmg</button>{/if}{/if}{/each}
        </p>
      {/if}
      {#if a.traits?.length}<p class="mgear"><span class="cap">{a.bond ? 'Abilities' : 'Traits'}</span> {a.traits.join(' · ')}</p>{/if}
      {#if a.owner_hp}<p class="mgear"><span class="cap">Bond</span> +{a.owner_hp} to your maximum hit points while it serves</p>{/if}
      {#if a.bond_note}<p class="hint">{a.bond_note}</p>{/if}
      {#if a.can_pull}
        <div class="mteam">
          {#if a.hitched_to_name}
            <form method="post" action="{base}/vehicle/{a.status.hitched_to}/unhitch" class="inline-form">
              <input type="hidden" name="animal_id" value={a.instance_id}>
              <span class="cap">Hitched to</span> <i>{a.hitched_to_name}</i>
              <button class="gbtn plain" type="submit">Unhitch</button>
            </form>
          {:else if a.hitch_options?.length}
            {#each a.hitch_options as o (o.instance_id)}
              <form method="post" action="{base}/vehicle/{o.instance_id}/hitch" class="inline-form">
                <input type="hidden" name="animal_id" value={a.instance_id}>
                <button class="gbtn plain" type="submit" disabled={!!o.blocked} title={o.blocked || `Hitch ${a.name} to ${o.name}`}><span class="gem"></span>Hitch to {o.name}</button>
                {#if o.blocked && o.blocked !== a.hitch_blocked}<span class="hint">{o.blocked}</span>{/if}
              </form>
            {/each}
            {#if a.hitch_blocked}<p class="hint">To hitch {a.name}, {a.hitch_blocked}.</p>{/if}
          {/if}
        </div>
      {/if}
      {@render hold('animal', a.instance_id, a.name, !a.load_capacity, a.hitched_to_name)}
      {#if a.armor_options?.length && !a.armor_id}
        <p class="hint">Barding that fits is in your pack: open it and choose <i>Put on {a.name}</i>.</p>
      {/if}
      <div class="mctl">
        {#if a.bond}
          <form method="post" action="{base}/companion/{a.instance_id}/release" class="inline-form mremove" onsubmit={(e) => confirmRelease(e, a)}>
            <button class="gbtn plain" name="died" value="0" disabled={a.holds > 0} title="It leaves your service">Dismiss</button>
            <button class="gbtn danger" name="died" value="1" disabled={a.holds > 0}
                    title={a.level_lost_on_death ? 'Its death costs you a level' : 'It has died'}><span class="gem"></span>Died</button>
          </form>
          {#if a.holds > 0}<p class="hint">Unload {a.name} first — it still carries {plural(a.holds, 'thing')}.</p>{/if}
        {:else}
          {@render remove('animal', a, a.name)}
        {/if}
      </div>
    </div>
  </Overlay>
{/each}

{#each comp.vehicles as v (v.instance_id)}
  <Overlay id="modal-companion-{v.instance_id}" class="mini-sheet" data-keep-open label="{v.name} — vehicle">
    <div class="ov-head">
      <h3><InlineEdit action="{base}/vehicle/{v.instance_id}/rename" name="name" value={v.custom_name || v.name} label="name of this {v.kind.toLowerCase()}">{v.name}</InlineEdit></h3>
      <button class="x" data-close>×</button>
    </div>
    <div class="ov-body">
      {@render flag(v.status)}
      <p class="mdesc"><i>{v.kind}</i> · {@render load('cargo', v.cargo_used, v.cargo_capacity, v.status)}</p>
      <div class="mrow">
        {@render stepper(`${base}/vehicle/${v.instance_id}/hull`, 'Hull', v.hull_current, v.hull_max)}
        {@render stat('AC', acText(v))}
        {@render move(v.movement, v.miles_per_day, v.status)}
      </div>
      {#if v.required_crew}<p class="mgear"><span class="cap">Crew</span> {v.required_crew}</p>{/if}
      {#if v.per_section}
        <form method="post" action="{base}/vehicle/{v.instance_id}/sections" class="inline-form mbard" data-reset-refused
              onsubmit={(e) => confirmResize(e, v)}>
          <label class="ctl-label">Sections (10′ × 10′)
            <input type="number" name="sections" min="1" max={v.max_sections}
                   value={v.sections} defaultValue={v.sections}></label>
          <button class="btn" type="submit">Resize</button>
          <span class="hint">{#if v.section_cost_gp}{v.section_cost_gp} gp per added section; shrinking refunds nothing.{:else}Built by hand: 1–3 days per section.{/if}</span>
        </form>
      {/if}
      {#if v.weapon_slots.length}{@render weaponry(v)}{/if}
      {#if v.status?.has_team}
        <div class="mteam">
          <p class="mgear"><span class="cap">Team</span>
            {horses(v.status.units)} of {horses(v.status.max_units)} draft-horse equivalents{#if v.status.units >= v.status.max_units} (double team){:else if v.status.units < v.status.min_units} · needs {v.required_animals}{/if}</p>
          {#each v.team as t (t.instance_id)}
            <form method="post" action="{base}/vehicle/{v.instance_id}/unhitch" class="inline-form">
              <input type="hidden" name="animal_id" value={t.instance_id}>
              <span class={[t.down && 'mdown']}>{t.name} <em>{t.species}{#if t.down} · down, pulls nothing{/if}</em></span>
              <button class="gbtn plain" type="submit" aria-label="Unhitch {t.name}">Unhitch</button>
            </form>
          {/each}
          {#each v.hitch_options as o (o.instance_id)}
            <form method="post" action="{base}/vehicle/{v.instance_id}/hitch" class="inline-form">
              <input type="hidden" name="animal_id" value={o.instance_id}>
              <button class="gbtn plain" type="submit" disabled={!!o.blocked} title={o.blocked || `Hitch ${o.name}`}><span class="gem"></span>Hitch {o.name}</button>
              <em class="hint">{o.species}{#if o.hitched_to_name} · now pulling {o.hitched_to_name}{/if}{#if o.blocked} · {o.blocked}{/if}</em>
            </form>
          {/each}
          {#if !v.team.length && !v.hitch_options.length}<p class="hint">Buy {v.required_animals} to pull it.</p>{/if}
        </div>
      {/if}
      {@render hold('vehicle', v.instance_id, v.name)}
      <div class="mctl">{@render remove('vehicle', v, v.name)}</div>
    </div>
  </Overlay>
{/each}

<!-- Company at a glance, from the Record's Combat heading: every companion's
     AC and HP/hull stepper in one card for the fight; a name opens that
     companion's own card, which comes back here when it closes. -->
{#if comp.retainers.length + comp.animals.length + comp.vehicles.length}
  <Overlay id="modal-company" class="mini-sheet company-glance" data-keep-open label="Company">
    <div class="ov-head"><h3>Company</h3><button class="x" data-close>×</button></div>
    <div class="ov-body">
      <ul class="cg">
        {#each comp.retainers as r (r.id)}
          {@render glance(r.id, r.name, r.descriptor, acText(r),
            `${base}/retainer/${r.id}/hp`, 'HP', r.hp_current, r.hp_max, `loyalty ${r.loyalty}`, r.loyalty <= 4)}
        {/each}
        {#each comp.animals as a (a.instance_id)}
          {@render glance(a.instance_id, a.name, a.species, acText(a),
            `${base}/animal/${a.instance_id}/hp`, 'HP', a.hp_current, a.hp_max,
            stopFlag(a.status) || `morale ${a.morale}`, !!stopFlag(a.status))}
        {/each}
        {#each comp.vehicles as v (v.instance_id)}
          {@render glance(v.instance_id, v.name, v.kind, acText(v),
            `${base}/vehicle/${v.instance_id}/hull`, 'Hull', v.hull_current, v.hull_max,
            stopFlag(v.status), !!stopFlag(v.status))}
        {/each}
      </ul>
    </div>
  </Overlay>
{/if}

{#snippet glance(id, name, what, ac, action, label, cur, max, note, warn)}
  <li class={['cg-row', cur === 0 && 'down']}>
    <button type="button" class="cg-name" data-modal="modal-companion-{id}">{name} <em>{what}</em> ☞</button>
    <span class="cg-ac"><span class="cap">AC</span> <span class="num">{ac}</span></span>
    <form method="post" {action} class="cg-step">
      <button name="delta" value="-1" class="mstep-b" type="submit" aria-label="{name} {label} down one">−</button>
      <span class="num cg-hp">{cur}<small>/{max}</small></span>
      <button name="delta" value="1" class="mstep-b" type="submit" aria-label="{name} {label} up one">+</button>
      <span class="cap">{label}</span>
    </form>
    <span class={['cg-note', warn && 'low']}>{note}</span>
  </li>
{/snippet}

{#if canHire}
  <Overlay id="modal-hire" label="Hire a retainer">
    <div class="ov-head"><h3>Hire a Retainer</h3><button class="x" data-close>×</button></div>
    <div class="ov-body">
      <p class="hint">Up to {comp.max_retainers} (Charisma); {comp.retainers.length} sworn. A retainer wants a fee by the day and a share of treasure (at least a half share){#if sheet.strict_mode}; under Strict Mode the referee sets their pay{/if}.</p>
      <ForHireList {sheet} {base} />
      {#key app.dataVersion}<HireRetainer {sheet} {base} bare />{/key}
      {#if app.data?.party_stash?.retainers_for_hire}
        <p class="hint" data-for-hire><a href="/campaigns/{app.data.party_stash.campaign_id}/retainers">{app.data.party_stash.retainers_for_hire} for hire in {app.data.party_stash.campaign} ☞</a></p>
      {/if}
    </div>
  </Overlay>
{/if}
