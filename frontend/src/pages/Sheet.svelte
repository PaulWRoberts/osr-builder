<script>
  // The live character sheet: a sheaf of fixed sheets (I The Record, II
  // Particulars, III Possessions, IV Grimoire for casters). Every action is a
  // form the global submit handler posts with fetch; the fresh payload
  // re-renders here, and the sheet on top stays on top.
  import { onMount, setContext, untrack } from 'svelte';
  import { money, title } from '../lib/format.js';
  import { postLine } from '../lib/acquire.js';
  import { loadText, purseText, receiptName } from '../lib/shop.js';
  import { app, coinIds, postForm } from '../lib/state.svelte.js';
  import { closeOverlay, overlay } from '../lib/overlay.svelte.js';
  import ShopFoot from '../components/ShopFoot.svelte';
  import Overlay from '../components/Overlay.svelte';
  import ShopPicker from '../components/ShopPicker.svelte';
  import Sheaf from '../components/sheaf/Sheaf.svelte';
  import RecordSheet from './sheet/RecordSheet.svelte';
  import ParticularsSheet from './sheet/ParticularsSheet.svelte';
  import PossessionsSheet from './sheet/PossessionsSheet.svelte';
  import GrimoireSheet from './sheet/GrimoireSheet.svelte';
  import LevelupChoices from './sheet/LevelupChoices.svelte';
  import SpellsDrawer from './sheet/SpellsDrawer.svelte';
  import ResearchDrawer from './sheet/ResearchDrawer.svelte';
  import PowersDrawer from './sheet/PowersDrawer.svelte';
  import SheetModals from './sheet/SheetModals.svelte';
  import InventoryModals from './sheet/InventoryModals.svelte';
  import PartyStashModals from './sheet/PartyStashModals.svelte';
  import BondModals from './sheet/BondModals.svelte';
  import CompanionSheets from './sheet/CompanionSheets.svelte';
  import RetainerSheet from './sheet/RetainerSheet.svelte';
  import StrongholdSheet from './sheet/StrongholdSheet.svelte';
  import StrongholdNew from './sheet/StrongholdNew.svelte';
  import SpecialistModals from './sheet/SpecialistModals.svelte';
  import CompanyPay from './sheet/CompanyPay.svelte';
  import DiceDock from '../components/DiceDock.svelte';

  let { data } = $props();
  const sheet = $derived(data.sheet);
  const cid = $derived(data.character_id);
  const base = $derived(`/character/${cid}`);
  // the add-coins choices: this order, the game's coins only
  const coins = $derived(coinIds());

  // The Market & Workshop drawer. Its opener may name where it starts (the
  // Grimoire's Scribe: Found or given, on spell books). A purchase says what
  // it did in the footer; closing the drawer, however, ends the visit and
  // clears its receipt (what was bought stays).
  let shopStart = $state(null);
  let shopStatus = $state('');
  let shopWasOpen = false;
  let shopBought = false;      // a buy this visit, before the page data catches up
  $effect(() => {
    const open = overlay.id === 'drawer-equip';
    if (open && !shopWasOpen) {
      const p = overlay.payload ?? {};
      shopStart = p.shop ? { intent: 'found', choice: p.shop } : { intent: 'market' };
      shopStatus = '';
      shopBought = false;
    }
    if (!open && shopWasOpen && (shopBought || untrack(() => data.shop_visit?.length))) {
      postForm(`${untrack(() => data.acquire_url)}/done`, new FormData(), { quiet: true });
    }
    shopWasOpen = open;
  });
  async function pick(line, mode) {
    shopStatus = '';
    if (mode === 'buy') shopBought = true;
    const ok = await postLine(data.acquire_url, line, mode, { inDrawer: true });
    if (ok) {
      const added = mode === 'buy' ? data.shop_visit?.at(-1) : null;
      shopStatus = added
        ? `Bought ${receiptName(added)}, ${money(added.paid_cp / 100)} gp. ${data.purse_label} ${purseText(data.purse)}.`
        : 'Added to your possessions.';
    } else {
      shopStatus = app.toasts.at(-1)?.text ?? '';
    }
    return ok;
  }
  function shopDone() {
    closeOverlay();
  }

  // A retainer's own sheaf, laid in place of the PC's. Client-side view state:
  // every retainer action 303s to this same page, which re-renders without a
  // remount, so the view survives its own posts. It pushes a history entry so
  // the browser's Back returns to the PC; a dismissed retainer drops the view.
  let retainerId = $state(null);
  let startLeaf = $state(null);
  const retainer = $derived(retainerId ? sheet.companions?.retainers.find((r) => r.id === retainerId) ?? null : null);
  function openRetainer(rid) {
    retainerId = rid;
    window.history.pushState({ aoseRetainer: rid }, '');
    window.scrollTo(0, 0);
  }
  function closeRetainer() {
    if (window.history.state?.aoseRetainer) window.history.back();
    else { retainerId = null; startLeaf = 'sheet-3'; }
  }
  setContext('companion-view', { open: openRetainer });
  // A stronghold's own sheet, the same way (PB p123-127 planner).
  let strongholdId = $state(null);
  const stronghold = $derived(strongholdId ? sheet.strongholds?.cards.find((s) => s.instance_id === strongholdId) ?? null : null);
  function openStronghold(sid) {
    strongholdId = sid;
    window.history.pushState({ aoseStronghold: sid }, '');
    window.scrollTo(0, 0);
  }
  function closeStronghold() {
    if (window.history.state?.aoseStronghold) window.history.back();
    else { strongholdId = null; startLeaf = 'sheet-3'; }
  }
  setContext('stronghold-view', { open: openStronghold });
  // A view whose stronghold or retainer is gone (removed, dismissed) falls
  // back to Possessions and drops its history entry.
  $effect(() => {
    if ((strongholdId && !stronghold) || (retainerId && !retainer)) {
      strongholdId = null;
      retainerId = null;
      startLeaf = 'sheet-3';
      window.history.replaceState(null, '');
    }
  });
  onMount(() => {
    const onPop = (event) => {
      const rid = event.state?.aoseRetainer ?? null;
      const sid = event.state?.aoseStronghold ?? null;
      if (!rid && !sid && (retainerId || strongholdId)) startLeaf = 'sheet-3';
      retainerId = rid;
      strongholdId = sid;
    };
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  });

  setContext('inv', {
    // animals a loose piece of barding (catalog id) fits and could be put on
    bardingFor(catalogId) {
      return (sheet.companions?.animals ?? [])
        .filter((a) => (a.armor_options ?? []).some(([aid]) => aid === catalogId));
    },
    // vessels a loose ship weapon (item instance id) could be mounted on
    shipsFor(instanceId) {
      return (sheet.companions?.vehicles ?? [])
        .filter((v) => (v.weapon_options ?? []).some(([iid]) => iid === instanceId));
    },
    get move_targets() { return data.move_targets; },
    get inv_move_url() { return data.inv_move_url; },
    get ammo_url_prefix() { return data.ammo_url_prefix; },
    get ammo_tracking() { return data.ammo_tracking; },
    get character_id() { return data.character_id; },
  });

  // The Grimoire page shows only when something on it can be used now
  // (`casts_now` in aose/sheet/view.py), or research has something to do: a
  // spell to research, the player's own spells or a project under way.
  const research = $derived(data.research);
  const caster = $derived(sheet.grimoire || !!(research && (research.project
    || research.custom_spells.length || research.classes.some((c) => c.spells.length))));
  const unfilled = $derived(sheet.spell_lists.reduce(
    (n, b) => n + b.levels.reduce((m, l) => m + Math.max(0, l.cap - l.used), 0), 0));
  const leaves = $derived([
    { id: 'sheet-1', label: 'The Record' },
    { id: 'sheet-2', label: 'Particulars' },
    { id: 'sheet-3', label: 'Possessions' },
    ...(caster ? [{ id: 'sheet-4', label: 'Grimoire',
      dot: unfilled ? `${unfilled} slot${unfilled === 1 ? '' : 's'} unmemorised` : null }] : []),
  ]);

  // Share address built client-side so scheme + host match how the viewer arrived.
  let origin = $state('');
  onMount(() => { origin = window.location.origin; });
  let shareInput = $state(null);
  function copyShare() {
    shareInput?.select();
    if (navigator.clipboard) navigator.clipboard.writeText(shareInput.value);
  }
  // a retainer's purse is theirs: Wealth lists only the PC's own locations
  const wealthRows = $derived(sheet.inventory_groups
    .filter((g) => g.kind !== 'retainer')
    .filter((g) => g.coins.length || g.treasure_gems.length || g.treasure_jewellery.length)
    .map((g) => ({
      label: g.label,
      coins: g.coins.map((c) => `${c.count} ${c.denom}`).join(', '),
      gems: g.treasure_gems.reduce((n, x) => n + x.stack_value, 0)
        + g.treasure_jewellery.reduce((n, x) => n + x.effective_value, 0),
    })));
