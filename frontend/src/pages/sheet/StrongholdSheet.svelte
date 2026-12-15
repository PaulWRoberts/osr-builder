<script>
  // A stronghold's own sheet, laid in place of the PC's (Sheet.svelte owns the
  // switch, as for a retainer). One leaf: the plan's lines and the form to add
  // to it, the settings, and the reckoning (PB p123-127: value, price, days,
  // engineers). Every action posts to /character/{id}/stronghold/{sid}/…; the
  // 303 back to the PC's sheet re-renders this view in place.
  import Sheaf from '../../components/sheaf/Sheaf.svelte';
  import Ribbon from '../../components/sheaf/Ribbon.svelte';
  import ScrollArea from '../../components/sheaf/ScrollArea.svelte';

  let { data, stronghold, onback } = $props();
  const pc = $derived(data.sheet);
  const block = $derived(pc.strongholds);
  const cat = $derived(block.catalog);
  const st = $derived(stronghold);
  const est = $derived(st.estimate);
  const base = $derived(`/character/${data.character_id}/stronghold/${st.instance_id}`);
  const plan = $derived(st.status === 'plan');
  const strict = $derived(!!pc.strict_mode);
  const leaves = [{ id: 'sh-1', label: 'The Stronghold' }];

  const gp = (n) => `${(n ?? 0).toLocaleString('en-GB')}gp`;
  const KINDS = [
    ['structure', 'Structure from the table'],
    ['tower', 'Designed tower or bastion'],
    ['run', 'Castle wall or moat'],
    ['delving', 'Subterranean delving'],
    ['interior', 'Interior feature'],
    ['other', "Other (referee's price)"],
  ];
  let kind = $state('structure');
  // undefined (not ''): a bound select then takes its first option rather
  // than showing a blank choice that posts nothing.
  let runId = $state();
  const kinds = $derived(KINDS.filter(([k]) => k !== 'interior' || st.interior === 'detailed'));
  // Interior lines go when the interior stops being itemised: fall back.
  $effect(() => { if (!kinds.some(([k]) => k === kind)) kind = 'structure'; });
  const isWall = $derived((runId ?? cat.runs[0]?.id) === cat.wall_id);
  let featureId = $state();
  const feature = $derived(cat.interior_features.find((f) => f.id === (featureId ?? cat.interior_features[0]?.id)));
  const confirmRemove = (event) => {
    if (!confirm(`Remove ${st.name}? Its plan and notes are deleted.`)) event.preventDefault();
  };
  const status = $derived(st.status);
  const b = $derived(st.begin);
  const pr = $derived(st.progress);
  const c = $derived(st.construction);
  const confirmAbandon = (event) => {
    if (!confirm(`Abandon building ${st.name}? Nothing paid is refunded, and the engineers are dismissed.`)) event.preventDefault();
  };
  const confirmRecord = (event) => {
    if (!confirm(`Record ${st.name} as built? No gold is paid, and the plan can no longer change.`)) event.preventDefault();
  };
</script>

