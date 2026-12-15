<script>
  // Per-item modal (was item_modal): id modal-item-<idPrefix>-<row id>.
  // `state` drives which actions show (see InvRowActions).
  import { getContext } from 'svelte';
  import Overlay from '../../components/Overlay.svelte';
  import DetailCard from '../../components/DetailCard.svelte';
  import InvRowActions from './InvRowActions.svelte';
  import { itemName, md } from '../../lib/format.js';

  let { row, state, idPrefix, urlPrefix, loadOptions = null, attack = null, srcId = '', movable = true } = $props();
  const inv = getContext('inv');
  // barding in the pack: put it straight on an animal it fits
  const steeds = $derived(state === 'carried' ? (inv?.bardingFor?.(row.id) ?? []) : []);
  // a ship weapon in the pack or a vessel's hold: mount it on a vessel it fits
  const ships = $derived(state === 'carried' || state === 'vehicle'
    ? (inv?.shipsFor?.(row.instance_id) ?? []) : []);
  const charBase = $derived(inv?.character_id ? `/character/${inv.character_id}` : '');
  // whether attack rolls spend ammo: the sheet's, absent in the wizard
  const tracking = $derived(inv?.ammo_tracking ?? null);

  const rid = $derived(row.instance_id || row.id);
  // /inventory prefix: strip a trailing /equipment (sheet) or use as-is (retainer).
  const invPrefix = $derived(urlPrefix.endsWith('/equipment')
    ? urlPrefix.replace('/equipment', '') + '/inventory' : urlPrefix);
</script>

<Overlay id="modal-item-{idPrefix}-{rid}" label={row.name}>
  <div class="ov-head"><h3>{itemName(row)}{#if row.destroyed} <span class="tag stamp">Destroyed</span>{/if}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    {#if row.detail}<DetailCard card={row.detail} extraNotes={(attack?.notes ?? []).filter((n) => !(attack?.card_notes ?? []).includes(n))} />
    {:else if row.description}<div class="prose">{@html md(row.description)}</div>{/if}
    {#if loadOptions?.length || (attack && (attack.unloaded || attack.loaded_ammo_name))}
      <div class="ov-section">
        <h4>Ammunition</h4>
        <p class="muted small" style="margin:0 0 6px">
          {#if attack && attack.unloaded}<span class="tag stamp" style="text-transform:capitalize">{attack.unloaded_label ?? 'unloaded'}</span>
          {:else if attack && attack.loaded_ammo_name}Loaded: <strong>{attack.loaded_ammo_name}</strong>{#if attack.loaded_ammo_count != null}{` (${attack.loaded_ammo_count} left)`}{/if}
          {:else}<span class="tag stamp">Unloaded</span>{/if}
        </p>
        {#if loadOptions?.length}
          <form method="post" action="{inv.ammo_url_prefix}/ammo/load" class="inline-form">
            <input type="hidden" name="weapon_instance_id" value={rid}>
            <select name="ammo_instance_id">
              {#each loadOptions as opt (opt.instance_id)}
                <option value={opt.instance_id}>{opt.name} ({opt.count})</option>
              {/each}
            </select>
            <button class="btn" type="submit">Load</button>
          </form>
          <form method="post" action="{inv.ammo_url_prefix}/ammo/unload" class="inline-form">
            <input type="hidden" name="weapon_instance_id" value={rid}>
            <button class="btn link" type="submit">Unload</button>
          </form>
        {/if}
        {#if tracking && charBase}
          <!-- the character's setting (its retainers' too), not this weapon's -->
          <form method="post" action="{charBase}/ammo/tracking" class="inline-form" data-testid="ammo-tracking">
            <input type="hidden" name="tracked" value={tracking.tracked ? '' : '1'}>
            <span class="muted small">{tracking.tracked
              ? 'Attack rolls spend a shot and need ammunition loaded.'
              : 'Attack rolls neither spend nor need ammunition.'}</span>
            {#if tracking.strict}<span class="muted small">Strict Mode keeps this on.</span>
            {:else}<button class="btn link" type="submit">{tracking.tracked ? 'Stop tracking ammunition' : 'Track ammunition'}</button>{/if}
          </form>
        {/if}
      </div>
    {/if}
    {#if steeds.length && charBase}
      <div class="ov-section">
        <h4>Barding</h4>
        <div class="row-actions">
          {#each steeds as a (a.instance_id)}
            <form method="post" action="{charBase}/animal/{a.instance_id}/armor" class="inline-form">
              <input type="hidden" name="armor_id" value={row.id}>
              <button class="btn" type="submit">Put on {a.name}{#if a.armor_id} (swap){/if}</button>
            </form>
          {/each}
        </div>
      </div>
    {/if}
    {#if ships.length && charBase}
      <div class="ov-section">
        <h4>Mount</h4>
        <div class="row-actions">
          {#each ships as v (v.instance_id)}
            <form method="post" action="{charBase}/vehicle/{v.instance_id}/weapon" class="inline-form">
              <input type="hidden" name="instance_id" value={row.instance_id}>
              <button class="btn" type="submit">Mount on {v.name}</button>
            </form>
          {/each}
        </div>
      </div>
    {/if}
    <div class="row-actions"><InvRowActions {row} {invPrefix} {state} equipped={state === 'equipped'}
      showRemove={state === 'carried' || state === 'stashed'} {srcId} {movable} /></div>
  </div>
</Overlay>