</script>

<svelte:head><title>{sheet.name} — Character Sheet</title></svelte:head>

{#if retainer}
  {#key retainer.id}<RetainerSheet {data} {retainer} onback={closeRetainer} />{/key}
{:else if stronghold}
  {#key stronghold.instance_id}<StrongholdSheet {data} {stronghold} onback={closeStronghold} />{/key}
{:else}
  <Sheaf {leaves} key={cid} start={startLeaf}>
    {#snippet page(leaf)}
      {#if leaf.id === 'sheet-1'}<RecordSheet {data} />
      {:else if leaf.id === 'sheet-2'}<ParticularsSheet {data} />
      {:else if leaf.id === 'sheet-3'}<PossessionsSheet {data} />
      {:else}<GrimoireSheet {sheet} {base} group={sheet.inventory_groups.find((g) => g.kind === 'carried')} scribe={data.acquisition?.tabs?.includes('scribe') ?? true} research={data.research} />{/if}
    {/snippet}
  </Sheaf>
  <DiceDock {cid} campaign={data.roll_campaign} />
{/if}

<Overlay id="drawer-equip" kind="drawer" tag="aside" label="Market and Workshop" class="shop-drawer">
  <div class="ov-head">
    <h3>Market &amp; Workshop</h3>
    <button class="x" data-close>×</button>
  </div>
  <div class="ov-body">
    <ShopPicker catalog={data.acquisition} gold={data.gold} start={shopStart}
                onpick={pick}>
      {#snippet treasureExtra()}
        <div class="ov-section"><h4>Coins</h4>
          <form method="post" action="{base}/coins/add" data-reset>
            <label class="f"><span class="lab">Denomination</span>
              <select name="denom">{#each ['gp', 'sp', 'cp', 'ep', 'pp'].filter((d) => coins.includes(d)) as d (d)}<option value={d} selected={d === 'gp'}>{d}</option>{/each}</select>
            </label>
            <label class="f"><span class="lab">Amount</span>
              <input type="number" name="count" value="10" min="1" style="width:4rem">
            </label>
            <input type="hidden" name="loc_kind" value="carried">
            <input type="hidden" name="loc_id" value="">
            <button type="submit" class="btn solid">Add coins</button>
          </form>
        </div>
      {/snippet}
    </ShopPicker>
  </div>
  <ShopFoot purseLabel={data.purse_label} purse={data.purse} gold={data.gold}
            spent={(data.shop_visit ?? []).reduce((n, r) => n + r.paid_cp, 0) / 100}
            load={loadText(sheet, app.game)} receipt={data.shop_visit ?? []}
            returnUrl="{data.acquire_url}/return" status={shopStatus}>
    {#snippet exit()}
      <button type="button" class="gbtn shop-done" onclick={shopDone}><span class="gem"></span>Done</button>
    {/snippet}
  </ShopFoot>
</Overlay>

{#if data.sharing_available}
  <Overlay id="pop-share" kind="pop" label="Share">
    <h4>Share</h4>
    {#if data.shared}
      <p class="hint">Anyone signed in to this site with this address can read the sheet, but not change it.</p>
      <input type="text" readonly id="share-url" class="share-url" bind:this={shareInput}
             data-path="/character/{data.character_id}" value={origin ? `${origin}/character/${data.character_id}` : ''}
             aria-label="Read-only address">
      <div class="row-actions">
        <button type="button" class="gbtn plain" id="share-copy" onclick={copyShare}>Copy</button>
        <form method="post" action="{base}/share/disable"><button class="gbtn plain" type="submit" aria-pressed="true">Sharing on — turn off</button></form>
      </div>
    {:else}
      <p class="hint">Sharing is off. Turn it on to let anyone read this sheet at its address.</p>
      <form method="post" action="{base}/share/enable"><button class="gbtn" type="submit" aria-pressed="false"><span class="gem"></span>Turn sharing on</button></form>
    {/if}
  </Overlay>
{/if}

<Overlay id="modal-rules" label="Rules in play">
  <div class="ov-head"><h3>Rules in Play</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <table class="bk">
      <tbody>
        <tr><td>Encumbrance</td><td>{title(sheet.encumbrance_mode)}</td></tr>
        {#each sheet.enabled_optional_rules as r (r)}<tr><td>{r}</td><td>on</td></tr>{/each}
      </tbody>
    </table>
    {#if !sheet.enabled_optional_rules.length}<p class="hint">No optional rules — by the book.</p>{/if}
    {#if data.identity.assigned}<p><a href="/campaigns/{data.identity.campaign_id}/rules">GM rules &amp; grandfathered choices ☞</a></p>{/if}
  </div>
</Overlay>

<Overlay id="modal-wealth" label="Wealth">
  <div class="ov-head"><h3>Wealth</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <table class="bk">
      <tbody>
        {#each wealthRows as w (w.label)}
          <tr><td>{w.label}{#if w.coins}: {w.coins}{/if}{#if w.gems} · gems &amp; jewellery {w.gems} gp{/if}</td><td></td></tr>
        {/each}
        <tr class="tot"><td>Total, every location</td><td>{sheet.total_wealth_gp.toLocaleString('en-GB')} gp</td></tr>
      </tbody>
    </table>
  </div>
</Overlay>

{#if sheet.level_choices.length}
  <Overlay id="modal-levelchoices" label="Level-up choices">
    <div class="ov-head"><h3>Level-up Choices</h3><button class="x" data-close>×</button></div>
    <div class="ov-body"><LevelupChoices {sheet} characterId={cid} /></div>
  </Overlay>
{/if}

<SpellsDrawer {sheet} {base} />
{#if data.research}<ResearchDrawer research={data.research} {base} />{/if}
{#if sheet.mental_powers.length}<PowersDrawer {sheet} {base} />{/if}
<SheetModals {data} />
<InventoryModals {data} />
{#if data.party_stash}<PartyStashModals {data} />{/if}
{#if sheet.companions}<CompanionSheets {sheet} characterId={cid} inCampaign={!!data.roll_campaign} />{/if}
{#if sheet.bonds}<BondModals {sheet} characterId={cid} />{/if}
{#if sheet.strongholds}<StrongholdNew characterId={cid} />{/if}
{#if sheet.specialists}<SpecialistModals {sheet} characterId={cid} />{/if}
{#if sheet.companions?.retainers.length || sheet.specialists?.bill.rows.length}<CompanyPay {sheet} characterId={cid} />{/if}
