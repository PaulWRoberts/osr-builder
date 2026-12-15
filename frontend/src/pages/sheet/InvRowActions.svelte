<script>
  // Per-row actions for item / enchanted / magic rows (was inv_row_actions).
  // `equipped` is the caller's truth for whether this row occupies a slot;
  // `invPrefix` is the /inventory action prefix (or a retainer prefix).
  import { getContext } from 'svelte';
  import StackActions from './StackActions.svelte';
  import { money } from '../../lib/format.js';

  let { row, invPrefix, state, equipped = false, showRemove = true, srcId = '', movable = true } = $props();
  const inv = getContext('inv');

  const cat = $derived(row.category ?? 'item');
  const equippable = $derived(!!row.equippable);
  const hasCharges = $derived(row.charges_remaining !== undefined && row.charges_remaining !== null
    && ['carried', 'retainer', 'equipped'].includes(state));
  const moveSrc = $derived(equipped ? 'carried' : state);
  const isEquippable = $derived(equippable || cat === 'enchanted' || cat === 'magic');
  const qty = $derived(isEquippable || cat === 'enchanted' ? 1 : (row.count ?? 1));
  const costGp = $derived(row.cost_gp ?? 0);
  // Weapon condition (bend/break/destroy, repair) posts to the owner's own
  // condition route: the PC's /inventory, or a retainer's. Not in the wizard.
  const conditionUrl = $derived(
    !invPrefix.startsWith('/character/') ? null
      : invPrefix.endsWith('/inventory') ? `${invPrefix}/condition`
        : /\/retainer\/[^/]+$/.test(invPrefix) ? `${invPrefix}/inventory/condition` : null);
  const DAMAGE_LABELS = { bend: 'Bend', break: 'Break', destroy: 'Destroy' };
</script>

{#if equipped}
  <form method="post" action="{invPrefix}/unequip" class="inline-form">
    <input type="hidden" name="category" value={cat}>
    <input type="hidden" name="instance_id" value={row.instance_id}>
    <button type="submit" class="btn btn-inline">Unequip</button>
  </form>
{:else if (state === 'carried' || state === 'retainer') && equippable}
  {#if row.class_allowed ?? true}
    <form method="post" action="{invPrefix}/equip" class="inline-form">
      <input type="hidden" name="category" value={cat}>
      <input type="hidden" name="instance_id" value={row.instance_id}>
      <button type="submit" class="btn btn-inline">Equip</button>
    </form>
    {#if row.can_off_hand}
      <form method="post" action="{invPrefix}/equip" class="inline-form">
        <input type="hidden" name="category" value={cat}>
        <input type="hidden" name="instance_id" value={row.instance_id}>
        <input type="hidden" name="slot" value="off_hand">
        <button type="submit" class="btn btn-inline" disabled={!!row.off_hand_blocked}
                title={row.off_hand_blocked ? 'Off hand occupied' : undefined}>Off-hand</button>
      </form>
    {/if}
  {:else}
    <span class="muted small" title="Your class cannot use this item">Not usable</span>
  {/if}
{/if}

{#if conditionUrl && !row.destroyed}
  {#if row.damage_action}
    <form method="post" action={conditionUrl} class="inline-form">
      <input type="hidden" name="instance_id" value={row.instance_id}>
      <input type="hidden" name="op" value="damage">
      <button type="submit" class="btn btn-inline danger" title={row.damage_tip}>{DAMAGE_LABELS[row.damage_action] ?? row.damage_action}</button>
    </form>
  {/if}
  {#if row.repair_by || (row.repair_cost_gp !== null && row.repair_cost_gp !== undefined)}
    <form method="post" action={conditionUrl} class="inline-form">
      <input type="hidden" name="instance_id" value={row.instance_id}>
      <input type="hidden" name="op" value="repair">
      <button type="submit" class="btn btn-inline">{row.repair_by ? `Repair (${row.repair_by})` : `Repair (${money(row.repair_cost_gp)} gp)`}</button>
    </form>
  {/if}
{/if}

{#if hasCharges}
  <span class="muted small">Uses {row.charges_remaining} / {row.charges_max}</span>
  {#if equipped || !equippable}
    <form method="post" action="{invPrefix}/charge" class="inline-form">
      <input type="hidden" name="category" value={cat}>
      <input type="hidden" name="instance_id" value={row.instance_id}>
      <input type="hidden" name="op" value="use">
      <button type="submit" class="btn btn-inline" disabled={row.charges_remaining === 0}>Use one</button>
    </form>
  {/if}
  <form method="post" action="{invPrefix}/charge" class="inline-form">
    <input type="hidden" name="category" value={cat}>
    <input type="hidden" name="instance_id" value={row.instance_id}>
    <input type="hidden" name="op" value="reset">
    <button type="submit" class="btn btn-inline"
            title="Manual recovery or GM adjustment; follow this item's recharge rules"
            disabled={row.charges_remaining === row.charges_max}>Reset uses (GM)</button>
  </form>
{/if}

{#if movable && inv.move_targets !== undefined}
  {#if cat === 'enchanted'}
    <StackActions moveUrl={inv.inv_move_url} ref={{ category: cat, id: row.instance_id }}
                  curKind={moveSrc} curId={srcId} count={qty}
                  droppable={showRemove} sellUrl="{invPrefix}/sell" />
  {:else}
    <StackActions moveUrl={inv.inv_move_url} ref={{ category: cat, id: row.instance_id }}
                  curKind={moveSrc} curId={srcId} count={qty}
                  sellable={showRemove && costGp > 0 && (inv.sellable ?? true)}
                  droppable={showRemove}
                  consumable={showRemove && !isEquippable && cat === 'item'}
                  sellUrl="{invPrefix}/sell" consumeUrl="{invPrefix}/consume"
                  sellGp={row.sell_gp ?? costGp / 2}
                  wholeStack={row.whole_stack ?? false} unlimited={row.unlimited ?? false} />
  {/if}
{/if}
