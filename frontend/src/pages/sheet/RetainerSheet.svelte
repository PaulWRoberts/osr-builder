<script>
  // A retainer's own sheaf, laid in place of the PC's (Sheet.svelte owns the
  // switch). Sheets: I · the retainer's Record (identity, service, experience,
  // abilities, saves, combat, arms), II · their Possessions (what they carry —
  // theirs, not the PC's; hand things over with Move) and, for a caster or a
  // retainer with daily abilities, III · their Grimoire (its drawers and modals
  // carry a ret-{id}- id prefix so they never collide with the PC's).
  // Every action posts to the PC's /retainer/{id}/… routes; the 303 back to
  // the PC's sheet re-renders this view in place, since the page is unchanged.
  import Sheaf from '../../components/sheaf/Sheaf.svelte';
  import Ribbon from '../../components/sheaf/Ribbon.svelte';
  import ScrollArea from '../../components/sheaf/ScrollArea.svelte';
  import InlineEdit from '../../components/sheaf/InlineEdit.svelte';
  import InvPane from './InvPane.svelte';
  import GrimoireSheet from './GrimoireSheet.svelte';
  import SpellsDrawer from './SpellsDrawer.svelte';
  import PowersDrawer from './PowersDrawer.svelte';
  import SpellModal from './SpellModal.svelte';
  import InnateModal from './InnateModal.svelte';
  import DeathPanel from './DeathPanel.svelte';
  import LevelupChoices from './LevelupChoices.svelte';
  import StateToggles from './StateToggles.svelte';
  import EffectsStrip from './EffectsStrip.svelte';
  import WeaponTable from './WeaponTable.svelte';
  import EffectModals from './EffectModals.svelte';
  import Overlay from '../../components/Overlay.svelte';
  import { signed } from '../../lib/format.js';
  import { offerLabel, reactionHint, shareOptions } from '../../lib/shares.js';
  import { app } from '../../lib/state.svelte.js';
  import { cellCaps, cellIds, speedText } from '../../lib/abilities.js';
  import { rollClick } from '../../lib/rolls.svelte.js';

  let { data, retainer, onback } = $props();
  const pc = $derived(data.sheet);
  const rs = $derived(retainer.sheet);
  const rid = $derived(retainer.id);
  const base = $derived(`/character/${data.character_id}/retainer/${retainer.id}`);
  const group = $derived(pc.inventory_groups.find((g) => g.kind === 'retainer' && g.id === retainer.id));
  const meta = $derived({ ...(pc.item_meta ?? {}), ...(rs.item_meta ?? {}) });
  const asc = $derived(rs.ac_system === 'ascending');
  // DEX's missile modifier, as the PC's Record reads it (its ability column).
  const dexMissile = $derived.by(() => {
    const dex = rs.abilities?.find((a) => a.ability === 'DEX');
    const v = dex?.table[cellIds(app.game, 'DEX', dex.table).indexOf('missile')]?.value;
    return v == null || v === 'None' ? 0 : parseInt(String(v).replace('−', '-'), 10) || 0;
  });
  const attacks = $derived(rs.attacks.filter((a) => !a.unarmed || rs.attacks.length === 1));
  const promoteTo = $derived(retainer.promote_options ?? []);
  // Wage offers (DPB p135): one select, read by kind (townsfolk a daily rate,
  // adventurers a share). Terms matching no offer read "Custom". Strict
  // Mode: the referee sets pay from the campaign page.
  const offers = $derived(app.game?.retainer_terms?.offers ?? []);
  let offerPick = $state(null);
  const offerId = $derived(offerPick ?? retainer.offer ?? '');
  const offerHint = $derived(reactionHint(offers.find((o) => o.id === offerId)?.reaction));
  const idp = $derived(`ret-${retainer.id}-`);
  // The employer's picks and rolls for the hireling's level-up choices (its
  // tables and grant rolls), posted to the retainer twins.
  const CHOICE_KINDS = ['talent', 'grant_roll'];
  const choices = $derived(rs.level_choices.filter((c) => CHOICE_KINDS.includes(c.kind)));
  const spellRows = $derived(rs.spell_lists.flatMap((b) => b.levels.flatMap((l) => l.rows)));
  const magical = $derived(rs.spell_lists.length > 0 || rs.mental_powers.length > 0 || rs.innate_abilities.length > 0);
  const unfilled = $derived(rs.spell_lists.reduce(
    (n, b) => n + b.levels.reduce((m, l) => m + Math.max(0, l.cap - l.used), 0), 0));
  const leaves = $derived([
    { id: 'ret-1', label: 'Their Record' },
    { id: 'ret-2', label: 'Their Possessions' },
    ...(magical ? [{ id: 'ret-3', label: 'Their Grimoire',
      dot: unfilled ? `${unfilled} slot${unfilled === 1 ? '' : 's'} unmemorised` : null }] : []),
  ]);
  const SEGS = 20;
  // On-sheet dice, as the PC's Record: the figures roll from the retainer's own
  // sheet; a loyalty check rolls 2d6 against its loyalty (PB p117). Retainers
  // make no morale checks (PB p242).
  const rollOn = (kind, key = '', weapon = '') => rollClick(data.character_id, kind, key,
    { inCampaign: !!data.roll_campaign, weapon, sub: `retainer/${retainer.id}` });
  const rowOf = (atk) => rs.attacks.indexOf(atk);

  function filled(adv) {
    if (adv.at_max) return SEGS;
    const span = adv.next_threshold - adv.current_threshold;
    if (span <= 0) return 0;
    return Math.max(0, Math.min(SEGS, Math.floor(((adv.current_xp - adv.current_threshold) / span) * SEGS)));
  }
  const abbr = (a) => a.charAt(0) + a.slice(1, 3).toLowerCase();
  const neg = (v) => /^[−-]\d/.test(String(v));
  const bySpeed = $derived(app.game.movement_display === 'speed');
  const move = $derived(speedText(app.game, rs.movement_base, rs.movement_encounter));
  const confirmDismiss = (event) => {
    if (!confirm(`Dismiss ${retainer.name}? They go back where they came from (your character list, or the referee's Retainers for hire), with everything they carry.`)) event.preventDefault();
  };
