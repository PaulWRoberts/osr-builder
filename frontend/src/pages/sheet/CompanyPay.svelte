<script>
  // Paying the company: one modal, one section per cadence, each saying who
  // it pays and how often, so a daily fee is never mistaken for a monthly wage.
  //  • Daily — retainers' fees (OSE Advanced, Retainers: Standard Rate), paid
  //    from Stashed then Carried into each retainer's purse.
  //  • Monthly — specialists' wages (PB p120-121), paid in arrears.
  //  • Treasure share — retainers' shares (Shares of Treasure): the treasure
  //    divided by the total number of shares; out of the treasure itself (into
  //    their purse) or from your coins. Strict Mode: from your coins only, as
  //    the referee hands out treasure in awards.
  // Rendered beside the sheaf; forms post to /character/{id}/retainer/pay-days,
  // …/retainer/pay-shares and …/specialists/pay-month.
  import Overlay from '../../components/Overlay.svelte';
  import { app } from '../../lib/state.svelte.js';
  import { SHARE_TWELFTHS, SHARE_LABEL, shareSplit, toTwelfths } from '../../lib/shares.js';

  let { sheet, characterId } = $props();
  const base = $derived(`/character/${characterId}`);
  const strict = $derived(!!sheet.strict_mode);
  const gp = (n) => `${(n ?? 0).toLocaleString('en-GB', { maximumFractionDigits: 2 })}gp`;
  const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;

  const retainers = $derived(sheet.companions?.retainers ?? []);
  const onFee = $derived(retainers.filter((r) => r.wage_gp > 0));
  const sharers = $derived(retainers.filter((r) => SHARE_TWELFTHS[r.share] > 0));
  // Party shares come in 1/unit: OSE halves, Dolmenwood twelfths (thirds and quarters).
  const unit = $derived(app.game?.retainer_terms?.share_unit ?? 2);
  const bill = $derived(sheet.specialists?.bill ?? null);
  const stashed = $derived(sheet.companions?.stashed_gp ?? sheet.specialists?.stashed_gp ?? 0);
  const carried = $derived(sheet.companions?.carried_gp ?? sheet.specialists?.carried_gp ?? 0);
  function source(total) {
    return { stash: Math.min(stashed, total), carried: Math.max(0, total - stashed), short: stashed + carried < total };
  }

  // Ticks start afresh on every refresh: everyone on, except the dead.
  let dayOff = $state(new Set());
  let monthOff = $state(new Set());
  let shareOff = $state(new Set());
  let days = $state(1);
  $effect(() => {
    app.dataVersion;
    dayOff = new Set(retainers.filter((r) => !r.alive).map((r) => r.id));
    shareOff = new Set(retainers.filter((r) => !r.alive).map((r) => r.id));
    monthOff = new Set();
    days = 1;
  });
  const flip = (set, id, on) => { const s = new Set(set); if (on) s.delete(id); else s.add(id); return s; };

  // Daily
  const nDays = $derived(Math.max(1, Math.floor(Number(days) || 1)));
  const dayTotal = $derived(Math.round(onFee.filter((r) => !dayOff.has(r.id)).reduce((n, r) => n + Math.round(r.wage_gp * 100) * nDays, 0)) / 100);
  const daySrc = $derived(source(dayTotal));

  // Monthly
  const monthTotal = $derived((bill?.rows ?? []).filter((r) => !monthOff.has(r.instance_id)).reduce((n, r) => n + r.total_gp, 0));
  const monthSrc = $derived(source(monthTotal));

  // Treasure share
  let treasure = $state('');
  let pcs = $state(1);
  let other = $state(0);
  let from = $state('treasure');
  const payFrom = $derived(strict ? 'purse' : from);
  const partyTwelfths = $derived(toTwelfths(Math.max(0, Math.floor(Number(pcs) || 0)), unit) + toTwelfths(other === '' ? 0 : other, unit));
  const split = $derived(shareSplit(treasure, Number.isNaN(partyTwelfths) ? 0 : partyTwelfths,
    sharers.filter((r) => !shareOff.has(r.id))));
  const shareSrc = $derived(source(split.total));
</script>

