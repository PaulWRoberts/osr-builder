<script>
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  import { app } from '../../lib/state.svelte.js';
  import { capital } from '../../lib/research.js';
  import { offerLabel, shareOptions } from '../../lib/shares.js';
  let { data } = $props();
  // A spell's level in the game's own word ("level"; Dolmenwood "Rank").
  const level = $derived(app.game?.terms?.spell_level ?? 'level');
</script>

<Shell title="{data.character.name} — Campaign sheet">
  <header class="campaign-heading"><h1>{data.character.name}</h1><div class="campaign-actions"><a class="btn" href="/campaigns/{data.campaign_id}">Back to roster</a><a class="btn" href="/campaigns/{data.campaign_id}/characters/{data.assignment_id}?print=1" target="_blank">Print view</a></div><p>Campaign sheet. Personal notes are private to the owner.</p></header>
  {#if data.is_referee && data.grant_roll}
    <!-- A83: the referee's modifier on the character's grant rolls (DPB p92). -->
    <section class="group campaign-grant-roll"><div class="bar">{data.grant_roll.label}</div><div class="gbody">
      <p class="campaign-meta">The modifier on this character's {data.grant_roll.label} rolls. {data.strict ? 'Under Strict Mode the roll uses it.' : 'It applies while Strict Mode is on; until then the player picks one.'}</p>
      <form method="post" action="/campaigns/{data.campaign_id}/characters/{data.assignment_id}/grant-roll-modifier"><Token csrf={data.csrf} />
        <label>{data.grant_roll.label} modifier <select name="modifier" value={String(data.grant_roll.modifier)}>
          {#each [-2, -1, 0, 1, 2] as m (m)}<option value={String(m)}>{m > 0 ? `+${m}` : m}</option>{/each}
        </select></label>
        <button class="btn">Set modifier</button></form>
    </div></section>
  {/if}{#if data.is_referee && data.unidentified?.length}
    <section class="group campaign-unidentified"><div class="bar">Unidentified magic items</div><div class="gbody">
      <p class="campaign-meta">The player sees these only by the name shown; their bonuses already apply. Identifying reveals the name, description, charges and powers.</p>
      <table><thead><tr><th>Item</th><th>Player sees</th><th>Where</th><th></th></tr></thead><tbody>
        {#each data.unidentified as item (item.instance_id)}
          <tr><td>{item.name}{#if item.count > 1}{' '}×{item.count}{/if}</td><td>{item.disguise}</td><td>{item.owner ? `${item.owner} · ` : ''}{item.location}</td>
            <td><form method="post" action="/campaigns/{data.campaign_id}/characters/{data.assignment_id}/identify"><Token csrf={data.csrf} /><input type="hidden" name="instance_id" value={item.instance_id}><input type="hidden" name="revision" value={data.character.revision}><input type="hidden" name="operation_id" value={item.operation_id}><label class="campaign-inline">Reason<input name="reason" maxlength="2000" placeholder="optional" aria-label="Reason for identifying {item.name}"></label><button class="btn">Identify</button></form></td></tr>
        {/each}
      </tbody></table>
    </div></section>
  {/if}
  {#if data.is_referee && data.training?.length}
    <section class="group campaign-training"><div class="bar">Training</div><div class="gbody">
      <p class="campaign-meta">The Training rule is in play: these classes have the XP for their next level and gain no more until trained. The player trains (and pays) a week at a time; you decide how long it takes.</p>
      <table><thead><tr><th>Class</th><th>Progress</th><th></th></tr></thead><tbody>
        {#each data.training as adv (adv.class_id)}
          {@const action = `/campaigns/${data.campaign_id}/characters/${data.assignment_id}/training`}
          <tr><td>{adv.name} → level {adv.next_level}</td>
            <td>{#if adv.training}{adv.training.mentor ? `Mentor${adv.training.mentor_name ? `: ${adv.training.mentor_name}` : ''}` : 'Alone'} · week {adv.training.weeks_done} of {adv.training.weeks_total} · {adv.training.gp_paid.toLocaleString('en-GB')}gp paid{:else}Not started{/if}</td>
            <td>
              <form method="post" {action}><Token csrf={data.csrf} /><input type="hidden" name="class_id" value={adv.class_id}><input type="hidden" name="revision" value={data.character.revision}><input type="hidden" name="operation_id" value={adv.operation_id}>
                {#if adv.training}
                  <input type="hidden" name="action" value="set_weeks">
                  <label class="campaign-inline">Base weeks<input type="number" name="weeks" min="1" max="52" value={adv.training.weeks} required></label>
                  <button class="btn">Set</button>
                {:else}
                  <input type="hidden" name="action" value="start">
                  <label class="campaign-inline"><select name="method" aria-label="Training method"><option value="mentor">With a mentor</option><option value="alone">Alone (double time)</option></select></label>
                  <label class="campaign-inline">Mentor<input name="mentor_name" maxlength="120" placeholder="optional"></label>
                  <label class="campaign-inline">Weeks<input type="number" name="weeks" min="1" max="52" placeholder="1d4"></label>
                  <button class="btn">Start training</button>
                {/if}
                <label class="campaign-inline">Reason<input name="reason" maxlength="2000" placeholder="optional" aria-label="Reason for the training change"></label>
              </form>
              {#if adv.training}
                <form method="post" {action}><Token csrf={data.csrf} /><input type="hidden" name="class_id" value={adv.class_id}><input type="hidden" name="revision" value={data.character.revision}><input type="hidden" name="operation_id" value={adv.abandon_id}><input type="hidden" name="action" value="abandon"><button class="btn danger" title="Gold already paid is not refunded">Abandon training</button></form>
              {/if}
            </td></tr>
        {/each}
      </tbody></table>
    </div></section>
  {/if}
  {#if data.is_referee && data.strongholds?.length}
    <section class="group campaign-strongholds"><div class="bar">Strongholds</div><div class="gbody">
      <p class="campaign-meta">The player plans freely. Under Strict Mode you approve a plan before it is begun (fixing its price, engineers and delivery), advance, re-time or abandon the building, record a stronghold as built (no gold is paid), remove one, or waive its engineers (PB p123–124).</p>
      {#if data.stronghold_below_level}<p class="campaign-meta">{data.stronghold_below_level}</p>{/if}
      <table><thead><tr><th>Stronghold</th><th>Reckoning</th><th></th></tr></thead><tbody>
        {#each data.strongholds as sh (sh.instance_id)}
          {@const action = `/campaigns/${data.campaign_id}/characters/${data.assignment_id}/stronghold`}
          {@const gp = (n) => `${(n ?? 0).toLocaleString('en-GB')}gp`}
          {#snippet op(name, id, label, extra = null, danger = false)}
            <form method="post" {action}><Token csrf={data.csrf} /><input type="hidden" name="stronghold_id" value={sh.instance_id}><input type="hidden" name="revision" value={data.character.revision}><input type="hidden" name="operation_id" value={id}><input type="hidden" name="action" value={name}>{#if extra}{@render extra()}{/if}<button class={['btn', danger && 'danger']}>{label}</button></form>
          {/snippet}
          <tr><td>{sh.name}<span class="campaign-item-detail">{({ plan: 'Plan', approved: 'Approved', building: 'Building', complete: 'Built' })[sh.status]} · {sh.site === 'town' ? 'town' : 'wilderness'}</span></td>
            <td>
              {#if sh.progress}
                {#if sh.progress.delivery_months}Delivery {sh.progress.delivery_done} of {sh.progress.delivery_months} · {/if}day {sh.progress.days_done} of {sh.progress.days_total} · engineers {sh.progress.engineers_hired}/{sh.progress.engineers_required} · wages paid {gp(sh.progress.wages_paid_gp)}
              {:else if sh.approval}
                Approved{sh.approval.buy ? ' to buy outright' : ''}: value {gp(sh.approval.value_gp)} · price {gp(sh.approval.price_gp)} · {sh.approval.engineers_waived ? 'engineers waived' : `${sh.approval.engineers_required} engineer${sh.approval.engineers_required === 1 ? '' : 's'}`} · delivery {sh.approval.delivery_months} month{sh.approval.delivery_months === 1 ? '' : 's'}
              {:else if sh.construction}
                {sh.construction.bought ? 'Bought for' : 'Paid'} {gp(sh.construction.price_paid_gp + sh.construction.wages_paid_gp)}
              {:else}
                Value {gp(sh.value_gp)} · price {gp(sh.price_gp)} · {sh.days} days · {sh.engineers_waived ? 'engineers waived' : `${sh.engineers} engineer${sh.engineers === 1 ? '' : 's'}`}
              {/if}
            </td>
            <td>
              {#if sh.status === 'plan'}
                {#snippet approveFields()}
                  <label>Delivery (months) <input type="number" name="delivery_months" min="0" max="60" value="0"></label>
                  <label><input type="checkbox" name="waived" value="true" checked={sh.engineers_waived}> Waive engineers</label>
                  <label><input type="checkbox" name="buy" value="true"> To buy outright (no building)</label>
                {/snippet}
                {@render op('approve', sh.approve_id, 'Approve', approveFields)}
                {@render op('record', sh.record_id, 'Record as built')}
                {#snippet waiveField()}<input type="hidden" name="waived" value={sh.engineers_waived ? 'false' : 'true'}>{/snippet}
                {@render op('waive', sh.waive_id, sh.engineers_waived ? 'Restore engineers' : 'Waive engineers', waiveField)}
              {:else if sh.status === 'approved'}
                {@render op('withdraw', sh.withdraw_id, 'Withdraw approval')}
                {@render op('record', sh.record_id, 'Record as built')}
              {:else if sh.status === 'building'}
                {@render op('advance', sh.advance_id, sh.progress?.phase === 'delivery' ? 'Advance a month (delivery)' : 'Advance a month (pays wages)')}
                {#if sh.progress && !sh.progress.days_done}
                  {#snippet deliveryField()}<label>Delivery (months) <input type="number" name="delivery_months" min={sh.progress.delivery_done} max="60" value={sh.progress.delivery_months}></label>{/snippet}
                  {@render op('delivery', sh.delivery_id, 'Re-time', deliveryField)}
                {/if}
                {#snippet waiveBuild()}<input type="hidden" name="waived" value={sh.engineers_waived ? 'false' : 'true'}>{/snippet}
                {@render op('waive', sh.waive_id, sh.engineers_waived ? 'Restore engineers' : 'Waive engineers', waiveBuild)}
                {@render op('abandon', sh.abandon_id, 'Abandon', null, true)}
              {/if}
              {#if sh.status !== 'building'}{@render op('remove', sh.remove_id, 'Remove', null, true)}{/if}
            </td></tr>
        {/each}
      </tbody></table>
    </div></section>
  {/if}
  {#if data.is_referee && data.specialists?.length}
    <section class="group campaign-specialists"><div class="bar">Specialists</div><div class="gbody">
      <p class="campaign-meta">Under Strict Mode only you set a negotiated wage (each, per month or mission); leave it blank for the book wage (PB p120).</p>
      <table><thead><tr><th>Hire</th><th>Wage</th><th></th></tr></thead><tbody>
        {#each data.specialists as h (h.instance_id)}
          {@const action = `/campaigns/${data.campaign_id}/characters/${data.assignment_id}/specialist`}
          <tr><td>{h.label}{#if h.count > 1}{' '}×{h.count}{/if}{#if h.project_name}<span class="campaign-item-detail">building {h.project_name}</span>{/if}</td>
            <td>{h.wage_gp == null ? 'by service' : `${h.wage_gp.toLocaleString('en-GB')}gp each`}{#if h.negotiated}<span class="campaign-item-detail">book {h.book_wage_gp?.toLocaleString('en-GB') ?? '—'}gp</span>{/if}</td>
            <td>
              {#if h.per !== 'service'}
                <form method="post" {action}><Token csrf={data.csrf} /><input type="hidden" name="instance_id" value={h.instance_id}><input type="hidden" name="revision" value={data.character.revision}><input type="hidden" name="operation_id" value={h.operation_id}>
                  <label>Wage each (gp) <input type="number" name="wage_gp" min="0" value={h.negotiated ? h.wage_gp : ''} placeholder={h.book_wage_gp ?? ''}></label>
                  <button class="btn">Set wage</button></form>
              {/if}
            </td></tr>
        {/each}
      </tbody></table>
    </div></section>
  {/if}{#if data.is_referee && data.retainers?.length}
    <section class="group campaign-retainers"><div class="bar">Retainers</div><div class="gbody">
      <p class="campaign-meta">Retainers want a fee by the day and a share of treasure, at least a half share. {data.strict ? 'Under Strict Mode only you set their pay.' : 'You may set their pay here; the player can too while Strict Mode is off.'}</p>
      <table><thead><tr><th>Retainer</th><th>Pay</th><th></th></tr></thead><tbody>
        {#each data.retainers as r (r.id)}
          <tr data-retainer-terms={r.id}><td>{r.name}<span class="campaign-item-detail">{r.descriptor}</span></td>
            <td>{r.terms_text}</td>
            <td>
              <form method="post" action="/campaigns/{data.campaign_id}/characters/{data.assignment_id}/retainer-terms"><Token csrf={data.csrf} /><input type="hidden" name="retainer_id" value={r.id}><input type="hidden" name="revision" value={data.character.revision}><input type="hidden" name="operation_id" value={r.operation_id}>
                {#if app.game?.retainer_terms?.offers?.length}<!-- DPB p135: one offer, read by kind -->
                  <label>Offer <select name="offer" value={r.offer ?? ''}>
                    {#if !r.offer}<option value="" disabled>Custom</option>{/if}
                    {#each app.game.retainer_terms.offers as o (o.id)}<option value={o.id}>{offerLabel(o, r.monster)}</option>{/each}
                  </select></label>
                {:else}
                  <label>Fee (gp a day) <input type="number" name="wage_gp" min="0" max="1000000" value={r.wage_gp}></label>
                  <label>Share <select name="share" value={r.share}>{#each shareOptions(app.game) as [v, label] (v)}<option value={v}>{label}</option>{/each}</select></label>
                {/if}
                <button class="btn">Set pay</button></form>
              {#if r.promote_options?.length}<!-- A97: the referee promotes a townsfolk (DPB p135) and sets its new terms -->
                <form method="post" action="/campaigns/{data.campaign_id}/characters/{data.assignment_id}/retainer-promote" data-retainer-promote><Token csrf={data.csrf} /><input type="hidden" name="retainer_id" value={r.id}><input type="hidden" name="revision" value={data.character.revision}><input type="hidden" name="operation_id" value={r.promote_id}>
                  <label>Promote to <select name="class_id">
                    {#each r.promote_options as c (c.id)}<option value={c.id}>{c.name}</option>{/each}
                  </select></label>
                  {#if app.game?.retainer_terms?.offers?.length}
                    <label>New offer <select name="offer" value={r.offer ?? app.game.retainer_terms.default_offer}>
                      {#each app.game.retainer_terms.offers as o (o.id)}<option value={o.id}>{offerLabel(o, false)}</option>{/each}
                    </select></label>
                  {:else}
                    <label>New fee (gp a day) <input type="number" name="wage_gp" min="0" max="1000000" value="0"></label>
                    <label>New share <select name="share" value="half">{#each shareOptions(app.game) as [v, label] (v)}<option value={v}>{label}</option>{/each}</select></label>
                  {/if}
                  <button class="btn">Promote</button></form>
              {/if}
            </td></tr>
        {/each}
      </tbody></table>
    </div></section>
  {/if}{#if data.is_referee && (data.custom_spells?.length || data.research_project)}
    <section class="group campaign-research" aria-label="Spell research"><div class="bar">Spell research</div><div class="gbody">
      <p class="campaign-meta">The player writes a new spell; it is researched only once you approve it, setting its {level} and failure chance. Declining returns it to the player with your note.</p>
      {#if data.research_project}
        {@const p = data.research_project}
        <p data-research-project>Researching {p.title} ({p.class_name}): week {p.weeks_done} of {p.weeks}, {p.gp_paid.toLocaleString('en-GB')}gp of {p.gp.toLocaleString('en-GB')}gp paid.</p>
      {/if}
      {#each data.custom_spells as cs (cs.id)}
        {@const action = `/campaigns/${data.campaign_id}/characters/${data.assignment_id}/research`}
        {@const locked = cs.learned || cs.researching || cs.written}
        {@const f = data.research_failure}
        <div class="campaign-research-spell" data-custom-spell={cs.id}>
          <p><strong>{cs.name}</strong><span class="campaign-item-detail">{cs.class_name} · {capital(level)} {cs.level}{#if cs.range} · range {cs.range}{/if}{#if cs.duration} · duration {cs.duration}{/if}{#if cs.reversible} · reversible{#if cs.reverse_name} ({cs.reverse_name}){/if}{/if}</span></p>
          <p class="campaign-research-text">{cs.description}</p>
          <p class="campaign-meta">{cs.status === 'approved' ? (cs.approved_by ? `Approved by ${cs.approved_by}` : 'Not yet approved by a referee') : cs.status === 'declined' ? 'Declined' : 'Awaiting your approval'}{#if cs.fail_at_or_below} · fails on {cs.fail_at_or_below} or less on d{f.die}{/if}{#if cs.learned} · learned{/if}{#if cs.written && !cs.learned} · written in a spell book{/if}{#if cs.researching} · being researched{/if}</p>
          {#if !locked}
            <form method="post" {action}><Token csrf={data.csrf} /><input type="hidden" name="custom_id" value={cs.id}><input type="hidden" name="revision" value={data.character.revision}><input type="hidden" name="operation_id" value={cs.approve_id}><input type="hidden" name="action" value="approve">
              <label class="campaign-inline">{capital(level)}<select name="level" value={String(cs.level)}>{#each Array.from({ length: cs.max_level }, (_, i) => i + 1) as n (n)}<option value={String(n)}>{n}</option>{/each}</select></label>
              <label class="campaign-inline">Failure (1–N on d{f.die})<input type="number" name="failure" min={f.minimum} max={f.die - 1} value={cs.fail_at_or_below ?? f.minimum} required></label>
              <label class="campaign-inline">Note<input name="note" maxlength="2000" placeholder="optional"></label>
              <button class="btn">Approve</button></form>
            <form method="post" {action}><Token csrf={data.csrf} /><input type="hidden" name="custom_id" value={cs.id}><input type="hidden" name="revision" value={data.character.revision}><input type="hidden" name="operation_id" value={cs.decline_id}><input type="hidden" name="action" value="decline">
              <label class="campaign-inline">Note<input name="note" maxlength="2000" placeholder="why"></label>
              <button class="btn danger">Decline</button></form>
          {/if}
        </div>
      {/each}
    </div></section>
  {/if}<iframe class="campaign-sheet-frame" title="{data.character.name} read-only character sheet" srcdoc={data.sheet_html}></iframe>
</Shell>
