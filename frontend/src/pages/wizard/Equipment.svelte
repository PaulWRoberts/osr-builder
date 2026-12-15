<script>
  // Starting gold, the carried/stashed box with its item modals, each animal
  // or vehicle bought here (its load, and a sell-back), and the shop.
  import { setContext } from 'svelte';
  import ShopPicker from '../../components/ShopPicker.svelte';
  import ShopFoot from '../../components/ShopFoot.svelte';
  import { postLine } from '../../lib/acquire.js';
  import { money } from '../../lib/format.js';
  import { gearSummary, purseText, receiptName } from '../../lib/shop.js';
  import { app } from '../../lib/state.svelte.js';
  import KitPanel from './KitPanel.svelte';
  import InvPane from '../sheet/InvPane.svelte';
  import ItemModal from '../sheet/ItemModal.svelte';
  import ContainerModal from '../sheet/ContainerModal.svelte';

  let { data } = $props();
  const wizUrl = $derived(`/wizard/${data.draft_id}`);
  setContext('inv', {
    get move_targets() { return data.move_targets; },
    get inv_move_url() { return data.inv_move_url; },
    get ammo_url_prefix() { return data.ammo_url_prefix; },
    get character_id() { return data.draft_id; },
    // With buying off (DW p19's optional rule) there is nothing to sell for.
    get sellable() { return data.gear?.buying ?? true; },
  });
  const key = (row) => row.instance_id || row.id;
  // two mules are two groups: key and prefix by kind and id
  const gkey = (g) => `${g.kind}:${g.id ?? ''}`;
  const isCarrier = (g) => g.kind === 'animal' || g.kind === 'vehicle';
  const prefix = (g) => (isCarrier(g) ? `${g.kind}-${g.id}` : g.kind);
  const priceOf = (g) => data.companions?.find((c) => c.kind === g.kind && c.id === g.id) ?? null;
  // Buying equipment can be an optional rule (DW p19): off, there is no shop.
  const buying = $derived(data.gear?.buying ?? true);
  const inCampaign = $derived(!!data.draft?.campaign_id);
  const gear = $derived(gearSummary(data.inventory_groups));
  // "Arrange gear" opens today's inventory panes in place (the item cards).
  let arranging = $state(false);
  let status = $state('');
  async function pick(line, mode) {
    status = '';
    const ok = await postLine(data.acquire_url, line, mode);
    const added = ok ? data.receipt?.at(-1) : null;
    status = added ? `Bought ${receiptName(added)}, ${money(added.paid_cp / 100)} gp. ${data.purse_label} ${purseText(data.purse)}.`
      : ok ? '' : (app.toasts.at(-1)?.text ?? '');
    return ok;
  }
</script>

