<script>
  // Hired specialists (PB p120-121; CC1 p25; CC2 p27): the hire picker and
  // each hire's card. Rendered beside the sheaf (never inside a
  // leaf). Forms post to /character/{id}/specialists/…; the hire form remounts
  // on every data refresh so a finished hire starts clean.
  import Overlay from '../../components/Overlay.svelte';
  import { app } from '../../lib/state.svelte.js';

  let { sheet, characterId } = $props();
  const block = $derived(sheet.specialists);
  const base = $derived(`/character/${characterId}/specialists`);
  const strict = $derived(!!sheet.strict_mode);
  const gp = (n) => `${(n ?? 0).toLocaleString('en-GB')}gp`;

  // Hire picker
  let pickId = $state();
  const pick = $derived(block.types.find((t) => t.id === (pickId ?? block.types[0]?.id)) ?? null);
  // grouped by book, in the picker's order (no Object.groupBy: older Safari)
  const groups = $derived(block.types.reduce((acc, t) => {
    const g = acc.find(([name]) => name === t.source_name);
    if (g) g[1].push(t); else acc.push([t.source_name, [t]]);
    return acc;
  }, []));
  const choices = (kind) => (kind === 'animal' ? block.animal_names : kind === 'race' ? block.race_names : []);

  // The monthly payroll lives in CompanyPay.svelte (Pay company), beside the
  // retainers' daily fees and treasure shares.
</script>

