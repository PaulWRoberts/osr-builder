<script>
  // The treasure package editor: name, note, base XP (party total), coins,
  // "Keep after awarding", and the lot — the same AcquisitionLot + ShopPicker
  // the award page uses, in the same `drawer-award-picker` overlay. The lot
  // posts as JSON in `lines`; the server re-validates every line. A line the
  // campaign's content rules have since disabled shows why, and saving refuses
  // it until it is removed.
  import { untrack } from 'svelte';
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import Overlay from '../../components/Overlay.svelte';
  import ShopPicker from '../../components/ShopPicker.svelte';
  import AcquisitionLot from '../../components/AcquisitionLot.svelte';
  import { lotLines, postedLines } from '../../lib/acquire.js';

  let { data } = $props();
  const campaign = $derived(data.campaign);
  const pkg = $derived(data.package);
  const action = $derived(pkg ? `/campaigns/${campaign.id}/packages/${pkg.id}` : `/campaigns/${campaign.id}/packages`);

  // The page remounts for each package (its path differs), so the lot can
  // start from the payload once.
  let lines = $state(lotLines(untrack(() => data.package?.lines ?? [])));
  let seq = 0;
  function pick(line) {
    lines = [...lines, { ...line, count: line.count ?? 1, identified: false, appearance: '', uid: `new-${++seq}` }];
  }
  const blocked = $derived(lines.filter((l) => l.unavailable).length);
</script>

<Shell title="{pkg ? pkg.name : 'New treasure package'} — {campaign.name}">
  <header class="campaign-heading"><h1>{pkg ? 'Edit package' : 'New package'}</h1><p>{campaign.name} · Treasure packages{#if pkg?.status === 'awarded'} · Already awarded{/if}</p></header>
  <form method="post" {action} class="campaign-award-form" data-package-form><Token csrf={data.csrf} />{#if pkg}<input type="hidden" name="revision" value={pkg.revision}>{/if}
    <div class="campaign-columns">
      <section class="group"><div class="bar">Package</div><div class="gbody campaign-form">
        <label>Name<input name="name" maxlength="120" required autocomplete="off" value={pkg?.name ?? ''} placeholder="The ogre's sack"></label>
        <label>Note (optional)<textarea name="note" rows="3" maxlength="2000" value={pkg?.note ?? ''}></textarea></label>
        <label class="campaign-check"><input type="checkbox" name="keep" value="1" checked={pkg?.keep ?? false}>Keep after awarding <span class="campaign-meta">a reusable purse; a one-off package moves to Awarded</span></label>
      </div></section>
      <section class="group"><div class="bar">{pkg?.xp ? 'Experience and coins' : 'Coins'}</div><div class="gbody campaign-form">
        {#if pkg?.xp}
          <label>Base XP (party total)<input type="number" name="xp" min="0" max="1000000000" value={pkg.xp}></label>
          <p class="campaign-notice" data-package-xp-note>Treasure XP is now worked out from what an award actually gives and earned when the party returns to base. Set this to 0 unless it is XP for something other than the treasure, or it will be counted twice.</p>
        {:else}<input type="hidden" name="xp" value="0">{/if}
        <div class="campaign-coin-fields">{#each data.denoms as denom (denom)}<label>{denom.toUpperCase()}<input type="number" name="coin_{denom}" min="0" max="1000000000" value={pkg?.coins?.[denom] ?? 0}></label>{/each}</div>
        <p class="campaign-meta">When awarded, the coins are divided as a pool; you can change that before previewing. The treasure's XP is recorded from the award itself.</p>
      </div></section>
    </div>
    <section class="group"><div class="bar">Items and treasure<span class="meta">{lines.length}</span></div><div class="gbody">
      <div class="campaign-lot" data-lot="package">
        <AcquisitionLot bind:lines catalog={data.acquisition} />
        <input type="hidden" name="lines" value={postedLines(lines)}>
      </div>
      {#if blocked}<p class="campaign-notice" data-unavailable-note>{blocked === 1 ? 'One item is' : `${blocked} items are`} no longer available under the campaign's content rules. Remove {blocked === 1 ? 'it' : 'them'} before saving.</p>{/if}
      <p class="campaign-meta">Items start unidentified, as on the award page: tick "identified" or give an appearance players see until you identify it.</p>
      <button type="button" class="btn" data-drawer="drawer-award-picker">Add items</button>
    </div></section>
    <div class="campaign-actions"><button class="btn dark">{pkg ? 'Save package' : 'Create package'}</button><a class="btn" href="/campaigns/{campaign.id}/packages">Cancel</a></div>
  </form>
</Shell>

<Overlay id="drawer-award-picker" kind="drawer" tag="aside" label="Add items to the package">
  <div class="ov-head">
    <h3>Add items to the package</h3>
    <span class="tag" data-lot-size>{lines.length} in package</span>
    <button class="x" data-close>×</button>
  </div>
  <div class="ov-body">
    <ShopPicker catalog={data.acquisition} onpick={pick} addLabel="Add to package" />
  </div>
</Overlay>