{#snippet sellBack(group)}
  {@const c = priceOf(group)}
  {#if c}
    <form method="post" action={data.companion_remove_url} class="row-actions companion-sell" data-companion={group.id}>
      <input type="hidden" name="kind" value={group.kind}>
      <input type="hidden" name="instance_id" value={group.id}>
      <button type="submit" class="btn" name="mode" value="sell" title="Sell at half price"
              aria-label="Sell {group.label} at half price">Sell · +{Math.floor(c.cost_gp / 2)} gp</button>
      <button type="submit" class="btn danger" name="mode" value="drop" title="Let it go — no gold back"
              aria-label="Release {group.label}">Release</button>
      <span class="muted small">Anything it carries comes back to Carried.</span>
    </form>
  {/if}
{/snippet}

<h2>Equipment</h2>

{#each data.equipment_notices ?? [] as notice (notice)}
  <p class="muted small" role="status">{notice}</p>
{/each}

{#if data.gear && data.gear.options.length === 1}
  <!-- One method offered (buying is off): its name, and no choice. -->
  <p class="gear-choice">Starting equipment:
    <strong>{data.gear.options[0].name}</strong>{data.gear.options[0].page ? ` (${data.gear.options[0].page})` : ''}</p>
{:else if data.gear}
  <!-- Kit or buy, offered up front as two choices (CC2 p16): the kit is the
       quick road for a new player; buying is the classic 3d6 x 10 gp shop. -->
  <form method="post" action="{wizUrl}/gear-method" class="gear-choice gear-cards">
    <fieldset>
      <legend>Starting equipment</legend>
      <div class="gear-card-row">
        {#each data.gear.options as o (o.id)}
          {@const current = !data.gear.must_choose && o.id === data.gear.method}
          <button type={current ? 'button' : 'submit'} name="method" value={o.id}
                  class={['gbtn', 'gear-card', current && 'on']} aria-pressed={current ? 'true' : 'false'}
                  disabled={data.gear.locked && !current}>
            <span class="gem"></span><span class="gear-card-name">{o.name}{#if current}<span class="gear-card-tick" aria-hidden="true"> ✓</span>{/if}</span>
            <span class="gear-card-hint">{o.hint}{o.page ? ` (${o.page})` : ''}</span>
          </button>
        {/each}
      </div>
    </fieldset>
    {#if data.gear.locked}<p class="muted small"><span class="seal" title="Locked in Strict Mode"></span> Locked in Strict Mode.</p>
    {:else if data.gear.must_choose}<p class="muted small">Choose one to begin.</p>
    {:else}<p class="muted small">Switching starts the equipment step again.</p>{/if}
  </form>
{/if}

{#if data.kit}
  <KitPanel kit={data.kit} {wizUrl} />
{/if}

{#if (data.kit && !data.kit.applied) || data.gear?.must_choose}
  <!-- nothing to buy until the kit is applied / a method is chosen -->
{:else if !data.gold_rolled}
  <p class="muted">Roll your starting gold (<strong>3d6 &times; 10 gp</strong>),
     then buy what you need from the shop.</p>
  <form method="post" action="{wizUrl}/equipment/roll-gold" class="inline-form">
    <button type="submit" class="primary">Roll starting gold</button>
  </form>
{:else}
  {#if buying}
    <p class="muted">
      {#if data.gold_locked}Your starting gold is fixed.{:else}Your starting gold
      can still be re-rolled until you buy something.{/if}
      {#if data.purse_note}{data.purse_note}{/if}
      Buy what you need from the shop below.
    </p>
  {/if}
  {#if !data.gold_locked}
    <form method="post" action="{wizUrl}/equipment/roll-gold" class="inline-form">
      <button type="submit">Re-roll gold</button>
    </form>
  {/if}

  {#if !buying && data.gear}
    <p class="shop-banner" data-testid="no-shop-banner"><b>No shop at creation.</b>
      {data.purse_note ?? ''} It is yours to spend from your sheet’s Market once play begins.
      {inCampaign ? 'Your referee can allow buying at creation in the campaign’s rules.'
        : 'To shop now, allow buying at creation in the Rules step.'}</p>
  {/if}

  <div class={['equip-layout', buying && 'with-shop']}>
    {#if buying}
      <div class="equip-shop">
        <ShopPicker catalog={data.acquisition} gold={data.gold} onpick={pick} />
      </div>
    {/if}
    <aside class="equip-gear" aria-labelledby="gear-head">
      <h3 id="gear-head">Your gear</h3>
      {#if gear.length}
        <dl class="gear-lines">
          {#each gear as line (line.key)}<dt>{line.label}</dt><dd>{line.text}</dd>{/each}
        </dl>
      {:else}
        <p class="hint">Nothing yet.</p>
      {/if}
      {#if data.inventory_groups?.length}
        <button type="button" class="mini" aria-expanded={arranging ? 'true' : 'false'} aria-controls="arrange-gear"
                onclick={() => { arranging = !arranging; }}><span class="gem"></span>{arranging ? 'Done arranging' : 'Arrange gear'}</button>
      {/if}
    </aside>
  </div>

  {#if data.inventory_groups?.length}
    <div class="inv-accordion" id="arrange-gear" hidden={!arranging && buying} style="margin:12px 0 16px">
      {#each data.inventory_groups as group (gkey(group))}
        <InvPane {group} prefix={prefix(group)} open={group.kind !== 'stashed'} manageTreasure={false}
                 weighed={data.draft?.ruleset?.encumbrance !== 'slots'} />
        {#if isCarrier(group)}{@render sellBack(group)}{/if}
      {/each}
    </div>

    {#each data.inventory_groups as group (gkey(group))}
      {#each group.loose as row (key(row))}
        <ItemModal {row} state={group.kind} idPrefix={prefix(group)} urlPrefix={data.target_url_prefix}
                   srcId={isCarrier(group) ? group.id : ''} />
      {/each}
      {#each group.equipped_attacks.filter((r) => r.manageable_item_id) as row (row.manageable_item_id)}
        <ItemModal {row} state="equipped" idPrefix="equipped" urlPrefix={data.target_url_prefix} />
      {/each}
      {#each group.containers as c (c.instance_id)}
        <ContainerModal {c} {group} urlPrefix={wizUrl} />
        {#each c.contents as row (key(row))}
          <ItemModal {row} state="container" idPrefix="container-{c.instance_id}" urlPrefix={data.target_url_prefix} srcId={c.instance_id} />
        {/each}
      {/each}
    {/each}
  {/if}

  <!-- Pinned to the foot of the window while the shop scrolls: the purse,
       what was spent, the receipt, and the way on. -->
  <form method="post" action="{wizUrl}/equipment" id="equip-next" hidden></form>
  <div class="equip-foot">
    {#if buying}
      <ShopFoot purseLabel={data.purse_label} purse={data.purse} gold={data.gold} spent={data.spent_gp}
                receipt={data.receipt ?? []} returnUrl={data.receipt_return_url} receiptTitle="Bought so far"
                emptyText="Nothing bought yet. Anything you buy can go back for its full price until you finish."
                {status}>
        {#snippet exit()}<button type="submit" form="equip-next" class="primary">Next: Review &rarr;</button>{/snippet}
      </ShopFoot>
    {:else}
      <div class="shop-foot-bar"><button type="submit" form="equip-next" class="primary">Next: Review &rarr;</button></div>
    {/if}
  </div>
{/if}
