<script>
  // Sheet III · Possessions: everything, organised by location (as today); the
  // purse of Carried coins, wealth, the encumbrance bar, and the company.
  import { encMarks } from '../../lib/sheaf.js';
  import { speedText } from '../../lib/abilities.js';
  import { app } from '../../lib/state.svelte.js';
  import { postLine } from '../../lib/acquire.js';
  import { coinIds } from '../../lib/state.svelte.js';
  import ScrollArea from '../../components/sheaf/ScrollArea.svelte';
  import Ribbon from '../../components/sheaf/Ribbon.svelte';
  import InvPane from './InvPane.svelte';
  import CompanyList from './CompanyList.svelte';

  let { data } = $props();
  const sheet = $derived(data.sheet);
  const cid = $derived(data.character_id);
  const base = $derived(`/character/${cid}`);
  let note = $state('');
  async function addNote(event) {
    event.preventDefault();
    const text = note.trim();
    if (!text) return;
    if (await postLine(data.acquire_url, { kind: 'possession', text }, 'add')) note = '';
  }
  const groupPrefix = (g) => (g.kind === 'carried' || g.kind === 'stashed' ? g.kind : `${g.kind}-${g.id}`);
  // Everything the PC owns, wherever it is stored. A retainer's gear is theirs:
  // it lives on their own sheet (Company ☞ Full sheet), not in this list.
  const ownGroups = $derived(sheet.inventory_groups.filter((g) => g.kind !== 'retainer'));
  const isCarrier = (g) => g.kind === 'animal' || g.kind === 'vehicle';

  const DENOMS = $derived(coinIds());
  const carried = $derived(sheet.inventory_groups.find((g) => g.kind === 'carried'));
  const purse = $derived(DENOMS.map((d) => ({ denom: d, count: carried?.coins.find((c) => c.denom === d)?.count ?? 0 })));

  const enc = $derived(sheet.carried_weight_cn !== null && sheet.carried_weight_cn !== undefined);
  const fillPct = $derived(enc && sheet.max_load > 0 ? Math.min(100, (sheet.carried_weight_cn / sheet.max_load) * 100) : 0);
  const marks = $derived(encMarks(sheet.encumbrance_table?.thresholds ?? [], sheet.max_load));
  const over = $derived(sheet.movement_base === 0);
  // Slot mode: two counters (equipped, packed), each against its last band.
  const se = $derived(sheet.slot_encumbrance);
  const move = $derived(speedText(app.game, sheet.movement_base, sheet.movement_encounter));
  const terms = $derived(app.game.terms ?? {});
  const slotCounters = $derived(se ? [
    { id: 'equipped', label: terms.equipped, n: se.equipped, bands: se.equipped_bands },
    { id: 'packed', label: terms.packed, n: se.packed, bands: se.packed_bands },
  ].map((c) => {
    const max = c.bands[c.bands.length - 1];
    return { ...c, max, pct: Math.min(100, (c.n / max) * 100),
             marks: c.bands.slice(0, -1).map((b) => (b / max) * 100) };
  }) : []);
  // The state word is the engine's own current row: basic mode names the
  // treasure column, detailed mode the weight band and its movement rate.
  const encState = $derived.by(() => {
    const t = sheet.encumbrance_table;
    if (over) return 'over-encumbered';
    if (!t) return null;
    if (t.mode === 'basic') return t.columns[t.current_col]?.toLowerCase() ?? null;
    const row = t.rows.find((r) => r.is_current_row);
    if (!row) return null;
    return app.game.movement_display === 'speed'
      ? `${row.label} cn · ${app.game.terms?.movement} ${row.movements[0]}`
      : `${row.label} cn · ${row.movements[0]}′`;
  });
</script>

<div class="strip"><h1>Possessions</h1><span class="of">of <b>{sheet.name}</b></span>
  <span class="r"><button type="button" class="f hot" data-modal="modal-wealth"><span class="k">Wealth:</span><span class="v num">{sheet.total_wealth_gp.toLocaleString('en-GB')} gp ☞</span></button></span></div>