{#snippet speciality(kind, prompt, required, value, listId)}
  <label class="f"><span class="lab">{prompt}</span>
    <input name="speciality" maxlength="80" {value} required={required} list={choices(kind).length ? listId : undefined}>
  </label>
  {#if choices(kind).length}
    <datalist id={listId}>{#each choices(kind) as c (c)}<option value={c}></option>{/each}</datalist>
  {/if}
{/snippet}

<Overlay id="modal-specialist-hire" label="Hire a specialist">
  <div class="ov-head"><h3>Hire a Specialist</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    {#key app.dataVersion}
      <form method="post" action="{base}/hire" class="sp-hire">
        <label class="f"><span class="lab">Specialist</span>
          <select name="specialist_id" bind:value={pickId}>
            {#each groups as [book, types] (book)}
              <optgroup label={book}>
                {#each types as t (t.id)}<option value={t.id}>{t.name} — {t.wage_text}</option>{/each}
              </optgroup>
            {/each}
          </select>
        </label>
        {#if pick}
          <p class="hint">{pick.summary}{#if pick.page}{' '}({pick.source_name}, p{pick.page}){/if}</p>
          <label class="f"><span class="lab">How many</span><input type="number" name="count" min="1" value="1" required></label>
          <label class="f"><span class="lab">Name</span><input name="name" maxlength="80" placeholder="optional, e.g. Hulda"></label>
          {#if pick.speciality_kind}
            {@render speciality(pick.speciality_kind, pick.speciality_prompt, pick.speciality_required, '', 'sp-hire-choices')}
          {/if}
          {#if pick.projects.length}
            <label class="f"><span class="lab">For the building of</span>
              <select name="project">
                <option value="">no stronghold</option>
                {#each pick.projects as p (p.id)}<option value={p.id}>{p.name}</option>{/each}
              </select>
            </label>
          {/if}
          {#if pick.bosses.length}
            <label class="f"><span class="lab">Works under</span>
              <select name="works_under">
                <option value="">no one</option>
                {#each pick.bosses as b (b.id)}<option value={b.id}>{b.name}</option>{/each}
              </select>
            </label>
          {/if}
          {#if !strict && pick.per !== 'service'}
            <label class="f"><span class="lab">Wage each (gp)</span>
              <input type="number" name="wage_gp" min="0" placeholder={pick.wage_gp ?? ''} aria-describedby="sp-wage-hint"></label>
            <p class="hint" id="sp-wage-hint">Leave blank for the book wage.</p>
          {/if}
        {/if}
        <button class="gbtn" type="submit"><span class="gem"></span>Hire</button>
        <p class="hint">Nothing is paid now: wages are paid a month at a time, in arrears.{#if strict}{' '}Strict Mode: the referee sets any negotiated wage.{/if}</p>
      </form>
    {/key}
  </div>
</Overlay>

{#each block.rows as r (r.instance_id)}
  <Overlay id="modal-specialist-{r.instance_id}" label={r.label}>
    <div class="ov-head"><h3>{r.label}{#if r.count > 1}{' '}×{r.count}{/if}</h3><button class="x" data-close>×</button></div>
    <div class="ov-body sp-card">
      {#if !r.known}
        <p class="hint">This specialist type is no longer in the game data.</p>
      {:else}
        <p class="sp-wage"><b>{r.wage_text}</b>{#if r.count > 1}{' '}each{/if}{#if r.negotiated}{' '}(negotiated; the book says {gp(r.book_wage_gp)}){/if}
          {#if r.monthly_gp != null}{' '}· {gp(r.monthly_gp)} a month in all{/if}
          {#if r.page}<span class="hint"> — {r.source_name}, p{r.page}</span>{/if}</p>
        {#each r.text as tb (tb.text)}
          {#if tb.title}<h4>{tb.title}</h4>{/if}<p>{tb.text}</p>
        {/each}
        {#if r.capacity}<p><b>{r.capacity.count}</b> {r.capacity.label}.</p>{/if}
        {#if r.output}
          <p class="sp-output" data-testid="specialist-output">{r.output.text}{#if r.output.troops}; maintains {r.output.troops} troops{/if}.</p>
          {#if r.output.next_tier}<p class="hint">{r.output.next_tier}.</p>{/if}
        {/if}
        {#if r.helpers.length}<p>Working under them: {r.helpers.join(', ')}.</p>{/if}
        {#if r.project_name}<p>Building <b>{r.project_name}</b>: paid by the construction.</p>{/if}
        {#if r.paid_gp}<p class="hint">Paid so far: {gp(r.paid_gp)}{#if r.months_paid}{' '}over {r.months_paid} month{r.months_paid === 1 ? '' : 's'}{/if}.</p>{/if}

        <form method="post" action="{base}/{r.instance_id}/update" class="sp-edit">
          <label class="f"><span class="lab">Name</span><input name="name" maxlength="80" value={r.name}></label>
          {#if r.speciality_kind}
            {@render speciality(r.speciality_kind, r.speciality_prompt, false, r.speciality, `sp-choices-${r.instance_id}`)}
          {/if}
          <label class="f"><span class="lab">How many</span><input type="number" name="count" min="1" value={r.count} required></label>
          {#if r.bosses.length}
            <label class="f"><span class="lab">Works under</span>
              <select name="works_under" value={r.works_under ?? ''}>
                <option value="">no one</option>
                {#each r.bosses as b (b.id)}<option value={b.id}>{b.name}</option>{/each}
              </select>
            </label>
          {/if}
          {#if !strict && r.per !== 'service'}
            <label class="f"><span class="lab">Wage each (gp)</span>
              <input type="number" name="wage_gp" min="0" value={r.negotiated ? r.wage_gp : ''} placeholder={r.book_wage_gp ?? ''}></label>
          {/if}
          <label class="f"><span class="lab">Notes</span><textarea name="notes" maxlength="4000" rows="3">{r.notes}</textarea></label>
          <button class="btn" type="submit">Save</button>
        </form>

        {#if r.per !== 'month'}
          <form method="post" action="{base}/{r.instance_id}/pay-service" class="sp-service">
            <label class="f"><span class="lab">Pay for</span><input name="label" maxlength="80" placeholder="what it was for"></label>
            <label class="f"><span class="lab">gp</span><input type="number" name="gp" min="1" required value={r.wage_gp ?? ''} list="sp-prices-{r.instance_id}"></label>
            {#if r.service_prices.length}
              <datalist id="sp-prices-{r.instance_id}">{#each r.service_prices as p (p.label)}<option value={p.gp}>{p.label}</option>{/each}</datalist>
              <p class="hint">Suggested: {r.service_prices.map((p) => `${p.label} ${gp(p.gp)}`).join(' · ')}.</p>
            {/if}
            <button class="btn" type="submit">Pay</button>
          </form>
        {/if}
      {/if}
      <form method="post" action="{base}/{r.instance_id}/dismiss" class="sp-dismiss">
        {#if r.count > 1}<label class="f"><span class="lab">Dismiss how many</span><input type="number" name="count" min="1" max={r.count} value={r.count}></label>{/if}
        <button class="btn danger" type="submit">Dismiss</button>
      </form>
    </div>
  </Overlay>
{/each}
