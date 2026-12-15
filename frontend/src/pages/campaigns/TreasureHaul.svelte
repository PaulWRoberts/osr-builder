<script>
  // Record found treasure: who helped recover it (retainers too) and what it
  // is worth. Coins count at their gp value, other valuables (gems,
  // jewellery, art, a magic item sold) at the gp value you give; magic items
  // kept count only under the optional XP for magic items rule (Rules and
  // content). Posts the entries as JSON in `entries`; the server re-prices.
  import { untrack } from 'svelte';
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import XpParticipants from './XpParticipants.svelte';
  import { coinsCp, magicXp } from '../../lib/xp.js';

  let { data } = $props();
  const campaign = $derived(data.campaign);
  const haul = $derived(data.haul);
  const action = $derived(haul ? `/campaigns/${campaign.id}/xp/treasure/${haul.id}` : `/campaigns/${campaign.id}/xp/treasure`);
  const DENOMS = $derived(data.denoms);   // the campaign's game's coins
  const types = $derived(Object.fromEntries(data.magic_types.map((t) => [t.id, t])));
  let seq = 0;
  const fresh = (kind) => ({ uid: ++seq, kind, label: '', coins: {}, gp: 0, item_type: 'potion', count: 1, plus: 1, spell_levels: 1 });
  // The page remounts per haul, so its entries and participants start from the payload once.
  let entries = $state(untrack(() => (data.haul?.entries ?? []).map((e) => ({ ...fresh(e.kind), ...e }))));
  let checked = $state(untrack(() => (data.haul?.participants ?? []).filter((p) => p.present !== false).map((p) => p.key)));
  const lineXp = (e) => (e.kind === 'coins' ? Math.floor(coinsCp(e.coins) / 100)
    : e.kind === 'valuable' ? Math.max(0, Math.floor(Number(e.gp) || 0))
    : data.magic_item_xp ? magicXp(types[e.item_type], e) : 0);
  const treasureCp = $derived(entries.reduce((t, e) => t + (e.kind === 'coins' ? coinsCp(e.coins) : e.kind === 'valuable' ? 100 * Math.max(0, Math.floor(Number(e.gp) || 0)) : 0), 0));
  const magic = $derived(entries.reduce((t, e) => t + (e.kind === 'magic' ? lineXp(e) : 0), 0));
  const total = $derived(Math.floor(treasureCp / 100) + magic);
  const int = (v, min = 0) => Math.max(min, Math.floor(Number(v) || 0));
  const posted = $derived(JSON.stringify(entries.map((e) => e.kind === 'coins'
    ? { kind: 'coins', label: e.label, coins: Object.fromEntries(DENOMS.filter((d) => int(e.coins[d])).map((d) => [d, int(e.coins[d])])) }
    : e.kind === 'valuable' ? { kind: 'valuable', label: e.label, gp: int(e.gp) }
    : { kind: 'magic', label: e.label, item_type: e.item_type, count: int(e.count, 1),
        plus: types[e.item_type]?.per === 'plus' ? int(e.plus) : 0,
        spell_levels: types[e.item_type]?.per === 'spell_level' ? int(e.spell_levels) : 0 })));
  const remove = (uid) => { entries = entries.filter((e) => e.uid !== uid); };
  const per = { item: 'each', plus: 'per plus', spell_level: 'per spell level' };
</script>

