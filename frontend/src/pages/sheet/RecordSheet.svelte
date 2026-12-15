<script>
  // Sheet I · The Record: identity, XP, abilities, saves, combat, arms, movement.
  import { payload } from '../../lib/overlay.svelte.js';
  import { signed } from '../../lib/format.js';
  import { app } from '../../lib/state.svelte.js';
  import { cellCaps, cellIds, speedText } from '../../lib/abilities.js';
  import InlineEdit from '../../components/sheaf/InlineEdit.svelte';
  import StateToggles from './StateToggles.svelte';
  import EffectsStrip from './EffectsStrip.svelte';
  import WeaponTable from './WeaponTable.svelte';
  import { rollClick } from '../../lib/rolls.svelte.js';

  let { data } = $props();
  const sheet = $derived(data.sheet);
  const base = $derived(`/character/${data.character_id}`);
  const asc = $derived(sheet.ac_system === 'ascending');
  const cond = 'Conditional — touch to read';
  const SEGS = 20;
  // On-sheet dice: the big figures roll (lib/rolls.svelte.js); the labels beside
  // them open the breakdowns they used to.
  const rolling = $derived({ inCampaign: !!data.roll_campaign });
  // A weapon's rolls also name the weapon, so a sheet changed in another tab
  // can't roll a different row's.
  const rollOn = (kind, key, weapon = '') => rollClick(data.character_id, kind, key, { ...rolling, weapon });

  function filled(adv) {
    if (adv.at_max) return SEGS;
    const span = adv.next_threshold - adv.current_threshold;
    if (span <= 0) return 0;
    const r = (adv.current_xp - adv.current_threshold) / span;
    return Math.max(0, Math.min(SEGS, Math.floor(r * SEGS)));
  }
  const abbr = (a) => a.charAt(0) + a.slice(1, 3).toLowerCase();
  // a prime ability's row carries a trailing XP-adjustment cell that belongs to no column
  const prime = (ab) => cellIds(app.game, ab.ability, ab.table).includes(null);
  const terms = $derived(app.game.terms ?? {});
  const bySpeed = $derived(app.game.movement_display === 'speed');
  const move = $derived(speedText(app.game, sheet.movement_base, sheet.movement_encounter));
  const adjustment = $derived(`${terms.prime_requisite ?? ''}`.replace(/ /g, '-') + ' experience adjustment');
  const neg = (v) => /^[−-]\d/.test(String(v));
  const rules = $derived(sheet.enabled_optional_rules);
  const multi = $derived(sheet.advancement.length > 1);
  const choices = $derived(sheet.level_choices.reduce((n, c) => n + (c.remaining ?? 1), 0));
  const comp = $derived(sheet.companions);
  const nCompany = $derived(comp ? comp.retainers.length + comp.animals.length + comp.vehicles.length : 0);
  const indiv = $derived(sheet.individual_initiative);
  // Cell captions drop the words the row already says (Spec §4.2 floor: shorter, not smaller):
  // the column's compact label, else its label. Cells are told apart by column id, never by text.
  // The DEX initiative modifier only exists under the individual-initiative rule;
  // by the book initiative is a d6 per side.
  const cells = (ab) => {
    const ids = cellIds(app.game, ab.ability, ab.table);
    const caps = cellCaps(app.game, ab.ability, ab.table);
    return ab.table.map((c, i) => ({ ...c, id: ids[i], ...caps[i] }))
      .filter((c) => indiv || c.id !== 'initiative');
  };
  const dexMissile = $derived.by(() => {
    const dex = sheet.abilities.find((a) => a.ability === 'DEX');
    const v = dex?.table[cellIds(app.game, 'DEX', dex.table).indexOf('missile')]?.value;
    const n = v == null || v === 'None' ? 0 : parseInt(String(v).replace('−', '-'), 10) || 0;
    return n;
  });
</script>

