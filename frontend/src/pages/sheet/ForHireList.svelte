<script>
  // Retainers as hireable characters (spec 2026-12-11-hireable-characters):
  // the characters this one could hire — the owner's own for-hire characters
  // and, in a campaign, the referee's offers. One that can't be hired shows
  // why instead of a Hire button. A hire carries the fee and share (the
  // referee's offers carry their own terms); in a game with wage offers
  // (Dolmenwood, DPB p135) it carries an offer, read by kind, as the quick
  // maker's does (A92).
  import { offerLabel, shareOptions } from '../../lib/shares.js';
  import { app } from '../../lib/state.svelte.js';
  let { sheet, base } = $props();
  const candidates = $derived(app.data?.hire?.candidates ?? []);
  const csrf = $derived(app.data?.campaign_csrf ?? '');
  const offers = $derived(app.game?.retainer_terms?.offers ?? []);
  const defaultOffer = $derived(app.game?.retainer_terms?.default_offer ?? offers[0]?.id ?? '');
</script>

{#if candidates.length}
  <section class="for-hire-list" aria-label="Characters for hire">
    <h4 class="cap">For hire</h4>
    <ul class="ret-for-hire">
      {#each candidates as c (c.source + c.id)}
        <li class={['ret-for-hire-row', c.refusal && 'refused']} data-testid="for-hire-{c.id}">
          <span class="ret-for-hire-name"><b>{c.name}</b> <span class="cap">{c.descriptor}</span>
            {#if c.terms_text}<span class="hint">· {c.terms_text} · the referee's</span>{/if}</span>
          {#if c.refusal}
            <span class="hint ret-refusal">{c.refusal}</span>
          {:else if c.source === 'campaign'}
            <form method="post" action="/campaigns/{c.campaign_id}/retainers/{c.id}/hire" class="inline-form">
              <input type="hidden" name="csrf" value={csrf}>
              <input type="hidden" name="character_id" value={app.data.character_id}>
              <button class="gbtn" type="submit" aria-label="Hire {c.name}"><span class="gem"></span>Hire</button>
            </form>
          {:else}
            <form method="post" action="{base}/retainer/hire" class="inline-form">
              <input type="hidden" name="record_id" value={c.id}>
              {#if offers.length && !sheet.strict_mode}<!-- Strict Mode: the default offer -->
                <label class="ctl-label">Offer <select name="offer" value={defaultOffer}
                  aria-label="Offer for {c.name}">
                  {#each offers as o (o.id)}<option value={o.id}>{offerLabel(o, !!c.monster)}</option>{/each}
                </select></label>
              {:else if !offers.length && !sheet.strict_mode}
                <label class="ctl-label">Fee <input type="number" name="wage_gp" value="1" min="0" max="1000000" style="width:4rem"> gp a day</label>
                <select name="share" aria-label="Share of treasure for {c.name}">
                  {#each shareOptions(app.game) as [v, label] (v)}<option value={v}>{label}</option>{/each}
                </select>
              {/if}
              <button class="gbtn" type="submit" aria-label="Hire {c.name}"><span class="gem"></span>Hire</button>
            </form>
          {/if}
        </li>
      {/each}
    </ul>
    <h4 class="cap">Or roll a new one</h4>
  </section>
{/if}

<style>
  .ret-for-hire { list-style: none; margin: 0 0 0.6rem; padding: 0; }
  .ret-for-hire-row { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0.3rem 0.8rem;
    padding: 0.35rem 0; border-bottom: 1px solid rgba(60, 40, 20, 0.15); }
  .ret-for-hire-row.refused .ret-for-hire-name { opacity: 0.6; }
  .ret-for-hire-name { flex: 1 1 12rem; }
  .ret-refusal { flex: 1 1 100%; margin: 0; }
</style>