<Shell title="{haul ? haul.name : 'Record treasure'} — {campaign.name}">
  <header class="campaign-heading"><h1>{haul ? 'Edit treasure' : 'Record treasure'}</h1><p>{campaign.name} · Treasure XP is pending until you return this treasure to a safe base.</p></header>
  <form method="post" {action} class="campaign-award-form" data-haul-form><Token csrf={data.csrf} />{#if haul}<input type="hidden" name="revision" value={haul.revision}>{/if}
    <div class="campaign-columns">
      <section class="group"><div class="bar">Treasure</div><div class="gbody campaign-form">
        <label>Name<input name="name" maxlength="120" required autocomplete="off" value={haul?.name ?? ''} placeholder="The goblin king's hoard"></label>
        <label>Note (optional)<textarea name="note" rows="3" maxlength="2000" value={haul?.note ?? ''}></textarea></label>
      </div></section>
      <section class="group"><div class="bar">Who helped recover it?<span class="meta">{checked.length}</span></div><div class="gbody">
        <XpParticipants participants={haul ? [...data.participants, ...haul.participants.filter((p) => p.present === false)] : data.participants} bind:checked />
        <p class="campaign-meta">Everyone here shares the XP evenly, however the treasure itself is divided. You can untick anyone who doesn't make it back when you return it.</p>
      </div></section>
    </div>
    <section class="group"><div class="bar">What was found<span class="meta">{total.toLocaleString()} XP</span></div><div class="gbody">
      {#each entries as e, i (e.uid)}
        <fieldset class="xp-entry" data-entry={e.kind}>
          <legend>{e.kind === 'coins' ? 'Coins' : e.kind === 'valuable' ? 'Valuable' : 'Magic item'}</legend>
          <div class="campaign-coin-fields">
            <label>Description<input aria-label="Treasure {i + 1} description" maxlength="200" bind:value={e.label}></label>
            {#if e.kind === 'coins'}
              {#each DENOMS as d (d)}<label>{d.toUpperCase()}<input type="number" min="0" aria-label="Treasure {i + 1} {d}" bind:value={e.coins[d]}></label>{/each}
            {:else if e.kind === 'valuable'}
              <label>Value (gp)<input type="number" min="0" aria-label="Treasure {i + 1} value" bind:value={e.gp}></label>
            {:else}
              <label>Type<select aria-label="Treasure {i + 1} type" bind:value={e.item_type}>{#each data.magic_types as t (t.id)}<option value={t.id}>{t.name} ({t.xp.toLocaleString()} XP {per[t.per]})</option>{/each}</select></label>
              {#if types[e.item_type]?.per === 'plus'}<label>Plus<input type="number" min="1" max="10" aria-label="Treasure {i + 1} plus" bind:value={e.plus}></label>{/if}
              {#if types[e.item_type]?.per === 'spell_level'}<label>Spell levels<input type="number" min="1" max="100" aria-label="Treasure {i + 1} spell levels" bind:value={e.spell_levels}></label>{/if}
              <label>Number<input type="number" min="1" aria-label="Treasure {i + 1} number" bind:value={e.count}></label>
            {/if}
          </div>
          <p class="campaign-meta">{lineXp(e).toLocaleString()} XP{#if e.kind === 'magic' && !data.magic_item_xp}{' '}(the optional XP for magic items rule is off){/if} <button type="button" class="btn" onclick={() => remove(e.uid)}>Remove</button></p>
        </fieldset>
      {:else}<p>Nothing recorded yet.</p>{/each}
      <div class="campaign-actions">
        <button type="button" class="btn" onclick={() => { entries = [...entries, fresh('coins')]; }}>Add coins</button>
        <button type="button" class="btn" onclick={() => { entries = [...entries, fresh('valuable')]; }}>Add gems, jewellery or valuables</button>
        {#if data.magic_types.length}<button type="button" class="btn" onclick={() => { entries = [...entries, fresh('magic')]; }}>Add magic item</button>{/if}
      </div>
      <p class="campaign-meta">Coins count at 1 XP per gp of their total value. A magic item the party sells instead of keeping can be recorded as a valuable at its sale price.{#if !data.magic_item_xp && data.magic_types.length}{' '}Magic items kept earn XP only under the optional rule, which you can turn on in Rules and content.{/if}</p>
      <input type="hidden" name="entries" value={posted}>
    </div></section>
    <div class="campaign-actions"><button class="btn dark" disabled={!checked.length}>{haul ? 'Save treasure' : 'Record treasure'}</button><a class="btn" href="/campaigns/{campaign.id}/xp/treasure">Cancel</a></div>
  </form>
</Shell>
