<script>
  // Per-recipient award breakdown (was the award_details macro). Grant
  // summaries are {kind, name, count}; receipts stored before acquisition
  // lines carry {quantity, bundles, bundle_count, units} instead. `stash`
  // (optional) is the party stash's details: coins, items and grants only.
  import { signed } from '../../lib/format.js';
  import { SHARE_LABEL } from '../../lib/shares.js';
  import { app } from '../../lib/state.svelte.js';
  let { recipients, stash = null } = $props();
  const has = (v) => v !== undefined;
</script>

{#snippet holdings(details, coinCaption)}
  {@const granted = (details.grants ?? []).filter((g) => has(g.name))}
  {#if details.coins && Object.keys(details.coins).length}
    <table><caption>{coinCaption}</caption><thead><tr><th>Denomination</th><th>Before</th><th>Change</th><th>After</th></tr></thead><tbody>
      {#each Object.entries(details.coins) as [denom, amount] (denom)}<tr><td>{denom.toUpperCase()}</td><td>{details.coin_values[denom].before}</td><td>{signed(amount)}</td><td>{details.coin_values[denom].after}</td></tr>{/each}
    </tbody></table>
  {/if}
  {#if granted.length}
    <ul class="award-grants" aria-label="Granted">
      {#each granted as grant, i (i)}<li>{grant.name} × {grant.count}{#if grant.unidentified && grant.disguise !== grant.name}<span class="campaign-meta award-grant-note">unidentified · player sees “{grant.disguise}”</span>{/if}</li>{/each}
    </ul>
  {/if}
  <!-- receipts stored before acquisition lines: bundle grants spelled out in units -->
  {#each (details.grants ?? []).filter((g) => g.bundles) as grant, i (i)}<p>{grant.quantity} bundles × {grant.bundle_count} per bundle = <strong>{grant.units} units</strong>.</p>{/each}
  {#if details.items?.length}
    <table><caption>Items and treasure</caption><thead><tr><th>Item</th><th>Before</th><th>Change</th><th>After</th></tr></thead><tbody>
      {#each details.items as item, i (i)}
        <tr><td>{item.name}
          {#if item.unidentified && item.disguise !== item.name}<span class="campaign-item-detail">Unidentified · player sees “{item.disguise}”</span>{/if}
          {#if has(item.value)}<span class="campaign-item-detail">{item.value} GP per piece{#if item.damaged}{' '}· damaged{/if}</span>{/if}
          {#if item.charges_remaining !== undefined && item.charges_remaining !== null}<span class="campaign-item-detail">Charges: {item.charges_remaining} / {item.charges_max}</span>{/if}
          {#if has(item.spell_ids)}<span class="campaign-item-detail">Spells: {item.spell_ids.join(', ')}</span>{/if}
          {#each item.extra_modifiers ?? [] as modifier, j (j)}<span class="campaign-item-detail">{modifier.target}: {modifier.op} {modifier.value}{#if modifier.condition}{' '}({modifier.condition}){/if}</span>{/each}
          {#if item.instance_id}<small class="instance-id">{item.instance_id}</small>{/if}</td><td>{item.before_count}</td><td>{signed(item.delta)}</td><td>{item.after_count}</td></tr>
      {/each}
    </tbody></table>
  {/if}
{/snippet}

{#snippet pay(t)}{t.wage_gp ? `${t.wage_gp.toLocaleString('en-GB', { maximumFractionDigits: 2 })}gp a day` : 'no fee'}, {SHARE_LABEL[t.share] ?? t.share}{/snippet}
{#snippet hireWage(h)}{#if h}×{h.count}, {h.wage_gp == null ? 'book wage' : `${h.wage_gp.toLocaleString('en-GB')}gp each`}{:else}none{/if}{/snippet}
{#snippet stronghold(s)}{#if s}{({ plan: 'plan', approved: 'approved', building: 'building', complete: 'built' })[s.status] ?? s.status}{#if s.engineers_waived}, engineers waived{/if}{#if s.days_total != null}{#if s.delivery_months}, delivery {s.delivery_done}/{s.delivery_months}{/if}, day {s.days_done} of {s.days_total}, wages paid {s.wages_paid_gp.toLocaleString('en-GB')}gp{/if}{:else}none{/if}{/snippet}
{#snippet training(t)}{#if t}{t.mentor ? 'mentor' : 'alone'}, week {t.weeks_done} of {t.mentor ? t.weeks : t.weeks * 2}{:else}none{/if}{/snippet}

{#each recipients as recipient, ri (ri)}
  {@const details = recipient.details}
  <section class="group award-recipient"><div class="bar">{recipient.name}</div><div class="gbody">
    {#if details.base_xp}<p>Base XP: <strong>{details.base_xp}</strong></p>{/if}
    {#if details.xp?.length}
      <table><caption>Experience after class division and bonuses</caption><thead><tr><th>Class</th><th>Before</th><th>Change</th><th>After</th></tr></thead><tbody>
        {#each details.xp as entry, i (i)}<tr><td>{entry.name || entry.class_id}</td><td>{entry.before}</td><td>{signed(entry.delta)}</td><td>{entry.after}</td></tr>{/each}
      </tbody></table>
    {/if}
    {#if details.xp_lost_training}<p class="campaign-meta" data-xp-lost-training>{details.xp_lost_training.toLocaleString()} XP lost: under the Training rule this character gains no XP past the next level until trained.</p>{/if}
    {#if details.xp_lost}<p class="campaign-meta" data-xp-lost>{details.xp_lost.toLocaleString()} XP lost: no character advances more than one level in a session.</p>{/if}
    {#each details.retainers ?? [] as retainer (retainer.id)}
      {#if retainer.coins && Object.keys(retainer.coins).length}
        <div data-retainer-coins>{@render holdings(retainer, `${retainer.name} (retainer): share of the treasure${retainer.share ? `, on a ${retainer.share} share` : ''}`)}</div>
      {/if}
      {#if retainer.xp?.length}
      <table data-retainer-xp><caption>{retainer.name} (retainer): {retainer.base_xp.toLocaleString()} XP share, halved for a retainer</caption><thead><tr><th>Class</th><th>Before</th><th>Change</th><th>After</th></tr></thead><tbody>
        {#each retainer.xp as entry, i (i)}<tr><td>{entry.name || entry.class_id}</td><td>{entry.before}</td><td>{signed(entry.delta)}</td><td>{entry.after}</td></tr>{/each}
      </tbody></table>
      {/if}
      {#if retainer.xp_lost}<p class="campaign-meta">{retainer.name}: {retainer.xp_lost.toLocaleString()} XP lost to the one-level-per-session limit.</p>{/if}
    {/each}
    {#if details.hp}<p>HP: {details.hp.before} → {details.hp.after} ({signed(details.hp.delta)})</p>{/if}
    {#if details.subdual}<p>Subdual: {details.subdual.before} → {details.subdual.after}</p>{/if}
    {#each details.strongholds ?? [] as sh (sh.instance_id)}<p data-stronghold>{sh.name}: {@render stronghold(sh.before)} → {@render stronghold(sh.after)}</p>{/each}
    {#each details.retainer_terms ?? [] as rt (rt.id)}<p data-retainer-terms>{rt.name}'s pay: {@render pay(rt.before)} → {@render pay(rt.after)}</p>{/each}
    {#each details.research ?? [] as rs, i (i)}<p data-research>{rs.spell}: {rs.action === 'approve' ? `approved at ${app.game.terms?.spell_level ?? 'level'} ${rs.level}${rs.failure ? `, failure ${rs.failure}` : ''}` : 'declined'}</p>{/each}
    {#each details.specialists ?? [] as sp (sp.instance_id)}<p data-specialist>{sp.name}: {@render hireWage(sp.before)} → {@render hireWage(sp.after)}</p>{/each}
    {#each details.training ?? [] as tr (tr.class_id)}<p data-training>{tr.name} training: {@render training(tr.before)} → {@render training(tr.after)}</p>{/each}
    {@render holdings(details, 'Carried coins')}
    {#if details.encumbrance}<p class="campaign-meta">Carried weight: {details.encumbrance.before} → {details.encumbrance.after} cn. {app.game.terms?.movement}: {details.encumbrance.movement_before} → {details.encumbrance.movement_after}.</p>{/if}
  </div></section>
{/each}
{#if stash}
  <section class="group award-recipient" data-award-stash><div class="bar">Party stash</div><div class="gbody">
    {@render holdings(stash, 'Coins')}
  </div></section>
{/if}