<div class="cols2">
  <div class="fcol">
    <Ribbon text="Equipment">
      {#snippet tools()}
        <button type="button" class="mini" data-drawer="drawer-equip"><span class="gem"></span>Shop</button>
      {/snippet}
    </Ribbon>
    <ScrollArea style="flex:1" label="Equipment by location">
      <div class="inv-accordion">
        {#each ownGroups as group (`${group.kind}:${group.id ?? ''}`)}
          <InvPane {group} prefix={groupPrefix(group)} open={true} meta={sheet.item_meta ?? {}} pursed
                   weighed={!se} hideEmpty={!isCarrier(group)} card={isCarrier(group) ? `modal-companion-${group.id}` : null} />
        {/each}
        {#if data.party_stash}
          <InvPane group={data.party_stash.group} prefix="party" open={true} weighed={!se}
                   meta={{ ...(sheet.item_meta ?? {}), ...data.party_stash.meta }} />
          {#if data.party_stash.possessions?.length}
            <ul class="inv-list party-possessions" aria-label="Party stash possessions">
              {#each data.party_stash.possessions as item, i (i)}
                <li><span>{item}</span>
                  <form method="post" action="{base}/inventory/move" class="rm">
                    <input type="hidden" name="category" value="possession">
                    <input type="hidden" name="item_id" value={i}>
                    <input type="hidden" name="text" value={item}>
                    <input type="hidden" name="src_kind" value="party">
                    <button type="submit" class="mini" title="Take it from the party stash">Take</button>
                  </form>
                </li>
              {/each}
            </ul>
          {/if}
          <p class="hint party-hint">Shared with everyone in {data.party_stash.campaign}. Use <i>Move to… Party stash</i> on anything you own to put it in.</p>
        {/if}
        <details class="inv-pane" data-pane-kind="other" open>
          <summary class="inv-pane-head">
            <span class="inv-pane-name">Other Possessions</span>
            <span class="inv-pane-summary">{sheet.other_possessions.length} note{sheet.other_possessions.length === 1 ? '' : 's'}</span>
          </summary>
          <div class="inv-pane-body">
            <ul class="inv-list">
              {#each sheet.other_possessions as item, i (i)}
                <li><span>{item}</span>
                  {#if data.party_stash}
                    <form method="post" action="{base}/inventory/move" class="rm">
                      <input type="hidden" name="category" value="possession">
                      <input type="hidden" name="item_id" value={i}>
                      <input type="hidden" name="text" value={item}>
                      <input type="hidden" name="dest_kind" value="party">
                      <button type="submit" class="mini" title="Put in the party stash">→ Party stash</button>
                    </form>
                  {/if}
                  <form method="post" action="{base}/possessions/remove" class="rm">
                    <input type="hidden" name="index" value={i}>
                    <button type="submit" class="x-ink" title="Remove" aria-label="Remove {item}">×</button>
                  </form>
                </li>
              {/each}
              <li class="add">
                <form onsubmit={addNote}>
                  <input type="text" bind:value={note} placeholder="Custom item (e.g. bronze key)…" aria-label="Custom item">
                  <button type="submit" class="mini"><span class="gem"></span>Add</button>
                </form>
              </li>
            </ul>
          </div>
        </details>
      </div>
    </ScrollArea>
  </div>

  <div class="fcol">
    <Ribbon text="Purse" />
    <div class="purse">
      {#each purse as c (c.denom)}
        {#if c.count > 0}
          <button type="button" class="coin" data-modal="modal-coin-carried--{c.denom}" aria-label="{c.count} {c.denom} carried">
            <span class="c num">{c.count > 9999 ? `${Math.floor(c.count / 1000)}k` : c.count}</span><span class="cap">{c.denom}</span></button>
        {:else}
          <span class="coin empty"><span class="c num">—</span><span class="cap">{c.denom}</span></span>
        {/if}
      {/each}
    </div>
    <p class="hint purse-note">Carried coins — the ones the shop spends. Treasure elsewhere is listed by its location.</p>

    {#if se}
      <button type="button" class={['enc', 'hot', over && 'over']} data-modal="modal-slot-encumbrance" data-testid="slot-box">
        {#each slotCounters as c (c.id)}
          <span class="f"><span class="k">{c.label}:</span><span class="v" data-testid="slot-{c.id}"><span class="num">{c.n}</span> / {c.max}</span></span>
          <span class="encbar"><i style="width:{c.pct.toFixed(1)}%"></i>{#each c.marks as m (m)}<b style="left:{m}%"></b>{/each}</span>
        {/each}
        <span class="hint">{app.game.movement_display === 'speed' ? move.encounter : move.explore}</span>{#if over}{' · '}<span class="over">Over-encumbered — drop or stash items to move.</span>{/if}
      </button>
    {:else if enc}
      <button type="button" class={['enc', 'hot', over && 'over']} data-modal={sheet.encumbrance_table ? 'modal-encumbrance' : undefined}>
        <span class="f"><span class="k">Encumbrance:</span><span class="v"><span class="num">{sheet.carried_weight_cn.toLocaleString('en-GB')}</span> cn carried{#if encState}{' — '}<i>{encState}</i>{/if}</span></span>
        <span class="encbar"><i style="width:{fillPct.toFixed(1)}%"></i>{#each marks as m (m.cn)}<b style="left:{m.pct}%"></b>{/each}</span>
        <span class="marks">{#each marks as m (m.cn)}<span style="left:{m.pct}%">{m.cn}</span>{/each}<span class="max">{sheet.max_load.toLocaleString('en-GB')} max</span></span>
        {#if over}<span class="over">Over-encumbered — drop or stash items to move.</span>{/if}
      </button>
    {/if}

    {#if sheet.companions || sheet.bonds || sheet.strongholds || sheet.specialists}
      <Ribbon text="Company" style="margin-top:10px">
        {#snippet tools()}
          {#if sheet.retainer_class_options?.length && sheet.companions}
            {#if sheet.companions.retainers.length < sheet.companions.max_retainers}
              <button type="button" class="mini" data-modal="modal-hire"><span class="gem"></span>Hire retainer</button>
            {:else}
              <span class="mini muted" title="Charisma {sheet.abilities.find((a) => a.ability === 'CHA')?.score} allows {sheet.companions.max_retainers} retainer{sheet.companions.max_retainers === 1 ? '' : 's'}">Hire retainer · at Charisma limit</span>
            {/if}
          {/if}
          {#if sheet.bonds}
            <button type="button" class="mini" data-modal="modal-bond"><span class="gem"></span>Companions</button>
          {/if}
          {#if sheet.specialists}
            <button type="button" class="mini" data-modal="modal-specialist-hire"><span class="gem"></span>Hire specialist</button>
          {/if}
          {#if sheet.companions?.retainers.length || sheet.specialists?.bill.rows.length}
            <button type="button" class="mini" data-modal="modal-company-pay"><span class="gem"></span>Pay company</button>
          {/if}
          {#if sheet.strongholds}
            <button type="button" class="mini" data-modal="modal-stronghold-new"><span class="gem"></span>Plan a stronghold</button>
          {/if}
        {/snippet}
      </Ribbon>
      <ScrollArea style="flex:1" label="Company">
        <CompanyList {sheet} />
      </ScrollArea>
    {/if}
  </div>
</div>
