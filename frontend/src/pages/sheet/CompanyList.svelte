<script>
  // Company on Possessions: retainers, animals and vehicles as ruled lines.
  // Each row lays that companion's card over the sheaf; a retainer's card
  // opens their full sheet, an animal's or vehicle's carries its load.
  import { getContext } from 'svelte';
  import { cn, stopFlag } from '../../lib/carriers.js';
  import { app } from '../../lib/state.svelte.js';

  let { sheet } = $props();
  const EMPTY = { retainers: [], animals: [], vehicles: [], max_retainers: 0 };
  const comp = $derived(sheet.companions ?? EMPTY);
  // Bonded companions (a beast master's animals, a steed, a familiar) sit
  // under their grant; the Animals group keeps the bought ones.
  const grants = $derived((sheet.bonds?.grants ?? []).filter((g) => !g.optional || g.count));
  const bought = $derived(comp.animals.filter((a) => !a.bond));
  const bondedOf = (g) => comp.animals.filter((a) => a.bond === g.key);
  const num = (v) => `${v}`.replace(/\.0+$/, '');
  const limits = (g) => [g.max_count != null ? `${g.count} of ${g.max_count}` : null,
    g.max_total_hd != null ? `${num(g.total_hd)} of ${num(g.max_total_hd)} HD` : null]
    .filter(Boolean).join(' · ');
  const nR = $derived(comp.retainers.length);
  const holds = $derived(sheet.strongholds?.cards ?? []);
  const hires = $derived(sheet.specialists?.rows ?? []);
  const bill = $derived(sheet.specialists?.bill.total_gp ?? 0);
  const strongholdView = getContext('stronghold-view');
  const gp = (n) => `${(n ?? 0).toLocaleString('en-GB')}gp`;
</script>

<ul class="lines company">
  {#if nR || sheet.retainer_class_options?.length}
    <li class="grp"><span class="cap">Retainers</span>
      <span class="w">{nR} of {comp.max_retainers}{#if nR > comp.max_retainers}{' · '}over Charisma limit{:else if nR === comp.max_retainers}{' · '}Charisma limit{/if}{#if comp.daily_gp}{' · '}{gp(comp.daily_gp)} a day{/if}</span></li>
    {#each comp.retainers as r (r.id)}
      <li data-modal="modal-companion-{r.id}" data-kind="retainer" data-id={r.id}>
        {r.name} <em>{r.descriptor} · {r.terms_text}</em>
        <span class="w">{r.hp_current}/{r.hp_max} hp · <span class={['loy', r.loyalty <= 4 && 'low']}>loyalty {r.loyalty}</span> ☞</span>
      </li>
    {:else}
      <li class="empty">none sworn — Hire retainer ☝ to take one on</li>
    {/each}
  {/if}
  {#if hires.length}
    <li class="grp"><span class="cap">Specialists</span><span class="w">{#if bill}{gp(bill)} a month{/if}</span></li>
    {#each hires as h (h.instance_id)}
      <li data-modal="modal-specialist-{h.instance_id}" data-kind="specialist">
        {h.label}{#if h.count > 1}{' '}×{h.count}{/if}{#if h.speciality}{' '}<em>{h.speciality}</em>{/if}{#if h.project_name}{' '}<em>building {h.project_name}</em>{/if}
        <span class="w">{#if h.monthly_gp != null}{gp(h.monthly_gp)} a month{:else}{h.wage_text}{/if} ☞</span>
      </li>
    {/each}
  {/if}
  {#each grants as g (g.key)}
    <li class="grp"><span class="cap">{g.name}</span><span class="w">{limits(g)}</span></li>
    {#each bondedOf(g) as a (a.instance_id)}
      <li data-modal="modal-companion-{a.instance_id}" data-kind="companion" data-id={a.instance_id}>
        {a.name} <em>{#if a.name !== a.species}{a.species} · {/if}{a.bond_noun}</em>
        <span class="w">{a.hp_current}/{a.hp_max} hp ☞</span>
      </li>
    {:else}
      <li class="empty">no {g.noun} yet — Companions ☝ to bond one</li>
    {/each}
  {/each}
  {#if bought.length}
    <li class="grp"><span class="cap">Animals</span><span class="w">carry their own load</span></li>
    {#each bought as a (a.instance_id)}
      <li data-modal="modal-companion-{a.instance_id}" data-kind="animal" data-id={a.instance_id}>
        {a.name} <em>{a.species}{#if a.hitched_to_name}{' · '}hitched to {a.hitched_to_name}{:else if a.load_capacity}{' · '}{#if a.status?.slots}{a.status.slots.load} / {a.status.slots.capacity} {app.game.terms?.slots}{:else}{cn(a.load_used)} / {cn(a.load_capacity)} cn{/if}{/if}</em>
        {#if stopFlag(a.status)}<span class="carrier-stop">{stopFlag(a.status)}</span>{/if}
        <span class="w">{a.hp_current}/{a.hp_max} hp ☞</span>
      </li>
    {/each}
  {/if}
  {#if comp.vehicles.length}
    <li class="grp"><span class="cap">Vehicles</span><span class="w"></span></li>
    {#each comp.vehicles as v (v.instance_id)}
      <li data-modal="modal-companion-{v.instance_id}" data-kind="vehicle" data-id={v.instance_id}>
        {v.name} <em>{v.kind} · cargo {#if v.status?.slots}{v.status.slots.load}{#if v.status.slots.capacity != null}{' / '}{v.status.slots.capacity}{/if} {app.game.terms?.slots}{:else}{cn(v.cargo_used)}{#if v.cargo_capacity != null}{' / '}{cn(v.cargo_capacity)}{/if} cn{/if}</em>
        {#if stopFlag(v.status)}<span class="carrier-stop">{stopFlag(v.status)}</span>{/if}
        <span class="w">hull {v.hull_current}/{v.hull_max} ☞</span>
      </li>
    {/each}
  {/if}
  {#if holds.length}
    <li class="grp"><span class="cap">Strongholds</span><span class="w">value</span></li>
    {#each holds as h (h.instance_id)}
      <li>
        <button type="button" class="sh-open" onclick={() => strongholdView?.open(h.instance_id)}>
          {h.name} <em>{#if h.progress}Building · {h.progress.phase === 'delivery' ? `delivery ${h.progress.delivery_done} of ${h.progress.delivery_months}` : `month ${h.progress.month} of ${h.progress.months}`}{:else}{({ plan: 'Plan', approved: 'Approved', building: 'Building', complete: 'Built' })[h.status]}{/if} · {h.site === 'town' ? 'town' : 'wilderness'}</em>
        </button>
        <span class="w">{gp(h.estimate.value_gp)} ☞</span>
      </li>
    {/each}
  {/if}
  {#if !nR && !sheet.retainer_class_options?.length && !comp.animals.length && !grants.length && !comp.vehicles.length && !holds.length && !hires.length}
    <li class="empty">no company yet — animals and vehicles come from the Shop</li>
  {/if}
</ul>