{#snippet seal(adv)}
  {#if adv.at_max}
    <span class="levelup max"><span class="seal dull"></span>Max</span>
  {:else if adv.can_level}
    <button type="button" class="levelup live" data-modal="modal-levelup-{adv.class_id}"><span class="seal"></span>Level up → {adv.next_level}</button>
  {:else if adv.training_required}
    <!-- Training rule (PB p91): XP is frozen until the class has trained. -->
    <button type="button" class="levelup live" data-modal="modal-training-{adv.class_id}"
            title="Train before reaching level {adv.next_level}; no XP is gained meanwhile"><span class="seal"></span>{#if adv.training}Training {adv.training.weeks_done}/{adv.training.weeks_total} wk{:else}Train → {adv.next_level}{/if}</button>
  {:else}
    <span class="levelup" title="The seal breaks once experience reaches the next level"><span class="seal dull"></span>Level up</span>
  {/if}
{/snippet}

{#snippet weaponSets(where)}
  <!-- Weapon sets I | II (engine/loadouts.py): tap a set to take it in hand; … saves.
       In the table head; on the narrowest phones it would wrap there, so a copy under
       the table shows instead (sheet.css). -->
  <form method="post" action="{base}/loadout/1/apply" class={['wsets', where]} aria-label="Weapon sets">
    {#if where === 'under'}<span class="k">Weapon set:</span>{/if}
    {#each sheet.weapon_sets as ws (ws.n)}
      {#if ws.empty}
        <button type="button" class="ws" aria-disabled="true" title="Weapon set {ws.numeral} is empty: save it with …">{ws.numeral}</button>
      {:else}
        <button type="submit" class={['ws', ws.active && 'on']} formaction="{base}/loadout/{ws.n}/apply"
                aria-pressed={ws.active} title={ws.active ? `Weapon set ${ws.numeral} is in hand` : `Take weapon set ${ws.numeral} in hand`}>{ws.numeral}</button>
      {/if}
    {/each}
    <button type="button" class="ws more" data-pop="pop-weapon-sets" aria-label="Save weapon sets" title="Save weapon sets">…</button>
  </form>
{/snippet}

<div class="idrow">
    <div class="namebox">
      <h1 class="cname" style="--len:{[...sheet.name].length}"><InlineEdit action="{base}/name" name="name" value={sheet.name} label="Character name"><span>{sheet.name.charAt(0)}</span>{sheet.name.slice(1)}</InlineEdit></h1>
      <div class="corner">
      <a class="mini" href="{base}/print" target="_blank"><span class="gem"></span>Print</a>
      <a class="mini" href="{base}/pdf"><span class="gem"></span>PDF</a>
      {#if data.sharing_available}<button type="button" class="mini" data-pop="pop-share"><span class="gem"></span>Share</button>{/if}
    </div>
    </div>
    <div class="f4">
      <div class="f"><span class="k">Class:</span><span class="v">{sheet.advancement.map((a) => a.name).join(' / ')}</span></div>
      <div class="f"><span class="k">Level:</span><span class="v num">{sheet.advancement.map((a) => a.current_level).join(' / ')}</span></div>
      {#if !sheet.race_as_class}<div class="f"><span class="k">{app.game.terms?.race}:</span><span class="v">{sheet.race_name}{#if sheet.race_size || sheet.race_creature_type} <i class="of">· {[sheet.race_size, sheet.race_creature_type].filter(Boolean).join(' ')}</i>{/if}</span></div>{/if}
      <div class="f"><span class="k">Align.:</span><span class="v">{sheet.alignment}</span></div>
    </div>
    <div class={['xprow', multi && 'multi']}>
      {#if multi}
        <!-- one compact row per class: label · xp of next · pips · xp adjustment · seal -->
        <div class="xps multi">
          {#each sheet.advancement as adv (adv.class_id)}
            {@const n = filled(adv)}
            <div class="xp-track" data-class={adv.class_id}>
              <span class="k">{adv.name}:</span>
              <span class="xpv"><span class="num">{adv.current_xp.toLocaleString('en-GB')}</span>
                <i class="of">{#if adv.at_max}max.{:else}of {(adv.next_threshold || 0).toLocaleString('en-GB')}{/if}</i></span>
              <div class="xpline" aria-hidden="true">{#each { length: SEGS } as _, i (i)}<i class={i < n ? 'f' : undefined}></i>{/each}</div>
              <i class="pr" title={adv.xp_bonus_pct ? adjustment : undefined}>{#if adv.xp_bonus_pct}{signed(adv.xp_bonus_pct)}% {terms.xp_adjustment}{/if}</i>
              {@render seal(adv)}
            </div>
          {/each}
        </div>
      {:else}
        <div class="xps">
          {#each sheet.advancement as adv (adv.class_id)}
            {@const n = filled(adv)}
            <div class="xp-track" data-class={adv.class_id}>
              <div class="f"><span class="k">Experience:</span>
                <span class="v"><span class="num">{adv.current_xp.toLocaleString('en-GB')}</span>
                  <i class="of">{#if adv.at_max}maximum level{:else}of {(adv.next_threshold || 0).toLocaleString('en-GB')}{/if}{#if adv.xp_bonus_pct} · <span title={adjustment}>{signed(adv.xp_bonus_pct)}% {terms.xp_adjustment}</span>{/if}</i></span></div>
              <div class="xpline" aria-hidden="true">{#each { length: SEGS } as _, i (i)}<i class={i < n ? 'f' : undefined}></i>{/each}</div>
              {@render seal(adv)}
            </div>
          {/each}
        </div>
      {/if}
      <div class="xpgrant">
        <form method="post" action="{base}/xp" data-reset>
          <input class="ink num" type="number" name="amount" value="100" step="50" aria-label="Experience to grant">
          <button class="mini" type="submit"><span class="gem"></span>Grant</button>
        </form>
        <button type="button" class="mini danger" data-modal="modal-drain">Drain</button>
        {#if choices}
          <button type="button" class="levelup live choices" data-modal="modal-levelchoices" title="Unspent level-up choices">
            <span class="seal"><b>{choices}</b></span>Choices
          </button>
        {/if}
      </div>
    </div>
  <div class="metab">
    <div class="f"><span class="k">Age:</span><span class="v age"><InlineEdit action="{base}/age" name="age" value={sheet.age == null ? '' : String(sheet.age)} label="Age" />{#if sheet.lifespan != null} <i class="of" title="Age and lifespan">· lifespan {sheet.lifespan}{#if sheet.lifespan_reached} — reached{/if}</i>{:else if sheet.immortal} <i class="of" title="Age and lifespan">· immortal</i>{/if}</span></div>
    {#if data.identity.player}<div class="f"><span class="k">Player:</span><span class="v">{data.identity.player}</span></div>{/if}
    {#if data.retainer_offer}
      <div class="f" data-retainer-offer title="A retainer you offer the party. While hired they are locked here, and they come back when dismissed."><span class="k">For hire:</span><span class="v"><a href="/campaigns/{data.retainer_offer.campaign_id}/retainers">{data.retainer_offer.campaign} ☞</a></span></div>
      <div class="f note"><span class="k"></span><span class="v small">A retainer you offer the party. While hired they are locked here, and they come back when dismissed.</span></div>
    {:else if data.identity.assigned}
      <div class="f"><span class="k">Campaign:</span><span class="v">{#if data.identity.is_referee && data.campaign_csrf}<InlineEdit action="/campaigns/{data.identity.campaign_id}/name" name="name" value={data.identity.campaign} label="Campaign name" extra={{ csrf: data.campaign_csrf, next: base }} /> <a href="/campaigns/{data.identity.campaign_id}" title="Open campaign">☞</a>{:else}<a href="/campaigns/{data.identity.campaign_id}">{data.identity.campaign} ☞</a>{/if}</span></div>
    {:else}
      <div class="f"><span class="k">Campaign:</span><span class="v campaign-free"><InlineEdit action="{base}/campaign" name="campaign" value={data.identity.campaign} label="Campaign" /></span></div>
    {/if}
    {#if data.hire?.employment}
      {@const job = data.hire.employment}
      <div class="f" data-employed title="A retainer in service, locked here: manage them from their employer's sheet. They come back here when dismissed."><span class="k">Employed:</span><span class="v">by {#if job.own}<a href="/character/{job.employer_id}">{job.employer_name} ☞</a>{:else}{job.employer_name}{/if}</span></div>
      <div class="f note"><span class="k"></span><span class="v small">A retainer in service, locked here: manage them from their employer's sheet. They come back here when dismissed.</span></div>
    {:else if data.hire && !data.retainer_offer && !data.identity.assigned}
      <div class="f" data-for-hire-flag><span class="k">For hire:</span><span class="v">
        {#if data.hire.for_hire}
          yes <form method="post" action="{base}/for-hire" class="inline-form"><input type="hidden" name="on" value="0"><button class="mini" type="submit"><span class="gem"></span>Make a regular character</button></form>
        {:else if data.hire.flag_refusal}
          no <span class="small">({data.hire.flag_refusal})</span>
        {:else}
          no <form method="post" action="{base}/for-hire" class="inline-form"><input type="hidden" name="on" value="1"><button class="mini" type="submit"><span class="gem"></span>Offer as a retainer</button></form>
        {/if}
      </span></div>
    {/if}
    <button type="button" class="f hot" data-modal="modal-rules">
      <span class="k">Rules:</span>
      <span class="v">{#if rules.length}{rules[0]}{#if rules.length > 1} · {rules.length - 1} more{/if}{:else}by the book{/if} ☞</span>
    </button>
  </div>
</div>

<hr class="hr">

<!-- Phones only: AC, HP and initiative at a glance, pinned to the top of the
     leaf while it scrolls. The sections keep their order (identity, abilities,
     saves, combat); this is a second door to the same figures, and each opens
     what its twin in Combat opens. -->
<div class="glance" role="group" aria-label="Combat at a glance">
  <button type="button" class="g-fig" data-modal="modal-ac" aria-label="AC {asc ? sheet.ac_ascending : sheet.ac_descending}: armour class breakdown">
    <span class="k">AC</span><span class="g-shield num">{asc ? sheet.ac_ascending : sheet.ac_descending}</span>
  </button>
  <button type="button" class="g-fig" data-pop="pop-hp" aria-label="HP {sheet.current_hp} of {sheet.max_hp}: wound or heal">
    <span class="k">HP</span><span class="g-trap num">{sheet.current_hp}<small>/{sheet.max_hp}</small></span>
  </button>
  <button type="button" class="g-fig" onclick={rollOn('initiative', '')}
          aria-label={indiv ? `Roll initiative (${signed(sheet.initiative_modifier)}), at a glance` : 'Roll party initiative (d6), at a glance'}>
    <span class="k">Init.</span><span class="g-ring num">{indiv ? signed(sheet.initiative_modifier) : 'd6'}</span>
  </button>
</div>

<div class="core">
  <div>
    <h2 class="sech">Abilities</h2>
    {#each sheet.abilities as ab (ab.ability)}
      {@const row = cells(ab)}
      <div class="abrow">
        <button type="button" class="L hot" data-modal="modal-ability-{ab.ability}" aria-label="{ab.ability} — breakdown"
                title={prime(ab) ? app.game.terms?.prime_requisite : undefined}>{abbr(ab.ability)}{#if prime(ab)}<sup>✓</sup>{/if}</button>
        <button type="button" class="score num hot roll" onclick={rollOn('ability', ab.ability)}
                aria-label="Roll a {ab.ability} check ({ab.score})" title="Roll a {ab.ability} check">
          {ab.score}{#if ab.has_conditional}<span class="dag" title={cond}>†</span>{/if}{#if ab.score !== ab.base_score}<sub>{ab.base_score}</sub>{/if}
        </button>
        <div class={['subs', row.length + 1 >= 4 && 'dense']} style="--cells:{row.length + 1}">
          {#each row as c (c.id ?? 'xp')}
            <div><span class="cap" title={c.title}>{c.cap}</span><span class={['num', neg(c.value) && 'neg', c.value.length > 4 && 'long']}>{c.value === 'None' ? '±0' : c.value}</span></div>
          {/each}
          <button type="button" class="tmp hot" data-pop="pop-temp" data-ability={ab.ability}
                  {@attach payload({ ability: ab.ability, tempDelta: ab.temp_delta })}>
            <span class="cap" title="Temporary adjustment">Temp.</span><span class={['num', ab.temp_delta < 0 && 'neg']}>{ab.temp_delta === 0 ? '—' : signed(ab.temp_delta)}</span>
          </button>
        </div>
      </div>
    {/each}
  </div>

  <div>
    <h2 class="sech">Saving Throws</h2>
    {#each sheet.saves as s (s.name)}
      {@const c = s.lines.some((l) => l.conditional)}
      <div class="sv">
        <button type="button" class="n hot" data-modal="modal-save-{s.name}" aria-label="{s.label} — breakdown">{s.label}{#if c} <span class="dag" title={cond}>†</span>{/if}{#if s.modified !== s.base}<i>base {s.base}</i>{/if}</button>
        <button type="button" class="circ num roll" onclick={rollOn('save', s.name)}
                aria-label="Roll a save vs {s.label} ({s.modified})" title="Roll a save vs {s.label}">{s.modified}</button>
      </div>
    {/each}
    {#each sheet.situational_saves as sn, i (i)}
      <div class="hint sit"><span class="dag">†</span> {signed(sn.bonus)} vs {sn.vs} <span class="src">({sn.source})</span></div>
    {/each}
  </div>

  <div class="combat">
    <h2 class="sech">Combat
      <span class="sech-tools">
        {#if nCompany}<button type="button" class="mini" data-modal="modal-company" title="Your company's hit points, at a glance"><span class="gem"></span>Company</button>{/if}
        <button type="button" class="mini" data-modal="modal-rest"><span class="gem"></span>Rest</button>
      </span></h2>
    <div class="vit">
      <button type="button" class="cwrap acw" data-modal="modal-ac">
        <span class="acshield"><span class="num">{asc ? sheet.ac_ascending : sheet.ac_descending}</span></span>
        <span class="cap">Armour class{#if sheet.ac_has_conditional} <span class="dag" title={cond}>†</span>{/if}</span>
        <span class="hint">unarmoured {asc ? sheet.unarmored_ac_ascending : sheet.unarmored_ac_descending}</span>
      </button>
      <!-- Initiative rolls when pressed: the side's d6, or 1d6 + the
           modifier under individual initiative; its breakdown is the label.
           The reaction roll (2d6 + CHA) and the party's surprise roll (one
           die for the whole side) sit in the hint. -->
      <div class="cwrap init" title={indiv ? undefined : ['Initiative is rolled per side on a d6, with no individual modifier', ...(sheet.initiative_notes ?? [])].join('. ')}>
        {#if indiv}
          <button type="button" class="ring num roll" onclick={rollOn('initiative', '')}
                  aria-label="Roll initiative ({signed(sheet.initiative_modifier)})" title="Roll initiative">{signed(sheet.initiative_modifier)}</button>
          <button type="button" class="cap hot" data-modal="modal-init" aria-label="Initiative — breakdown">Initiative{#if sheet.initiative_has_conditional} <span class="dag" title={cond}>†</span>{/if}</button>
        {:else}
          <button type="button" class="ring num roll" onclick={rollOn('initiative', '')}
                  aria-label="Roll party initiative (d6)" title="Roll initiative for your side">d6</button>
          <span class="cap">Initiative</span>
        {/if}
        <span class="hint">{indiv ? 'individual' : 'per side'}{#if sheet.initiative_notes?.length} · wins ties{/if} · <button type="button" class="rollfig" onclick={rollOn('reaction', '')}
              aria-label="Roll a reaction (2d6 + CHA)" title="Roll a reaction: 2d6 plus your Charisma modifier">reaction</button> · <button type="button" class="rollfig" onclick={rollOn('surprise', '')}
              aria-label="Roll surprise for the party" title="Roll surprise for your side (one roll for the whole party)">surprise</button></span>
      </div>
      <button type="button" class="cwrap hpw" data-pop="pop-hp">
        <span class="trap"><span class="num">{sheet.current_hp}<small>/{sheet.max_hp}</small></span></span>
        <span class="cap">Hit points</span>
        <span class="hint">{sheet.subdual_taken > 0 ? `${sheet.subdual_taken} subdual` : sheet.bonus_hp > 0 ? `incl. ${sheet.bonus_hp} bonus` : 'touch to wound or heal'}</span>
      </button>
    </div>
    <!-- states and effects share one row: the Combat band has a fixed height -->
    {#if sheet.states.length || !sheet.is_dead}<div class="state-row effect-row">{#if sheet.states.length}<StateToggles states={sheet.states} {base} />{/if}{#if !sheet.is_dead}<EffectsStrip effects={sheet.effects} />{/if}</div>{/if}
    {#if sheet.death_state === 'dead_final'}<div class="is-dead stamp" role="status">☠ Dead — final</div>
    {:else if sheet.is_dead}<div class="is-dead stamp" role="status">☠ Dead</div>
    {:else if sheet.is_dying}<div class="is-dead stamp" role="status">Dying</div>
    {:else if sheet.weakened}<div class="is-dead stamp" role="status">Weakened</div>
    {:else if sheet.is_subdued}<div class="is-dead stamp" role="status">Subdued</div>{/if}
  </div>
</div>

<hr class="hr">

<div class="arms">
  <div>
    <WeaponTable {sheet} attacks={sheet.attacks} rowOf={(atk) => sheet.attacks.indexOf(atk)} {rollOn}
                 modalFor={(atk) => (atk.manageable_item_id ? `modal-item-equipped-${atk.manageable_item_id}` : 'modal-matrix')}
                 missile={asc ? sheet.attack_bonus + dexMissile : dexMissile} breakdown="modal-matrix"
                 proficiency={!!sheet.proficiencies}
                 warning={sheet.weakened && sheet.death_state === 'alive' ? 'Weakened — cannot attack.' : (sheet.gear_warning ?? '')}>
      {#snippet head()}{@render weaponSets('head')}{/snippet}
    </WeaponTable>
    {@render weaponSets('under')}
  </div>
  <div>
    <h2 class="sech small">{app.game.terms?.movement}</h2>
    <table class="mv">
      <tbody>
        <tr><td>{bySpeed ? 'Exploring' : 'Exploring, per turn'}</td><td class="m" data-testid="movement-base">{move.explore}</td></tr>
        <tr><td>{bySpeed ? 'Encounter' : 'Encounter, per round'}</td><td class="m">{move.encounter}</td></tr>
        <tr><td>Overland, per day</td><td class="m">{sheet.movement_overland} {app.game.overland === 'travel_points' ? 'Travel Points' : 'mi'}</td></tr>
        {#if sheet.movement_base === 0}
          <tr><td colspan="2" class="over">Over-encumbered — drop or stash items to move.</td></tr>
        {:else if sheet.encumbrance_table}
          <tr class="hot" data-modal="modal-encumbrance"><td colspan="2" class="hint">{sheet.current_weight_band ?? 'encumbrance'}{#if sheet.carried_weight_cn !== null} · {sheet.carried_weight_cn} cn{/if} ☞</td></tr>
        {:else if sheet.slot_encumbrance}
          <tr class="hot" data-modal="modal-slot-encumbrance"><td colspan="2" class="hint">{sheet.slot_encumbrance.equipped} {app.game.terms?.equipped?.toLowerCase()} · {sheet.slot_encumbrance.packed} {app.game.terms?.packed?.toLowerCase()} ☞</td></tr>
        {/if}
      </tbody>
    </table>
  </div>
</div>