</script>

{#snippet strip(title)}
  <div class="strip ret-strip">
    <h1>{retainer.name}</h1>
    <span class="of">{title} · retainer of <b>{pc.name}</b></span>
    <span class="r"><button type="button" class="mini" onclick={onback}><span class="gem"></span>☜ Back to {pc.name}</button></span>
  </div>
{/snippet}

{#snippet record()}
  {@render strip('Record')}
  <div class="ret-id" data-testid="retainer-identity">
    <div class="f4">
      <div class="f"><span class="k">{retainer.monster ? 'Type:' : 'Class:'}</span><span class="v">{retainer.descriptor}</span></div>
      {#if !rs.race_as_class}<div class="f"><span class="k">{app.game.terms?.race}:</span><span class="v">{rs.race_name}</span></div>{/if}
      <div class="f"><span class="k">Align.:</span><span class="v">{rs.alignment}</span></div>
      <div class="f"><span class="k">Role:</span><span class="v"><InlineEdit action="{base}/role" name="role" value={retainer.role} label="Role" /></span></div>
      <div class="f"><span class="k">Loyalty:</span><span class={['v', 'num', retainer.loyalty <= 4 && 'loy-low']}><InlineEdit action="{base}/loyalty" name="value" value={String(retainer.loyalty)} label="Loyalty" /></span></div>
      {#if retainer.alive}
        <div class="f ret-checks" data-testid="retainer-checks">
          <button type="button" class="mini" onclick={rollOn('loyalty')} title="2d6, {retainer.loyalty} or less: in great peril or after an adventure"><span class="gem"></span>Loyalty check</button>
        </div>
      {/if}
    </div>
    <!-- Pay (OSE Advanced, Wages and Upkeep): a fee a day plus a share of
         treasure. Strict Mode: the referee sets it from the campaign page. -->
    {#if offers.length && !pc.strict_mode}
      <form method="post" action="{base}/terms" class="ret-pay" data-retainer-terms>
        <span class="k">Pay:</span>
        <span class="v">{retainer.terms_text}</span>
        <label>Offer <select name="offer" value={offerId} onchange={(e) => { offerPick = e.currentTarget.value; }}>
          {#if !retainer.offer}<option value="" disabled>Custom</option>{/if}
          {#each offers as o (o.id)}<option value={o.id}>{offerLabel(o, retainer.monster)}</option>{/each}
        </select></label>
        {#if offerHint}<span class="hint">{offerHint}</span>{/if}
        <button class="mini" type="submit"><span class="gem"></span>Set pay</button>
      </form>
    {:else if pc.strict_mode}
      <div class="f ret-pay" data-retainer-terms><span class="k">Pay:</span><span class="v">{retainer.terms_text} <i class="of">set by the referee</i></span></div>
    {:else}
      <form method="post" action="{base}/terms" class="ret-pay" data-retainer-terms>
        <span class="k">Pay:</span>
        <label><input class="ink num" type="number" name="wage_gp" min="0" max="1000000" value={retainer.wage_gp} aria-label="Fee in gp a day"> gp a day</label>
        <select name="share" value={retainer.share} aria-label="Share of treasure">
          {#each shareOptions(app.game) as [v, label] (v)}<option value={v}>{label}</option>{/each}
        </select>
        <button class="mini" type="submit"><span class="gem"></span>Set pay</button>
      </form>
    {/if}
    {#if retainer.wages_paid_gp || retainer.shares_paid_gp}
      <p class="hint ret-paid">Paid so far: {retainer.wages_paid_gp.toLocaleString('en-GB')}gp in fees over {retainer.days_paid} day{retainer.days_paid === 1 ? '' : 's'}; {retainer.shares_paid_gp.toLocaleString('en-GB')}gp in shares of treasure.</p>
    {/if}
    <div class="xprow">
      <div class="xps">
      {#if retainer.monster && retainer.earns_xp !== false}
        <!-- A monster NPC (0-level normal human) has no class levels: its XP
             banks until it gains a class (Promote). -->
        <div class="xp-track">
          <div class="f"><span class="k">Experience:</span>
            <span class="v"><span class="num">{retainer.xp.toLocaleString('en-GB')}</span></span></div>
          <span class="levelup" title="Chooses a class on gaining XP"><span class="seal dull"></span>0-level</span>
        </div>
      {:else if retainer.monster}
        <!-- Townsfolk earn no XP and gain no Levels (DPB p135); the referee
             may promote one to a Class. -->
        <p class="hint" data-no-xp>Without a Class: earns no experience. The referee may promote them.</p>
      {/if}
      {#each rs.advancement as adv (adv.class_id)}
        {@const n = filled(adv)}
        <div class="xp-track" data-class={adv.class_id}>
          <div class="f"><span class="k">Experience:</span>
            <span class="v"><span class="num">{adv.current_xp.toLocaleString('en-GB')}</span>
              <i class="of">{#if adv.at_max}maximum level{:else}of {(adv.next_threshold || 0).toLocaleString('en-GB')}{/if}</i></span></div>
          <div class="xpline" aria-hidden="true">{#each { length: SEGS } as _, i (i)}<i class={i < n ? 'f' : undefined}></i>{/each}</div>
          {#if adv.at_max}
            <span class="levelup max"><span class="seal dull"></span>Max</span>
          {:else if adv.can_level}
            <form method="post" action="{base}/levelup" class="ret-lvl">
              <input type="hidden" name="class_id" value={adv.class_id}>
              <button type="submit" class="levelup live"><span class="seal"></span>Level up → {adv.next_level}</button>
            </form>
          {:else}
            <span class="levelup" title="The seal breaks once experience reaches the next level"><span class="seal dull"></span>Level up</span>
          {/if}
        </div>
      {/each}
      </div>
      <div class="xpgrant">
        {#if retainer.earns_xp !== false}
          <form method="post" action="{base}/xp" data-reset>
            <input class="ink num" type="number" name="amount" value="100" step="50" aria-label="Experience to grant">
            <button class="mini" type="submit" title="A retainer's share of experience is halved"><span class="gem"></span>Grant (½)</button>
          </form>
        {/if}
        {#if promoteTo.length}
          <form method="post" action="{base}/promote" class="inline-form ret-promote">
            <select name="class_id" aria-label="Class to promote to">
              {#each promoteTo as c (c.id)}<option value={c.id}>{c.name}</option>{/each}
            </select>
            <button class="mini" type="submit"><span class="gem"></span>Promote</button>
          </form>
        {/if}
      </div>
    </div>
    {#if choices.length || rs.grant_roll_results?.length}
      <div class="ret-choices" data-testid="retainer-level-choices">
        <h2 class="sech small">Level-up choices</h2>
        <LevelupChoices sheet={rs} characterId={data.character_id} {base} kinds={CHOICE_KINDS} />
      </div>
    {/if}
  </div>

  <hr class="hr">

  <div class="core">
    <div>
      <h2 class="sech">Abilities</h2>
      {#each rs.abilities as ab (ab.ability)}
        <div class="abrow">
          <span class="L">{abbr(ab.ability)}</span>
          <button type="button" class="score num roll" onclick={rollOn('ability', ab.ability)}
                  aria-label="Roll a {ab.ability} check for {retainer.name} ({ab.score})" title="Roll a {ab.ability} check">{ab.score}</button>
          <div class={['subs', ab.table.length >= 4 && 'dense']} style="--cells:{ab.table.length}">
            {#each cellCaps(app.game, ab.ability, ab.table) as k, i (i)}
              {@const c = ab.table[i]}
              <div><span class="cap" title={k.title}>{k.cap}</span><span class={['num', neg(c.value) && 'neg', c.value.length > 4 && 'long']}>{c.value === 'None' ? '±0' : c.value}</span></div>
            {/each}
          </div>
        </div>
      {/each}
    </div>

    <div>
      <h2 class="sech">Saving Throws</h2>
      {#each rs.saves as s (s.name)}
        <div class="sv"><span class="n">{s.label}{#if s.modified !== s.base}<i>base {s.base}</i>{/if}</span><button type="button" class="circ num roll" onclick={rollOn('save', s.name)}
          aria-label="Roll {retainer.name}'s save vs {s.label} ({s.modified})" title="Roll a save vs {s.label}">{s.modified}</button></div>
      {/each}
    </div>

    <div class="combat">
      <h2 class="sech">Combat</h2>
      <div class="vit">
        <div class="cwrap acw">
          <span class="acshield"><span class="num">{asc ? rs.ac_ascending : rs.ac_descending}</span></span>
          <span class="cap">Armour class</span>
          <span class="hint">unarmoured {asc ? rs.unarmored_ac_ascending : rs.unarmored_ac_descending}</span>
        </div>
        <form method="post" action="{base}/hp" class="cwrap hpw ret-hp">
          <span class="ret-hp-row">
            <button name="delta" value="-1" class="mstep-b" type="submit" aria-label="Wound one">−</button>
            <span class="trap"><span class="num">{rs.current_hp}<small>/{rs.max_hp}</small></span></span>
            <button name="delta" value="1" class="mstep-b" type="submit" aria-label="Heal one">+</button>
          </span>
          <span class="cap">Hit points</span>
          {#if rs.death_state !== 'alive' || rs.weakened}<button type="button" class="mini" data-modal="{idp}modal-death"><span class="gem"></span>{rs.death_state === 'alive' ? 'Weakened' : 'Down'}…</button>{/if}
          {#if rs.subduing && rs.death_state === 'alive'}<button type="button" class="mini" data-modal="{idp}modal-subdual"><span class="gem"></span>{rs.subdual_taken ? `${rs.subdual_taken} subdual` : 'Subdual'}…</button>{/if}
        </form>
      </div>
      {#if rs.states?.length}<div class="state-row"><StateToggles states={rs.states} {base} /></div>{/if}
      {#if rs.effects && !rs.is_dead && !retainer.monster}<div class="state-row effect-row"><EffectsStrip effects={rs.effects} {idp} /></div>{/if}
      {#if rs.death_state === 'dead_final'}<div class="is-dead stamp" role="status">☠ Dead — final</div>
      {:else if rs.is_dead}<div class="is-dead stamp" role="status">☠ Dead</div>
      {:else if rs.is_dying}<div class="is-dead stamp" role="status">Dying</div>
      {:else if rs.weakened}<div class="is-dead stamp" role="status">Weakened</div>
      {:else if rs.is_subdued}<div class="is-dead stamp" role="status">Subdued</div>{/if}
    </div>
  </div>

  <hr class="hr">

  <div class="arms">
    <div>
      <WeaponTable sheet={rs} {attacks} {rowOf} {rollOn} who="{retainer.name}'s "
                   modalFor={(atk) => (atk.manageable_item_id ? `modal-item-retainer-${rid}-eq-${atk.manageable_item_id}` : undefined)}
                   missile={asc ? rs.attack_bonus + dexMissile : dexMissile} />
    </div>
    <div>
      <h2 class="sech small" data-testid="retainer-movement">{app.game.terms?.movement}</h2>
      <table class="mv">
        <tbody>
          <tr><td>{bySpeed ? 'Exploring' : 'Exploring, per turn'}</td><td class="m">{move.explore}</td></tr>
          <tr><td>{bySpeed ? 'Encounter' : 'Encounter, per round'}</td><td class="m">{move.encounter}</td></tr>
          <tr><td>Overland, per day</td><td class="m">{rs.movement_overland} {app.game.overland === 'travel_points' ? 'Travel Points' : 'mi'}</td></tr>
        </tbody>
      </table>
    </div>
  </div>
{/snippet}

{#snippet possessions()}
  {@render strip('Possessions')}
  <div class="cols2">
    <div class="fcol">
      <Ribbon text="Equipment" />
      <ScrollArea style="flex:1" label="{retainer.name}'s equipment">
        <div class="inv-accordion">
          {#if group}<InvPane {group} prefix="retainer-{rid}" open={true} {meta} weighed={!rs.slot_encumbrance} />{/if}
        </div>
      </ScrollArea>
    </div>
    <div class="fcol">
      <Ribbon text="Their Own" />
      <div class="ret-note">
        <p>What {retainer.name} carries is theirs, not {pc.name}'s: it is not counted in your wealth or your load.</p>
        <p><b>To give</b> them something, open the item on your own sheet and <i>Move</i> it to {retainer.name}.
          <b>To take</b> it back, open it here and <i>Move</i> it to {pc.name}.</p>
        <p>Equipping is the referee's call: a retainer may use any gear you hand them.</p>
      </div>
      <Ribbon text="Service" style="margin-top:14px" />
      <div class="ret-note">
        <p>Loyalty <b class={['num', retainer.loyalty <= 4 && 'loy-low']}>{retainer.loyalty}</b>{#if retainer.role} · {retainer.role}{/if}. Edit both on their Record.</p>
        <form method="post" action="{base}/remove" class="inline-form" onsubmit={confirmDismiss}>
          <button class="gbtn danger" type="submit"><span class="gem"></span>Dismiss {retainer.name}</button>
        </form>
      </div>
    </div>
  </div>
{/snippet}

{#snippet grimoireHead()}
  {@render strip('Grimoire')}
  <p class="hint ret-rest">{retainer.name} rests with {pc.name}: a night's or a day's rest on your sheet refreshes their spells, powers and daily abilities.</p>
{/snippet}

<Sheaf {leaves} key="retainer-{rid}">
  {#snippet page(leaf)}
    {#if leaf.id === 'ret-1'}{@render record()}
    {:else if leaf.id === 'ret-2'}{@render possessions()}
    {:else}<GrimoireSheet sheet={rs} {base} {group} {idp} head={grimoireHead} innate scribe={false} />{/if}
  {/snippet}
</Sheaf>

{#if rs.death_state !== 'alive' || rs.weakened}
  <Overlay id="{idp}modal-death" label="{retainer.name}: death">
    <div class="ov-head"><h3>Hit Points — {rs.current_hp} / {rs.max_hp}</h3><button class="x" data-close>×</button></div>
    <div class="ov-body"><DeathPanel sheet={rs} {base} strict={pc.strict_mode} /></div>
  </Overlay>
{/if}

{#if rs.subduing && rs.death_state === 'alive'}
  <Overlay id="{idp}modal-subdual" label="{retainer.name}: subdual damage">
    <div class="ov-head"><h3>Subdual — {rs.subdual_taken} / {rs.current_hp} hp</h3><button class="x" data-close>×</button></div>
    <div class="ov-body">
      <form method="post" action="{base}/hp/damage" data-reset>
        <input type="hidden" name="subdual" value="true">
        <div class="inline-form"><input type="number" name="amount" value="1" min="0" aria-label="Subdual damage"><button class="btn" type="submit">Subdual damage</button></div>
      </form>
      {#if rs.subdual_taken > 0}
        {#if rs.subdual_recovery}
          <form method="post" action="{base}/hp/subdual/recover">
            <div class="inline-form"><input type="number" name="hours" value="1" min="1" max="24" aria-label="Hours of rest"><button class="btn" type="submit">Recover</button></div>
          </form>
        {/if}
        <form method="post" action="{base}/hp/subdual/clear"><button class="btn" type="submit">Clear subdual</button></form>
      {/if}
      {#if rs.subdual_recovery}
        <p class="hint">Recovers {rs.subdual_recovery} an hour; magical healing heals it first. Bladed weapons: −2 Attack, half damage.</p>
      {:else}
        <p class="hint">Healing doesn't touch subdual damage; clear it after the fight.</p>
      {/if}
    </div>
  </Overlay>
{/if}

{#if magical}
  <SpellsDrawer sheet={rs} {base} {idp} />
  {#if rs.mental_powers.length}<PowersDrawer sheet={rs} {base} {idp} />{/if}
  {#each spellRows as row (row.modal_id)}<SpellModal {row} {base} {idp} able={rs.can_act} />{/each}
  {#if rs.effects}<EffectModals effects={rs.effects} {base} {idp} />{/if}
  {#each rs.innate_abilities as ab (ab.id)}<InnateModal {ab} {base} {idp} able={rs.can_act} />{/each}
{/if}
