<script>
  // Party award allocation: XP and coin splits, and one pending lot of
  // acquisition lines per recipient, filled from the shared shop picker in an
  // overlay. Each lot posts as JSON in `lines_<assignment id>` (the party
  // stash's in `lines_stash`); the server re-validates everything. XP divides
  // across the characters only; a coin pool counts the stash as one share.
  // An award made from a treasure package (`data.package`) starts as party-
  // total XP and a coin pool, with the package's lines in one lot
  // (`data.package_target`: the stash when ticked, else the first character).
  // Retainers' shares of the coins (OSE Advanced, Shares of Treasure) come off
  // the top: each is filled from its share (a pool divides by the total number
  // of shares, so 5 characters and a half-share retainer divide by 5.5) and the
  // referee may raise or lower it; only the rest is split between the
  // characters. XP is untouched: retainers' XP has its own formula.
  import { untrack } from 'svelte';
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import Overlay from '../../components/Overlay.svelte';
  import ShopPicker from '../../components/ShopPicker.svelte';
  import AcquisitionLot from '../../components/AcquisitionLot.svelte';
  import { lotLines, postedLines } from '../../lib/acquire.js';
  import XpParticipants from './XpParticipants.svelte';
  import { SHARE_TWELFTHS, SHARE_LABEL, poolSplit } from '../../lib/shares.js';

  let { data } = $props();
  const recipients = $derived(data.recipients);
  const stash = $derived(!!data.stash);
  const STASH = 'stash';  // the stash's lot key; assignment ids are uuid hex
  const count = $derived(recipients.length || 1);
  const shares = $derived(recipients.length + (stash ? 1 : 0) || 1);
  const DENOMS = $derived(data.denoms);   // the campaign's game's coins
  const pkg = $derived(data.package ?? null);
  const selected = $derived.by(() => {
    const n = recipients.length;
    const characters = `${n} selected ${n === 1 ? 'character' : 'characters'}`;
    return !stash ? characters : n ? `${characters} and the party stash` : 'The party stash';
  });

  // The page remounts for each allocation, so the package pre-fill is read once.
  const [fromPackage, packageTarget] = untrack(() => [data.package ?? null, data.package_target]);
  // Dividing a treasure recorded by hand (Treasure XP's "Divide this
  // treasure"): its coins fill the pool, and the award makes no new treasure
  // record (the server links it to the haul instead).
  const divide = untrack(() => data.divide_haul ?? null);
  let xpMode = $state(fromPackage ? 'party' : 'each');
  let xpAmount = $state(fromPackage?.xp ?? 0);
  let coinMode = $state(fromPackage || divide ? 'pool' : 'each');
  let coins = $state(Object.fromEntries(untrack(() => DENOMS).map((d) => [d, fromPackage?.coins?.[d] ?? divide?.coins?.[d] ?? 0])));
  // Odd coins in a pool: the party stash by default, or assigned by hand below.
  let oddCoins = $state('stash');
  // Every recipient's retainers; the living ones on a share take one by default.
  const hires = $derived(recipients.flatMap((r) => (r.retainers ?? []).map((ret) => ({
    ...ret, aid: r.id, employer: r.name, key: `${r.id}_${ret.id}`,
    twelfths: ret.alive ? SHARE_TWELFTHS[ret.share] ?? 0 : 0 }))));
  let retOverride = $state({});            // `${key}|${denom}` → the referee's figure
  const coinIn = (d) => Math.max(0, Math.floor(Number(coins[d]) || 0));
  const suggested = $derived(Object.fromEntries(DENOMS.map((d) => {
    const n = coinIn(d);
    const cuts = coinMode === 'pool'
      ? poolSplit(n, shares, hires.map((h) => h.twelfths)).cuts
      : hires.map((h) => Math.floor((n * h.twelfths) / 12));
    return [d, Object.fromEntries(hires.map((h, i) => [h.key, cuts[i]]))];
  })));
  const retCoins = (key, d) => retOverride[`${key}|${d}`] ?? suggested[d]?.[key] ?? 0;
  const retTaken = (d) => hires.reduce((n, h) => n + (Number(retCoins(h.key, d)) || 0), 0);
  const amount = $derived(Math.max(0, Number(xpAmount) || 0));
  const xpSummary = $derived(xpMode === 'party'
    ? `${Math.floor(amount / count)} base XP each. Assign the remaining ${amount % count} XP below.` : '');
  const coinSummary = $derived(coinMode === 'pool' ? DENOMS.map((d) => {
    const n = coinIn(d) - (hires.length ? retTaken(d) : 0);
    if (n < 0) return `${d.toUpperCase()}: the retainers' shares are more than the pool`;
    const lead = hires.length && retTaken(d) ? `${retTaken(d)} to retainers, ` : '';
    const odd = n % shares;
    const rest = !odd ? '0 left' : oddCoins === 'stash' ? `${odd} left over to the party stash` : `${odd} left to assign`;
    return `${d.toUpperCase()}: ${lead}${Math.floor(n / shares)} each, ${rest}`;
  }).join('; ') : '');

  // Pending lots: recipient id (or STASH) → lines. The picker fills the lot of
  // whoever opened it; awards arrive unidentified until the GM ticks
  // "identified". Each line can move to another recipient's lot.
  let lots = $state(fromPackage && packageTarget
    ? { [packageTarget]: lotLines(fromPackage.lines, 'package') } : {});
  let target = $state(null);
  const holders = $derived([
    ...recipients.map((r) => ({ id: r.id, label: r.name, title: r.name, notUsable: r.not_usable ?? [] })),
    ...(stash ? [{ id: STASH, label: 'Party stash', title: 'the party stash', notUsable: [] }] : []),
  ]);
  const picking = $derived(holders.find((h) => h.id === target) ?? null);
  const moveTargets = (id) => (holders.length > 1
    ? holders.filter((h) => h.id !== id).map(({ id: to, label }) => ({ id: to, label })) : []);
  function move(from, line, to) {
    lots[from] = (lots[from] ?? []).filter((l) => l.uid !== line.uid);
    lots[to] = [...(lots[to] ?? []), { ...line }];
  }
  let seq = 0;
  function pick(line) {
    if (!picking) return;
    const entry = { ...line, count: line.count ?? 1, identified: false, appearance: '', uid: ++seq };
    lots[picking.id] = [...(lots[picking.id] ?? []), entry];
  }
  const posted = (id) => postedLines(lots[id] ?? []);

  // Treasure XP (Referee's Tome p10): what this award hands out is found
  // treasure by default. Confirming records it as pending treasure, priced
  // from what actually lands; its XP goes to whoever helped recover it (not
  // necessarily who carries it) once you return it to base.
  // Finders default to the server's `default_finders` (the open session's
  // attendance, else every recipient and their XP-earning retainers).
  let treasureXp = $state(!divide);
  let finders = $state(untrack(() => data.default_finders ? [...data.default_finders] : (data.participants ?? [])
    .filter((p) => p.kind === 'character' && data.recipients.some((r) => `a:${r.id}` === p.key)).map((p) => p.key)));