<Overlay id="modal-company-pay" label="Pay company">
  <div class="ov-head"><h3>Pay Company</h3><button class="x" data-close>×</button></div>
  <div class="ov-body pay-company">
    {#if retainers.length}
      <section class="pay-sec" data-pay="daily" aria-labelledby="pay-daily-h">
        <h4 id="pay-daily-h"><span class="pay-when">Daily</span> Retainers' fees</h4>
        {#if onFee.length}
          <form method="post" action="{base}/retainer/pay-days">
            <input type="hidden" name="subset" value="1">
            <ul class="pay-lines">
              {#each onFee as r (r.id)}
                <li><label class="pay-check"><input type="checkbox" name="retainer_id" value={r.id} checked={!dayOff.has(r.id)}
                  onchange={(e) => { dayOff = flip(dayOff, r.id, e.currentTarget.checked); }}>
                  {r.name}{#if !r.alive}{' '}<em>dead</em>{/if}</label><span class="w">{gp(r.wage_gp)} a day</span></li>
              {/each}
            </ul>
            <label class="f pay-days"><span class="lab">Days to pay</span>
              <input type="number" name="days" min="1" max="365" bind:value={days} required></label>
            <p class="hint">{plural(nDays, 'day')} for everyone ticked: {gp(dayTotal)} in all, into their own purses. Paid from Stashed coins first ({gp(daySrc.stash)}), then Carried ({gp(daySrc.carried)}).
              {#if daySrc.short}<b class="over">Not enough coin.</b>{/if}</p>
            <button class="gbtn" type="submit" disabled={!dayTotal}><span class="gem"></span>Pay {plural(nDays, 'day')}</button>
          </form>
        {:else}
          <p class="hint">No retainer has a daily fee. Set one on their sheet{#if strict}{' '}(under Strict Mode, the referee sets it){/if}.</p>
        {/if}
      </section>
    {/if}

    {#if bill?.rows.length}
      <section class="pay-sec" data-pay="monthly" aria-labelledby="pay-monthly-h">
        <h4 id="pay-monthly-h"><span class="pay-when">Monthly</span> Specialists' wages</h4>
        <form method="post" action="{base}/specialists/pay-month">
          <input type="hidden" name="subset" value="1">
          <ul class="pay-lines">
            {#each bill.rows as r (r.instance_id)}
              <li><label class="pay-check"><input type="checkbox" name="instance_id" value={r.instance_id} checked={!monthOff.has(r.instance_id)}
                onchange={(e) => { monthOff = flip(monthOff, r.instance_id, e.currentTarget.checked); }}>
                {r.label}{#if r.count > 1}{' '}×{r.count}{/if}</label><span class="w">{gp(r.total_gp)} a month</span></li>
            {/each}
          </ul>
          <p class="hint">A month for everyone ticked, in arrears: {gp(monthTotal)} in all. Paid from Stashed coins first ({gp(monthSrc.stash)}), then Carried ({gp(monthSrc.carried)}).
            {#if monthSrc.short}<b class="over">Not enough coin.</b>{/if}</p>
          <button class="gbtn" type="submit" disabled={!monthTotal}><span class="gem"></span>Pay a month</button>
        </form>
        <p class="hint">Engineers on a stronghold are paid by its construction; specialists paid by the mission or service are paid from their own card.</p>
      </section>
    {/if}

    {#if sharers.length}
      <section class="pay-sec" data-pay="share" aria-labelledby="pay-share-h">
        <h4 id="pay-share-h"><span class="pay-when">Treasure share</span> Retainers' shares</h4>
        <form method="post" action="{base}/retainer/pay-shares">
          <input type="hidden" name="subset" value="1">
          <div class="pay-row">
            <label class="f"><span class="lab">Treasure recovered (gp)</span>
              <input type="number" name="treasure_gp" min="1" bind:value={treasure} required placeholder="2750"></label>
            <label class="f"><span class="lab">Player characters</span>
              <input type="number" name="party_pcs" min="0" step="1" bind:value={pcs} required></label>
            <label class="f"><span class="lab">Other retainers' shares</span>
              <input type="number" name="party_other" min="0" step={unit === 2 ? 0.5 : 'any'} bind:value={other}></label>
          </div>
          <p class="hint">Each player character takes a full share. Count other characters' retainers as shares too ({unit === 2 ? '½ each on a half share' : '0.5 for a half share, 0.33 for a third, 0.25 for a quarter'}).</p>
          <ul class="pay-lines">
            {#each sharers as r (r.id)}
              {@const row = split.rows.find((x) => x.id === r.id)}
              <li><label class="pay-check"><input type="checkbox" name="retainer_id" value={r.id} checked={!shareOff.has(r.id)}
                onchange={(e) => { shareOff = flip(shareOff, r.id, e.currentTarget.checked); }}>
                {r.name}{#if !r.alive}{' '}<em>dead</em>{/if}</label>
                <span class="w">{SHARE_LABEL[r.share]}{#if row && split.perShare}{' '}· {gp(row.gp)}{/if}</span></li>
            {/each}
          </ul>
          <p class="hint" data-share-split>{#if split.perShare}{gp(treasure)} ÷ {split.totalShares} shares = {gp(split.perShare)} a share. The retainers take {gp(split.total)}.{:else}Enter the treasure to see each share.{/if}</p>
          {#if !strict}
            <fieldset class="pay-from"><legend class="lab">Paid</legend>
              <label class="pay-check"><input type="radio" name="source" value="treasure" bind:group={from}> out of the treasure (it goes into their purses)</label>
              <label class="pay-check"><input type="radio" name="source" value="purse" bind:group={from}> from my coins</label>
            </fieldset>
          {:else}
            <input type="hidden" name="source" value="purse">
            <p class="hint">Strict Mode: the referee hands out treasure (shares in an award). Here you pay from your own coins.</p>
          {/if}
          {#if payFrom === 'purse' && split.total}
            <p class="hint">From Stashed coins first ({gp(shareSrc.stash)}), then Carried ({gp(shareSrc.carried)}).{#if shareSrc.short}{' '}<b class="over">Not enough coin.</b>{/if}</p>
          {/if}
          <button class="gbtn" type="submit" disabled={!split.total}><span class="gem"></span>Pay shares</button>
        </form>
      </section>
    {/if}
  </div>
</Overlay>