{#snippet strip()}
  <div class="strip ret-strip">
    <h1>{st.name}</h1>
    <span class="of">{({ plan: 'Plan', approved: 'Approved', building: 'Building', complete: 'Built' })[status]} · {st.site === 'town' ? 'in a town' : 'in the wilderness'} · stronghold of <b>{pc.name}</b></span>
    <span class="r"><button type="button" class="mini" onclick={onback}><span class="gem"></span>☜ Back to {pc.name}</button></span>
  </div>
{/snippet}

{#snippet sizeFields(line)}
  {#if line.kind === 'structure' || line.kind === 'tower' || line.kind === 'interior'}
    <label class="sh-f">Count<input type="number" name="count" min="1" value={line.fields.count} required></label>
  {/if}
  {#if line.kind === 'tower'}
    <label class="sh-f">Base ′<input type="number" name="diameter_ft" min="10" step="10" value={line.fields.diameter_ft} required></label>
    <label class="sh-f">Height ′<input type="number" name="height_ft" min="10" step="10" value={line.fields.height_ft} required></label>
  {:else if line.kind === 'run'}
    <label class="sh-f">Length ′<input type="number" name="length_ft" min="10" step="10" value={line.fields.length_ft} required></label>
    {#if line.fields.height_ft != null}<label class="sh-f">Height ′<input type="number" name="height_ft" min="20" max="60" step="10" value={line.fields.height_ft} required></label>{/if}
  {:else if line.kind === 'delving'}
    <label class="sh-f">Sections<input type="number" name="sections" min="1" value={line.fields.sections} required></label>
  {:else if line.kind === 'other'}
    <label class="sh-f">gp<input type="number" name="cost_gp" min="0" value={line.fields.cost_gp} required></label>
  {/if}
{/snippet}

{#snippet lines()}
  <ul class="lines sh-lines" aria-label="The plan">
    {#each st.lines as line (line.line_id)}
      <li class={[!line.counts && 'spent']}>
        <span class="sh-what">{line.label}{#if line.detail}<em> · {line.detail}</em>{/if}
          {#if !line.counts}<em> · counts only with the detailed interior</em>{/if}</span>
        <span class="w">{#if line.cost_gp == null}—{:else if line.discounted_gp !== line.cost_gp}<s>{gp(line.cost_gp)}</s> {gp(line.discounted_gp)}{:else}{gp(line.cost_gp)}{/if}</span>
        {#if plan}
          <details class="sh-edit">
            <summary class="mini" aria-label="Edit {line.label}"><span class="gem"></span>Edit</summary>
            <form method="post" action="{base}/line/{line.line_id}/update" class="sh-row">
              {@render sizeFields(line)}
              <button class="btn" type="submit">Save</button>
            </form>
            <form method="post" action="{base}/line/{line.line_id}/remove" class="sh-row">
              <button class="btn danger" type="submit">Remove line</button>
            </form>
          </details>
        {/if}
      </li>
    {:else}
      <li class="empty">nothing planned yet — add structures below</li>
    {/each}
  </ul>
{/snippet}

{#snippet addForm()}
  <form method="post" action="{base}/line/add" class="sh-add">
    <label class="sh-f sh-kind">Add<select name="kind" bind:value={kind}>
      {#each kinds as [k, label] (k)}<option value={k}>{label}</option>{/each}
    </select></label>
    {#if kind === 'structure'}
      <label class="sh-f sh-wide">Structure<select name="structure_id">
        {#each cat.structures as s (s.id)}<option value={s.id}>{s.name} — {gp(s.cost_gp)}</option>{/each}
      </select></label>
      <label class="sh-f">Count<input type="number" name="count" min="1" value="1" required></label>
    {:else if kind === 'tower'}
      <label class="sh-f">Base ′<input type="number" name="diameter_ft" min="10" step="10" value="20" required></label>
      <label class="sh-f">Height ′<input type="number" name="height_ft" min="10" step="10" value="30" required></label>
      <label class="sh-f">Count<input type="number" name="count" min="1" value="1" required></label>
      <label class="sh-check"><input type="checkbox" name="bastion" value="true"> Bastion (half)</label>
      <p class="hint sh-hint">Each 10′ up to the base diameter: 200gp × diameter; above it 400gp × diameter; at most twice the diameter high (p126).</p>
    {:else if kind === 'run'}
      <label class="sh-f sh-wide">What<select name="structure_id" bind:value={runId}>
        {#each cat.runs as s (s.id)}<option value={s.id}>{s.name}</option>{/each}
      </select></label>
      <label class="sh-f">Length ′<input type="number" name="length_ft" min="10" step="10" value="100" required></label>
      {#if isWall}<label class="sh-f">Height ′<input type="number" name="height_ft" min={cat.wall.base_height_ft} max={cat.wall.max_height_ft} step="10" value={cat.wall.base_height_ft} required></label>{/if}
    {:else if kind === 'delving'}
      <label class="sh-f">Sections<input type="number" name="sections" min="1" value="1" required></label>
      <p class="hint sh-hint">One section is 10′ × 10′ × 10′ (100 sq ft): {gp(cat.delving?.cost_gp)} each.</p>
    {:else if kind === 'interior'}
      <label class="sh-f sh-wide">Feature<select name="feature_id" bind:value={featureId}>
        {#each cat.interior_features as f (f.id)}<option value={f.id}>{f.name} — {gp(f.cost_gp)}</option>{/each}
      </select></label>
      <label class="sh-f">Count<input type="number" name="count" min="1" value="1" required></label>
      {#if feature?.can_be_secret}<label class="sh-check"><input type="checkbox" name="secret" value="true"> Secret (5×)</label>{/if}
    {:else}
      <label class="sh-f sh-wide">What<input name="label" maxlength="80" required placeholder="e.g. the old mill, bought"></label>
      <label class="sh-f">gp<input type="number" name="cost_gp" min="0" value="0" required></label>
    {/if}
    <button class="gbtn" type="submit"><span class="gem"></span>Add to the plan</button>
  </form>
{/snippet}

{#snippet reckoning()}
  <dl class="sh-ledger" aria-label="The reckoning">
    <dt>Structures</dt><dd class="num">{gp(est.structures_gp)}</dd>
    {#if est.town_discount_gp}<dt>Building in a town</dt><dd class="num">− {gp(est.town_discount_gp)}</dd>{/if}
    <dt>Interior{st.interior === 'simple' ? ' (+25%)' : st.interior === 'detailed' ? ' (detailed)' : ' (none)'}</dt><dd class="num">{gp(est.interior_gp)}</dd>
    {#if est.other_gp}<dt>Other</dt><dd class="num">{gp(est.other_gp)}</dd>{/if}
    <dt class="sum">Value</dt><dd class="num sum">{gp(est.value_gp)}</dd>
    <dt class="sum">Price{#if est.in_favour_applies}{' '}({est.price_condition}: × {est.price_factor}){/if}</dt><dd class="num sum" data-testid="stronghold-price">{gp(est.price_gp)}</dd>
    <dt>Time to build</dt><dd class="num">{est.days.toLocaleString('en-GB')} day{est.days === 1 ? '' : 's'}{#if est.months}{' '}({est.months} month{est.months === 1 ? '' : 's'}){/if}</dd>
    <dt>Engineers</dt><dd class="num">{#if est.engineers_waived}waived{:else}{est.engineers} × {gp(est.engineer_wage_gp)} a month{/if}</dd>
    {#if est.engineer_wages_gp}<dt>Engineers' wages</dt><dd class="num">{gp(est.engineer_wages_gp)}</dd>{/if}
    <dt class="sum">Outlay</dt><dd class="num sum">{gp(est.outlay_gp)}</dd>
  </dl>
  <p class="hint">Time and engineers come from the value; the price is what you pay. One day per 500gp, one engineer per 100,000gp (p124).</p>
  {#if block.below_level}<p class="hint sh-warn">{block.below_level}</p>{/if}
{/snippet}

{#snippet settings()}
  <form method="post" action="{base}/settings" class="sh-settings">
    <input type="hidden" name="fields" value="name"><input type="hidden" name="fields" value="site_note">
    {#if plan}
      <input type="hidden" name="fields" value="site"><input type="hidden" name="fields" value="interior">
      {#if block.discount?.reached}<input type="hidden" name="fields" value="in_favour">{/if}
      {#if !strict}<input type="hidden" name="fields" value="engineers_waived">{/if}
    {/if}
    <label class="sh-f sh-wide">Name<input name="name" maxlength="80" value={st.name} required></label>
    {#if plan}
      <label class="sh-f">Site<select name="site" value={st.site}>
        <option value="wilderness">Wilderness</option><option value="town">Town (stone −60%, wood −80%)</option>
      </select></label>
      <label class="sh-f">Interior<select name="interior" value={st.interior}>
        <option value="simple">Simple (+25%)</option><option value="detailed">Detailed (itemised)</option><option value="none">None</option>
      </select></label>
      <p class="hint sh-hint">Civilian buildings already include stairs, doors, floors and roof: choose <i>None</i> for a plain house or shop.</p>
      {#if block.discount}
        <label class="sh-check"><input type="checkbox" name="in_favour" value="true" checked={st.in_favour} disabled={!block.discount.reached}>
          {block.discount.class_name}: {block.discount.price_condition} (× {block.discount.price_factor}){#if !block.discount.reached}{' '}— from {block.discount.level}th level{/if}</label>
      {/if}
      <label class="sh-check" title={strict ? 'Strict Mode: only the referee waives engineers. Changing the plan clears the waiver.' : 'Changing the plan clears the waiver.'}><input type="checkbox" name="engineers_waived" value="true" checked={st.engineers_waived} disabled={strict}> Engineers waived by the referee</label>
    {/if}
    <label class="sh-f sh-wide">Site note<input name="site_note" maxlength="400" value={st.site_note} placeholder="where it stands; whose permission"></label>
    <button class="gbtn" type="submit"><span class="gem"></span>Save</button>
  </form>
{/snippet}

{#snippet beginForms(canBegin = true, canBuy = true)}
  {#if canBegin}
  <form method="post" action="{base}/begin" class="sh-begin">
    <p>Price <b>{gp(b.price_gp)}</b>, paid now
      {#if b.affordable}from Stashed {gp(b.from_stashed_gp)}{#if b.from_carried_gp}{' '}and Carried {gp(b.from_carried_gp)}{/if}.
      {:else}<b class="over">— not enough coin in Stashed and Carried.</b>{/if}</p>
    {#if b.engineers_required}
      {#if b.engineers_short}
        <label class="sh-check"><input type="checkbox" name="hire_engineers" value="true" checked>
          Hire {b.engineers_short} engineer{b.engineers_short === 1 ? '' : 's'} at {gp(b.engineer_wage_gp)} a month</label>
      {/if}
      <p class="hint">{b.engineers_required} engineer{b.engineers_required === 1 ? '' : 's'} needed{#if b.engineers_hired}{' '}({b.engineers_hired} hired){/if}: {gp(b.monthly_gp)} a month, about {gp(b.wages_estimate_gp)} over {b.months} month{b.months === 1 ? '' : 's'}.</p>
    {:else}
      <p class="hint">Engineers waived by the referee: no wages.</p>
    {/if}
    {#if status === 'plan'}
      <label class="sh-f">Delivery (months)<input type="number" name="delivery_months" min="0" max="60" value="0"></label>
    {:else}
      <p class="hint">Materials and labour take {b.delivery_months} month{b.delivery_months === 1 ? '' : 's'} to arrive (no wages meanwhile).</p>
    {/if}
    <button class="gbtn" type="submit" disabled={!b.affordable}><span class="gem"></span>Begin construction</button>
  </form>
  {:else}
  <p>Price <b>{gp(b.price_gp)}</b>, paid now
    {#if b.affordable}from Stashed {gp(b.from_stashed_gp)}{#if b.from_carried_gp}{' '}and Carried {gp(b.from_carried_gp)}{/if}.
    {:else}<b class="over">— not enough coin in Stashed and Carried.</b>{/if}</p>
  {/if}
  {#if canBuy}
  <form method="post" action="{base}/buy" class="sh-buy" onsubmit={(e) => { if (!confirm(`Buy ${st.name} outright for ${gp(b.price_gp)}? It is yours at once, with no building time.`)) e.preventDefault(); }}>
    <button class="btn" type="submit" disabled={!b.affordable}>Buy outright for {gp(b.price_gp)}</button>
  </form>
  {/if}
{/snippet}

{#snippet construction()}
  <div class="sh-build" data-testid="stronghold-construction">
    {#if status === 'plan'}
      {#if strict}
        <p class="hint">Waiting for the referee's approval (Strict Mode). The referee reviews the plan from the campaign page.</p>
      {:else}
        {@render beginForms()}
      {/if}
    {:else if status === 'approved'}
      <p>Approved{#if st.approval.buy}{' '}to buy outright{/if}{#if st.approval.by}{' '}by {st.approval.by}{/if}: value {gp(st.approval.value_gp)}, price {gp(st.approval.price_gp)}, {st.approval.engineers_waived ? 'engineers waived' : `${st.approval.engineers_required} engineer${st.approval.engineers_required === 1 ? '' : 's'}`}. The plan is fixed until the approval is withdrawn.</p>
      {@render beginForms(!st.approval.buy, st.approval.buy)}
      {#if !strict}
        <form method="post" action="{base}/withdraw" class="sh-row"><button class="btn" type="submit">Withdraw the approval</button></form>
      {/if}
    {:else if status === 'building' && pr}
      <dl class="sh-ledger" aria-label="Construction progress">
        <dt>Delivery</dt><dd class="num">{#if pr.delivery_months}month {pr.delivery_done} of {pr.delivery_months}{:else}none{/if}</dd>
        <dt>Construction</dt><dd class="num" data-testid="stronghold-days">day {pr.days_done.toLocaleString('en-GB')} of {pr.days_total.toLocaleString('en-GB')} (month {pr.month} of {pr.months})</dd>
        <dt>Engineers</dt><dd class="num">{pr.engineers_hired} hired · {pr.engineers_required} needed{#if pr.monthly_wages_gp}{' '}· {gp(pr.monthly_wages_gp)} a month{/if}</dd>
        <dt>Price paid</dt><dd class="num">{gp(pr.price_paid_gp)}</dd>
        <dt>Wages paid</dt><dd class="num">{gp(pr.wages_paid_gp)}</dd>
      </dl>
      {#if pr.engineers_hired < pr.engineers_required}
        <p class="hint sh-warn">Hire {pr.engineers_required - pr.engineers_hired} more engineer{pr.engineers_required - pr.engineers_hired === 1 ? '' : 's'} for this project (Hire specialist ☞) to go on building.</p>
      {/if}
      <form method="post" action="{base}/advance" class="sh-row">
        <input type="hidden" name="at" value={pr.position}>
        <button class="gbtn" type="submit"><span class="gem"></span>Advance a month{#if pr.next_cost_gp}{' '}(pay {gp(pr.next_cost_gp)}){:else if pr.phase === 'delivery'}{' '}(delivery: no wages){/if}</button>
      </form>
      {#if !strict}
        {#if pr.phase === 'delivery' || !pr.days_done}
          <form method="post" action="{base}/delivery" class="sh-row">
            <label class="sh-f">Delivery (months)<input type="number" name="delivery_months" min={pr.delivery_done} max="60" value={pr.delivery_months}></label>
            <button class="btn" type="submit">Re-time</button>
          </form>
        {/if}
        <form method="post" action="{base}/waiver" class="sh-row" title={st.engineers_waived ? '' : 'The project\'s engineers are dismissed: no more wages'}>
          <input type="hidden" name="waived" value={st.engineers_waived ? 'false' : 'true'}>
          <button class="btn" type="submit">{st.engineers_waived ? 'Restore the engineers' : 'Waive the engineers'}</button>
        </form>
        <form method="post" action="{base}/abandon" class="sh-row" onsubmit={confirmAbandon}>
          <button class="btn danger" type="submit">Abandon</button>
        </form>
      {/if}
    {:else if status === 'complete'}
      {#if c}
        <dl class="sh-ledger" aria-label="What it cost">
          <dt>{c.bought ? 'Bought for' : 'Price paid'}</dt><dd class="num">{gp(c.price_paid_gp)}</dd>
          {#if !c.bought}<dt>Engineers' wages</dt><dd class="num">{gp(c.wages_paid_gp)}</dd>{/if}
          <dt class="sum">Total</dt><dd class="num sum" data-testid="stronghold-total">{gp(c.price_paid_gp + c.wages_paid_gp)}</dd>
        </dl>
      {/if}
      <p class="hint">Built. Record the followers or garrison the referee awards in the notes (p123).</p>
    {/if}
  </div>
{/snippet}

<Sheaf {leaves} key="stronghold-{st.instance_id}">
  {#snippet page()}
    {@render strip()}
    <div class="cols2">
      <div class="fcol">
        <Ribbon text={status === 'complete' ? 'As Built' : 'The Plan'} />
        <ScrollArea style="flex:1" label="Plan of {st.name}">
          {@render lines()}
        </ScrollArea>
        {#if plan}{@render addForm()}{/if}
      </div>
      <div class="fcol">
        <ScrollArea style="flex:1" label="{st.name}: reckoning and settings">
          <Ribbon text="The Reckoning" />
          {@render reckoning()}
          <Ribbon text="Construction" style="margin-top:10px" />
          {@render construction()}
          <Ribbon text="Particulars" style="margin-top:10px" />
          {@render settings()}
          <Ribbon text="Notes" style="margin-top:10px" />
          <form method="post" action="{base}/settings" class="sh-notes">
            <input type="hidden" name="fields" value="notes">
            <textarea name="notes" maxlength="4000" rows="4" aria-label="Notes on {st.name}" placeholder="followers, garrison, anything the table decides">{st.notes}</textarea>
            <button class="btn" type="submit">Save notes</button>
          </form>
          <div class="sh-acts">
            {#if plan && !strict}
              <form method="post" action="{base}/record" onsubmit={confirmRecord}><button class="gbtn" type="submit"><span class="gem"></span>Record as built</button></form>
            {/if}
            {#if plan || (!strict && status !== 'building')}
              <form method="post" action="{base}/remove" onsubmit={confirmRemove}><button class="gbtn danger" type="submit"><span class="gem"></span>Remove</button></form>
            {/if}
            {#if strict}<p class="hint">Strict Mode: the referee records a stronghold as built and waives engineers, from the campaign page.</p>{/if}
          </div>
        </ScrollArea>
      </div>
    </div>
  {/snippet}
</Sheaf>