</script>

<Shell title="Allocate party award — {data.campaign.name}">
  <header class="campaign-heading"><h1>Allocate award</h1><p>{data.campaign.name} · {selected}</p>{#if pkg}<p data-awarding-package>Awarding: {pkg.name}{#if pkg.lines.some((l) => l.unavailable)} · items marked unavailable must be removed before previewing{/if}</p>{/if}{#if divide}<p data-dividing>Dividing {divide.name}: this award makes no new treasure record.{#if divide.divided}{' '}It has already been divided once.{/if}</p>{/if}</header>
  <form method="post" action="/campaigns/{data.campaign.id}/awards/preview" class="campaign-award-form" data-award-form data-recipients={recipients.length}><Token csrf={data.csrf} />{#each recipients as recipient (recipient.id)}<input type="hidden" name="recipient" value={recipient.id}>{/each}{#if stash}<input type="hidden" name="stash" value="1">{/if}{#if pkg}<input type="hidden" name="package" value={pkg.id}>{/if}{#if divide}<input type="hidden" name="haul" value={divide.id}>{/if}
    <div class="campaign-columns"><section class="group"><div class="bar">Experience</div><div class="gbody campaign-form">{#if !recipients.length}<p data-xp-stash-only>The party stash can't take XP.</p>{:else}<label>Allocation<select name="xp_mode" bind:value={xpMode}><option value="each">Each selected character</option><option value="party">Party total</option><option value="individual">Individual amounts</option></select></label><label data-xp-common hidden={xpMode === 'individual'}>Base XP<input type="number" name="xp_amount" min="0" max="1000000000" bind:value={xpAmount}></label><p class="campaign-meta">Class division and prime-requisite bonuses apply separately to each character. Level-up remains manual.</p><p data-xp-summary aria-live="polite">{xpSummary}</p>{/if}</div></section>
      <section class="group"><div class="bar">Coins</div><div class="gbody campaign-form"><label>Allocation<select name="coin_mode" bind:value={coinMode}><option value="each">{stash ? 'Per recipient' : 'Per character'}</option><option value="pool">Total pool</option></select></label><div class="campaign-coin-fields">{#each data.denoms as denom (denom)}<label>{denom.toUpperCase()}<input type="number" name="coin_{denom}" min="0" max="1000000000" bind:value={coins[denom]}></label>{/each}</div><p class="campaign-meta">Denominations stay separate. A pool is divided equally.</p>
        {#if coinMode === 'pool'}<fieldset class="award-odd" data-odd-coins><legend>Odd coins go to</legend>
          <label class="campaign-check"><input type="radio" name="odd_coins" value="stash" bind:group={oddCoins}>The party stash</label>
          <label class="campaign-check"><input type="radio" name="odd_coins" value="assign" bind:group={oddCoins}>I'll assign them <span class="campaign-meta">below, per recipient</span></label>
        </fieldset>{:else}<input type="hidden" name="odd_coins" value="stash">{/if}
        {#if hires.length}
          <div class="campaign-retainer-shares" data-retainer-shares>
            <p><strong>Retainers' shares</strong> <span class="campaign-meta">{coinMode === 'pool' ? 'taken from the pool first; the rest is divided between the characters' : 'beside what each character gets'}. Filled from each retainer's share; raise or lower them.</span></p>
            {#each hires as h (h.key)}
              <div class="campaign-retainer-share" data-retainer-share={h.id}>
                <span>{h.name} <span class="campaign-meta">retainer of {h.employer} · {h.alive ? SHARE_LABEL[h.share] : 'dead'}</span></span>
                <div class="campaign-coin-fields">{#each DENOMS as d (d)}
                  {#if coinIn(d) || retOverride[`${h.key}|${d}`]}
                    <label>{d.toUpperCase()}<input type="number" name="coin_ret_{d}_{h.key}" min="0" max="1000000000"
                      value={retCoins(h.key, d)} oninput={(e) => { retOverride[`${h.key}|${d}`] = Math.max(0, parseInt(e.currentTarget.value, 10) || 0); }}></label>
                  {:else}<input type="hidden" name="coin_ret_{d}_{h.key}" value="0">{/if}
                {/each}</div>
              </div>
            {/each}
            {#if Object.keys(retOverride).length}<button type="button" class="btn" onclick={() => { retOverride = {}; }}>Back to their shares</button>{/if}
          </div>
        {/if}
        <p data-coin-summary aria-live="polite">{coinSummary}</p></div></section></div>
    {#each recipients as recipient (recipient.id)}
      <section class="group"><div class="bar">{recipient.name}<span class="meta">{recipient.display_name}</span></div><div class="gbody">
        <div class="campaign-inline"><label data-xp-individual hidden={xpMode !== 'individual'}>Base XP<input type="number" name="xp_{recipient.id}" min="0" value="0"></label><label data-xp-remainder hidden={xpMode !== 'party'}>Extra XP from remainder<input type="number" name="xp_extra_{recipient.id}" min="0" value="0"></label></div>
        <div data-coin-remainder hidden={coinMode !== 'pool' || oddCoins === 'stash'}><p class="campaign-meta">Extra coins from the pool remainder</p><div class="campaign-coin-fields">{#each data.denoms as denom (denom)}<label>{denom.toUpperCase()}<input type="number" name="coin_extra_{denom}_{recipient.id}" min="0" value="0"></label>{/each}</div></div>
        <div class="campaign-lot" data-lot={recipient.id}>
          <h3>Items and treasure</h3>
          <AcquisitionLot bind:lines={() => lots[recipient.id] ?? [], (v) => { lots[recipient.id] = v; }} catalog={data.acquisition}
                          moveTargets={moveTargets(recipient.id)} onmove={(line, to) => move(recipient.id, line, to)} />
          <input type="hidden" name="lines_{recipient.id}" value={posted(recipient.id)}>
        </div>
        <button type="button" class="btn" data-drawer="drawer-award-picker" data-add-items={recipient.id}
                onclick={() => { target = recipient.id; }}>Add items for {recipient.name}</button>
      </div></section>
    {/each}
    {#if stash}
      <section class="group" data-stash-recipient><div class="bar">Party stash<span class="meta">shared treasure</span></div><div class="gbody">
        <div data-coin-remainder hidden={coinMode !== 'pool' || oddCoins === 'stash'}><p class="campaign-meta">Extra coins from the pool remainder</p><div class="campaign-coin-fields">{#each data.denoms as denom (denom)}<label>{denom.toUpperCase()}<input type="number" name="coin_extra_{denom}_stash" min="0" value="0"></label>{/each}</div></div>
        <div class="campaign-lot" data-lot={STASH}>
          <h3>Items and treasure</h3>
          <AcquisitionLot bind:lines={() => lots[STASH] ?? [], (v) => { lots[STASH] = v; }} catalog={data.acquisition}
                          moveTargets={moveTargets(STASH)} onmove={(line, to) => move(STASH, line, to)} />
          <input type="hidden" name="lines_stash" value={posted(STASH)}>
        </div>
        <button type="button" class="btn" data-drawer="drawer-award-picker" data-add-items={STASH}
                onclick={() => { target = STASH; }}>Add items for the party stash</button>
      </div></section>
    {/if}
    {#if divide}
    <section class="group" data-treasure-xp><div class="bar">Treasure XP</div><div class="gbody campaign-form">
      <p>{divide.name} is already pending treasure: its XP waits for Back in town, so this award records nothing new.</p>
    </div></section>
    {:else}
    <section class="group" data-treasure-xp><div class="bar">Treasure XP</div><div class="gbody campaign-form">
      <label class="campaign-check"><input type="checkbox" name="treasure_xp" value="1" bind:checked={treasureXp}>Record as found treasure <span class="campaign-meta">its XP is earned when the party gets it back to base</span></label>
      {#if treasureXp}
        <label>Treasure name (optional)<input name="treasure_name" maxlength="120" placeholder={pkg?.name ?? 'The goblin hoard'}></label>
        <p>Who helped recover it?</p>
        <XpParticipants participants={data.participants ?? []} bind:checked={finders} name="treasure_participant" />
        <p class="campaign-meta">The XP is priced from what this award actually gives: 1 XP per gp of coins, gems and jewellery, and magic items under the optional rule. It is divided evenly between these characters, however the treasure itself is split. Untick this for gear that is not treasure.</p>
      {/if}
    </div></section>
    {/if}
    <section class="group"><div class="bar">Record</div><div class="gbody campaign-form"><label>Session label (optional)<input name="session_label" maxlength="120" placeholder="Session 12"></label><label>Reason (optional)<textarea name="reason" rows="2" maxlength="2000"></textarea></label><p class="campaign-meta">Awards arrive carried and unequipped. Magic items arrive unidentified unless marked otherwise: their bonuses apply, but their name, charges and powers stay hidden until you identify them from the character's campaign sheet. Found treasure grants XP through Treasure XP above.</p><button class="btn dark">Preview exact award</button><a class="btn" href="/campaigns/{data.campaign.id}/awards/new{pkg ? `?package=${pkg.id}` : ''}">Change recipients</a></div></section>
  </form>
</Shell>

<Overlay id="drawer-award-picker" kind="drawer" tag="aside" label="Add items to the award">
  <div class="ov-head">
    <h3>{picking ? `Add items for ${picking.title}` : 'Add items'}</h3>
    {#if picking}<span class="tag" data-lot-size>{(lots[picking.id] ?? []).length} in award</span>{/if}
    <button class="x" data-close>×</button>
  </div>
  <div class="ov-body">
    <ShopPicker catalog={data.acquisition} onpick={pick} addLabel="Add to award" notUsable={picking?.notUsable ?? []}
                notUsableTitle="This character's class cannot use this item" />
  </div>
</Overlay>

<style>
  .award-odd{border:0;padding:0;margin:0;display:grid;gap:4px}
  .award-odd legend{font-family:var(--sc);font-size:14.5px}
</style>
