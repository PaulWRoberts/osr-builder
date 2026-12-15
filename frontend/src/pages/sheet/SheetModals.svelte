<script>
  // The sheet's stat / action overlays (everything but inventory and drawers).
  import Overlay from '../../components/Overlay.svelte';
  import DetailCard from '../../components/DetailCard.svelte';
  import SpellModal from './SpellModal.svelte';
  import EffectModals from './EffectModals.svelte';
  import InnateModal from './InnateModal.svelte';
  import DeathPanel from './DeathPanel.svelte';
  import FaithPicker from '../../components/FaithPicker.svelte';
  import PortraitPicker from '../../components/PortraitPicker.svelte';
  import { overlay } from '../../lib/overlay.svelte.js';
  import { md, signed } from '../../lib/format.js';
  import { attackCells } from '../../lib/sheaf.js';
  import { app } from '../../lib/state.svelte.js';
  import { rollClick } from '../../lib/rolls.svelte.js';

  let { data } = $props();
  const sheet = $derived(data.sheet);
  const cid = $derived(data.character_id);
  const base = $derived(`/character/${cid}`);
  const spellRows = $derived(sheet.spell_lists.flatMap((b) => b.levels.flatMap((l) => l.rows)));
  const table = $derived(sheet.encumbrance_table);
  const se = $derived(sheet.slot_encumbrance);
  const terms = $derived(app.game.terms ?? {});
  // Dolmenwood reads movement as a bare Speed (40), OSE as feet (120′).
  const bySpeed = $derived(app.game.movement_display === 'speed');
  // One row per movement band, plus the closing "cannot move" row: a band's
  // range runs from the previous upper limit + 1 up to its own.
  const range = (uppers, i) => `${i === 0 ? 0 : uppers[i - 1] + 1}–${uppers[i]}`;
  const slotRows = $derived(se ? [
    ...se.movement.map((mv, i) => ({ move: bySpeed ? `${se.encounter[i]}` : `${mv}′ (${se.encounter[i]}′)`,
      equipped: range(se.equipped_bands, i), packed: range(se.packed_bands, i) })),
    { move: 'Cannot move', equipped: `${se.equipped_bands[se.equipped_bands.length - 1] + 1}+`,
      packed: `${se.packed_bands[se.packed_bands.length - 1] + 1}+` },
  ] : []);
  const slotCurrent = $derived(se ? (se.band ?? se.movement.length) : -1);
  const bonus = (n) => (n >= 0 ? `+${n}` : `${n}`);

  // Energy drain: confirm, as the old inline onsubmit did.
  function confirmDrain(event) {
    const levels = event.currentTarget.elements.levels.value;
    if (!confirm(`Energy drain ${levels} level(s)? This is permanent.`)) event.preventDefault();
  }

</script>

{#snippet loadout()}
  <label class="f"><span class="lab">Spell loadout</span>
    <select name="mode">
      <option value="restore">Restore previous</option>
      <option value="clear">Clear all</option>
      <option value="keep">Keep as-is</option>
    </select>
  </label>
{/snippet}

<!-- feature / item detail: filled from the trigger -->
<Overlay id="modal-feature" label="Detail">
  <div class="ov-head"><h3 data-role="title">{overlay.payload.title || 'Detail'}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <p data-role="text" style="font-size:15px;margin:0">{@html overlay.payload.text ?? ''}</p>
    {#if overlay.payload.uses}<p class="hint" data-role="uses" style="margin:10px 0 0">{overlay.payload.uses}</p>{/if}
    {#if overlay.payload.spellDetail}
      {#key overlay.payload}
        <details data-role="spell" style="margin-top:10px">
          <summary>Spell details</summary>
          <div data-role="spell-body" style="margin-top:6px"><DetailCard card={overlay.payload.spellDetail} /></div>
        </details>
      {/key}
    {/if}
  </div>
</Overlay>

<Overlay id="modal-ac" label="Armour Class">
  <div class="ov-head"><h3>Armour Class</h3><button class="x" data-close>×</button></div>
  <div class="ov-body" style="font-size:14px">
    <p style="margin:0 0 6px">
      Armour Class <strong>{sheet.ac_system === 'ascending' ? sheet.ac_ascending : sheet.ac_descending}</strong>
      {#if !app.game.ac_system_pinned}<span class="muted">({sheet.ac_system === 'ascending' ? `descending ${sheet.ac_descending}` : `ascending ${sheet.ac_ascending}`})</span>{/if}
    </p>
    <ul style="list-style:none;margin:0;padding:0">
      {#each sheet.ac_lines as ln, i (i)}
        <li style="margin:2px 0">
          <strong>{ln.source}:</strong> {ln.effect}
          {#if ln.conditional}<span class="muted"> — {ln.note}</span>{/if}
        </li>
      {/each}
    </ul>
  </div>
</Overlay>

{#if sheet.individual_initiative}
  <Overlay id="modal-init" label="Initiative">
    <div class="ov-head"><h3>Initiative</h3><button class="x" data-close>×</button></div>
    <div class="ov-body" style="font-size:14px">
      <p style="margin:0 0 6px">Initiative modifier <strong>{signed(sheet.initiative_modifier)}</strong></p>
      {#each sheet.initiative_notes ?? [] as note (note)}<p class="muted" style="margin:0 0 6px">{note}</p>{/each}
      <ul style="list-style:none;margin:0;padding:0">
        {#each sheet.initiative_lines as ln, i (i)}
          <li style="margin:2px 0">
            <strong>{ln.source}:</strong>
            {bonus(ln.bonus)}
            {#if ln.conditional}<span class="muted"> — {ln.note}</span>{/if}
          </li>
        {/each}
      </ul>
    </div>
  </Overlay>
{/if}

{#each sheet.saves as s (s.name)}
  <Overlay id="modal-save-{s.name}" label="{s.label} save">
    <div class="ov-head"><h3>{s.label}</h3><button class="x" data-close>×</button></div>
    <div class="ov-body" style="font-size:14px">
      <p style="margin:0 0 6px">Base <strong>{s.base}</strong> → Modified <strong>{s.modified}</strong></p>
      {#if s.lines.length}
        <ul style="list-style:none;margin:0;padding:0">
          {#each s.lines as ln, i (i)}
            <li style="margin:2px 0">
              <strong>{ln.source}:</strong>
              {ln.bonus >= 0 ? `+${ln.bonus} bonus` : `${ln.bonus} penalty`}
              {#if ln.conditional}<span class="muted"> — {ln.note}</span>{/if}
            </li>
          {/each}
        </ul>
      {:else}
        <p class="muted" style="margin:0">No modifiers — base value applies.</p>
      {/if}
    </div>
  </Overlay>
{/each}

{#each sheet.skills ?? [] as k (k.id)}
  <Overlay id="modal-skill-{k.id}" label="{k.name} skill">
    <div class="ov-head"><h3>{k.name}</h3><button class="x" data-close>×</button></div>
    <div class="ov-body" style="font-size:14px">
      {#if k.class_id}
        <p style="margin:0 0 6px" data-testid="skill-base">Base <strong>{k.start_display}</strong>
          · <span class="num" style="font-family:var(--num)">+{k.points}</span>
          expertise point{k.points === 1 ? '' : 's'} → <strong>{k.base_display}</strong></p>
      {:else}
        <p style="margin:0 0 6px" data-testid="skill-base">Base <strong>{k.base_display}</strong></p>
      {/if}
      {#if k.lines.length}
        <ul style="list-style:none;margin:0 0 6px;padding:0">
          {#each k.lines as ln, i (i)}
            <li style="margin:2px 0">
              <strong>{ln.source}:</strong> {ln.effect}
              {#if ln.conditional}<span class="muted"> — {ln.note}</span>{/if}
            </li>
          {/each}
        </ul>
      {:else if k.target === k.base}
        <p class="muted" style="margin:0 0 6px">No modifiers — base value applies.</p>
      {/if}
      <p style="margin:0">Modified <strong>{k.display}</strong>{#if k.when}<span class="muted"> — {k.when}</span>{/if}</p>
    </div>
  </Overlay>
{/each}

{#each sheet.abilities as ab (ab.ability)}
  <Overlay id="modal-ability-{ab.ability}" label={ab.ability}>
    <div class="ov-head"><h3>{ab.ability}</h3><button class="x" data-close>×</button></div>
    <div class="ov-body" style="font-size:14px">
      <p style="margin:0 0 6px">Base <strong>{ab.base_score}</strong> → Computed <strong>{ab.score}</strong></p>
      {#if ab.lines.length}
        <ul style="list-style:none;margin:0 0 10px;padding:0">
          {#each ab.lines as ln, i (i)}
            <li style="margin:2px 0">
              <strong>{ln.source}:</strong> {ln.effect}
              {#if ln.conditional}<span class="muted"> — conditional{#if ln.note} ({ln.note}){/if}</span>{/if}
            </li>
          {/each}
        </ul>
      {:else}
        <p class="muted" style="margin:0 0 10px">No modifiers — base value applies.</p>
      {/if}
      {#if ab.table?.length}
        <div class="subhead" style="margin:0 0 4px">At {ab.ability} {ab.score}</div>
        <table class="kv" style="width:100%">
          <tbody>
            {#each ab.table as c, i (i)}
              <tr><td>{c.label}{#if c.note} <span class="muted">{c.note}</span>{/if}</td><td class="num">{#if /^\d-in-6$/.test(c.value)}<button type="button" class="rollfig"
                onclick={rollClick(cid, 'column', `${ab.ability}:${c.label}`, { inCampaign: !!data.roll_campaign })}
                aria-label="Roll {c.label} ({c.value})" title="Roll {c.label}">{c.value}</button>{:else}{c.value}{/if}</td></tr>
            {/each}
          </tbody>
        </table>
      {/if}
    </div>
  </Overlay>
{/each}

{#each spellRows as row (row.modal_id)}<SpellModal {row} {base} able={sheet.can_act} {cid} inCampaign={!!data.roll_campaign} />{/each}
<EffectModals effects={sheet.effects} {base} />

{#each sheet.innate_abilities as ab (ab.id)}<InnateModal {ab} {base} able={sheet.can_act} />{/each}

<Overlay id="modal-drain" label="Energy Drain">
  <div class="ov-head"><h3>Energy Drain</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <p class="muted small">
      Permanently drains experience levels LIFO from the most recently advanced
      class.  Removes the matching Hit Dice and now-inaccessible spells.
      This is a GM action and cannot be undone.
    </p>
    <form method="post" action="{base}/energy-drain" onsubmit={confirmDrain} data-reset>
      <div class="inline-form">
        <input type="number" name="levels" value="1" min="1">
        <label><input type="radio" name="xp_mode" value="midpoint"> Midpoint</label>
        <label><input type="radio" name="xp_mode" value="new_min" checked> New min</label>
        <button class="btn danger" type="submit">Drain</button>
      </div>
    </form>
  </div>
</Overlay>

{#each sheet.advancement.filter((a) => a.training_required) as adv (adv.class_id)}
  {@const tr = `${base}/training/${adv.class_id}`}
  {@const t = adv.training}
  <Overlay id="modal-training-{adv.class_id}" label="Training: {adv.name}">
    <div class="ov-head">
      <h3>{adv.name}: training for level {adv.next_level}</h3>
      <button class="x" data-close>×</button>
    </div>
    <div class="ov-body">
      {#if !t}
        <p class="muted small">
          The Training rule is in play: this character can't reach level {adv.next_level}, and gains
          no experience, until training is done. Each week is paid as it is trained.
        </p>
        <form method="post" action="{tr}/start" data-reset>
          <p><label><input type="radio" name="method" value="mentor" checked>
            With a mentor (their class, higher level): 1d4 weeks at <strong>{adv.training_rates.mentor.toLocaleString('en-GB')}gp</strong> a week</label></p>
          <p><label><input type="radio" name="method" value="alone">
            Alone: twice the weeks at <strong>{adv.training_rates.alone.toLocaleString('en-GB')}gp</strong> a week (half the total cost)</label></p>
          <p class="inline-form"><label>Mentor <input name="mentor_name" maxlength="120" placeholder="optional"></label></p>
          {#if !sheet.strict_mode}
            <p class="inline-form"><label>Weeks <input type="number" name="weeks" min="1" max="52" placeholder="roll 1d4" style="width:7em"></label></p>
            <p class="muted small">Leave weeks blank to roll 1d4, or enter the referee's call.</p>
          {:else}
            <p class="muted small">Strict Mode: the weeks are rolled (1d4); the referee may change them.</p>
          {/if}
          <button class="btn solid" type="submit">Start training</button>
        </form>
      {:else}
        <p>{t.mentor ? `Training with a mentor${t.mentor_name ? ` (${t.mentor_name})` : ''}` : 'Training alone'}:
          week <span class="stat-big">{t.weeks_done}</span> of {t.weeks_total}
          {#if !t.mentor}<span class="muted small">({t.weeks} doubled)</span>{/if}</p>
        <p class="muted small">Paid so far: {t.gp_paid.toLocaleString('en-GB')}gp.
          {#if !t.complete}Next week: {t.week_cost_gp.toLocaleString('en-GB')}gp from carried coins.{/if}</p>
        {#if t.complete}
          <p>Training is complete.</p>
          <button type="button" class="btn solid" data-modal="modal-levelup-{adv.class_id}">Level up → {adv.next_level}</button>
        {:else}
          <form method="post" action="{tr}/week" class="inline-form">
            <button class="btn solid" type="submit">Train a week ({t.week_cost_gp.toLocaleString('en-GB')}gp)</button>
          </form>
        {/if}
        {#if !sheet.strict_mode}
          <form method="post" action="{tr}/weeks" class="inline-form" style="margin-top:8px" data-reset>
            <label>Base weeks <input type="number" name="weeks" min="1" max="52" value={t.weeks} style="width:5em"></label>
            <button class="btn" type="submit">Set</button>
          </form>
          <form method="post" action="{tr}/abandon" class="inline-form" style="margin-top:6px">
            <button class="btn danger" type="submit" title="Gold already paid is not refunded">Abandon training</button>
          </form>
        {/if}
      {/if}
    </div>
  </Overlay>
{/each}

{#each sheet.level_up_modals as m (m.class_id)}
  {@const lu = `${base}/level-up/${m.class_id}`}
  <Overlay id="modal-levelup-{m.class_id}" label="Level Up: {m.class_name}">
    <div class="ov-head">
      <h3>{m.class_name} — Level {m.next_level}</h3>
      <button class="x" data-close>×</button>
    </div>
    <div class="ov-body">
      {#if m.at_name_level}
        <p class="muted small">
          Past name level — gains a flat <strong>+{m.flat_hp}</strong> HP. No Hit Die is rolled.
        </p>
        <form method="post" action="{lu}/confirm" class="inline-form">
          <button class="btn solid" type="submit">Confirm Level Up</button>
        </form>
        <form method="post" action="{lu}/cancel" class="inline-form" style="margin-top:6px">
          <button class="btn" type="submit">Cancel</button>
        </form>
      {:else}
        <p class="muted small">
          Rolls <strong>{m.hit_die}</strong> for the new level. CON modifier:
          <strong>{signed(m.con_mod)}</strong> (applied as part of total HP).
        </p>
        {#if m.hp_best_of}
          <p class="rule-active"><strong>{m.hp_best_of}</strong> &mdash; roll twice and keep the better.</p>
        {/if}
        {#if m.pending === null || m.pending === undefined}
          <form method="post" action="{lu}/roll" class="inline-form">
            <button class="btn solid" type="submit">Roll HP</button>
          </form>
        {:else}
          <p>Rolled: <span class="stat-big">{m.pending}</span>
            {#if m.pending_dice?.length > 1}<span class="muted small">(best of {m.pending_dice.join(' and ')})</span>{/if}</p>
          <div class="inline-form" style="gap:6px">
            {#if !m.strict_mode}
              <form method="post" action="{lu}/roll" class="inline-form">
                <button class="btn" type="submit">Re-roll</button>
              </form>
            {/if}
            <form method="post" action="{lu}/confirm" class="inline-form">
              <button class="btn solid" type="submit">Confirm Level Up</button>
            </form>
          </div>
        {/if}
        {#if !(m.strict_mode && m.pending !== null && m.pending !== undefined)}
          <!-- Strict Mode: a rolled hit die is locked; cancelling it would only reopen the roll. -->
          <form method="post" action="{lu}/cancel" class="inline-form" style="margin-top:6px">
            <button class="btn" type="submit">Cancel</button>
          </form>
        {/if}
      {/if}
      {#if sheet.level_choices.length}
        <p class="muted small" style="margin-top:8px">
          You have selections to make below (new proficiencies, talents or skill points) — they appear on your sheet after confirming.
        </p>
      {/if}
    </div>
  </Overlay>
{/each}

<Overlay id="modal-matrix" label="Attack">
  <div class="ov-head"><h3>Attack — {#if sheet.ac_system === 'ascending'}Attack Bonus {signed(sheet.attack_bonus)}{:else}THAC0 {sheet.thac0}{/if}</h3><button class="x" data-close>×</button></div>
  <div class="ov-body matrix" style="font-size:14px">
    <p style="margin:0 0 6px">
      {#if sheet.ac_system === 'ascending'}Attack Bonus <strong>{signed(sheet.attack_bonus)}</strong>{:else}THAC0 <strong>{sheet.thac0}</strong>{/if}
    </p>
    {#if sheet.attack_lines.length}
      <ul style="list-style:none;margin:0 0 10px;padding:0">
        {#each sheet.attack_lines as ln, i (i)}
          <li style="margin:2px 0">
            <strong>{ln.source}:</strong>
            {ln.bonus >= 0 ? `+${ln.bonus} bonus` : `${ln.bonus} penalty`}
            {#if ln.conditional}<span class="muted"> — {ln.note}</span>{/if}
          </li>
        {/each}
      </ul>
    {/if}
    {#if sheet.ac_system !== 'ascending'}
      <p class="hint">Roll needed to hit each descending Armour Class (before per-weapon bonuses).</p>
      <div class="cells">
        {#each attackCells(sheet) as c (c.desc)}
          <div>
            <div class="ac">{c.desc === 9 ? 'AC 9' : c.desc}</div>
            <div class="hit">{c.roll}</div>
          </div>
        {/each}
      </div>
    {/if}
  </div>
</Overlay>

{#if table}
  <Overlay id="modal-encumbrance" label="Encumbrance">
    <div class="ov-head"><h3>Encumbrance</h3><button class="x" data-close>×</button></div>
    <div class="ov-body">
      {#if sheet.carried_weight_cn !== null}
        <div class="kv"><span class="k">Carried</span><span class="v">{sheet.carried_weight_cn} / {sheet.max_load} cn</span></div>
      {/if}
      {#if sheet.current_weight_band}
        <div class="kv"><span class="k">Current band</span><span class="v stamp">{sheet.current_weight_band}</span></div>
      {/if}
      {#if table.mode === 'basic'}
        <form method="post" action="{base}/carrying-treasure" class="inline-form" style="margin:8px 0;">
          <input type="hidden" name="value" value={sheet.carrying_treasure ? 'false' : 'true'}>
          <button class="btn" type="submit">{sheet.carrying_treasure ? 'Carrying treasure ✓' : 'Not carrying treasure'}</button>
        </form>
      {/if}
      <table class="dtable" style="margin-top:12px">
        <thead>
          <tr>
            <th></th>
            {#each table.columns as col, i (i)}<th class="n">{col}</th>{/each}
          </tr>
        </thead>
        <tbody>
          {#each table.rows as row, i (i)}
            <tr style={row.is_current_row ? 'background:var(--ink);color:var(--paper-hi)' : ''}>
              <td>{row.label}</td>
              {#each row.movements as mv, j (j)}<td class="n">{mv}{bySpeed ? '' : '′'}</td>{/each}
            </tr>
          {/each}
        </tbody>
      </table>
      {#if sheet.treasure_weight_cn}
        <div class="kv" style="margin-top:8px"><span class="k">Treasure weight</span><span class="v">{sheet.treasure_weight_cn} cn</span></div>
      {/if}
    </div>
  </Overlay>
{/if}

{#if se}
  <Overlay id="modal-slot-encumbrance" label="Encumbrance">
    <div class="ov-head"><h3>Encumbrance</h3><button class="x" data-close>×</button></div>
    <div class="ov-body">
      <div class="kv"><span class="k">{terms.equipped}</span><span class="v">{se.equipped} / {se.equipped_bands[se.equipped_bands.length - 1]}</span></div>
      <div class="kv"><span class="k">{terms.packed}</span><span class="v">{se.packed} / {se.packed_bands[se.packed_bands.length - 1]}</span></div>
      {#if se.str_shift !== 0}
        <div class="kv"><span class="k">STR modifier</span><span class="v">{se.str_shift > 0 ? '+' : '−'}{Math.abs(se.str_shift)} {terms.packed?.toLowerCase()} per band</span></div>
      {/if}
      <table class="dtable" style="margin-top:12px">
        <thead>
          <tr><th>{terms.movement}</th><th class="n">{terms.equipped}</th><th class="n">{terms.packed}</th></tr>
        </thead>
        <tbody>
          {#each slotRows as row, i (i)}
            <tr style={i === slotCurrent ? 'background:var(--ink);color:var(--paper-hi)' : ''} data-testid={i === slotCurrent ? 'slot-current-row' : undefined}>
              <td>{row.move}</td><td class="n">{row.equipped}</td><td class="n">{row.packed}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      <p class="hint">{se.page}</p>
    </div>
  </Overlay>
{/if}

{#if sheet.faith || sheet.faith_offer}
  {@const f = sheet.faith?.card}
  <Overlay id="modal-faith" label="Faith">
    <div class="ov-head"><h3>{f ? `${f.name}, ${f.epithet}` : 'Faith'}</h3><button class="x" data-close>×</button></div>
    <div class="ov-body">
      {#if f}
        <p class="muted small">{f.page} · worshippers {f.alignments_label}</p>
        <div class="prose">{@html md(f.description)}</div>
        <dl class="faith-facts">
          <div><dt>Holy symbol</dt><dd>{f.holy_symbol}</dd></div>
          <div><dt>Holy garb</dt><dd>{f.holy_garb}</dd></div>
          <div><dt>Prayer</dt><dd>{f.prayer}</dd></div>
          <div><dt>Strictures</dt><dd>{f.strictures}</dd></div>
          {#if f.cleric_weapons_label}<div><dt>Cleric weapons</dt><dd>{f.cleric_weapons_label}</dd></div>{/if}
        </dl>
        <h4>Marks of servitude</h4>
        <ul class="faith-marks">
          {#each f.marks as m (m.level)}
            {@const earned = sheet.faith.marks_earned.some((e) => e.level === m.level)}
            <li class={earned ? '' : 'muted'}><strong>{m.ordinal}-level spells:</strong> {m.text}{#if !earned} <em>(not yet)</em>{/if}</li>
          {/each}
        </ul>
        <h4>Alternative spells</h4>
        <ul class="faith-spells">
          {#each f.spells as s (s.id)}<li><span class="num">{s.level}</span>. {s.name} <span class="muted small">in place of {s.replaces_name}</span></li>{/each}
        </ul>
      {/if}
      {#if sheet.faith_offer}
        <details class="faith-change" open={!f}>
          <summary>{f ? 'Change faith' : 'Join a cult'}</summary>
          <FaithPicker groups={sheet.faith_options} selected={f?.id ?? null} action="{base}/cult" />
        </details>
      {/if}
    </div>
  </Overlay>
{/if}

<Overlay id="modal-portrait" label="Choose a portrait" class="portrait-modal">
  <div class="ov-head"><h3>Portrait</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <form method="post" action="{base}/portrait">
      {#if data.portraits?.length}
        <PortraitPicker choices={data.portraits} selected={data.portrait?.id ?? null}
                        open={overlay.id === 'modal-portrait'}>
          {#snippet actions(picked)}
            <button class="btn solid" type="submit" data-close disabled={!picked}>Use this portrait</button>
          {/snippet}
        </PortraitPicker>
      {:else}
        <p class="hint">This game has no portraits yet.</p>
      {/if}
    </form>
  </div>
</Overlay>

<Overlay id="modal-notes" label="Edit notes">
  <div class="ov-head"><h3>Notes</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    <form method="post" action="{base}/notes/set">
      <textarea name="notes" rows="8" value={sheet.notes}></textarea>
      <div class="row-actions" style="margin-top:12px">
        <button class="btn solid" type="submit" data-close>Save notes</button>
      </div>
    </form>
  </div>
</Overlay>

<Overlay id="modal-rest" label="Rest">
  <div class="ov-head"><h3>Rest</h3><button class="x" data-close>×</button></div>
  <div class="ov-body">
    {#if sheet.death_state !== 'alive'}
      <p class="hint">A character who is down can't rest.</p>
    {:else}
      {#if sheet.weakened}<p class="hint">Full-day rest heals nothing while weakened.</p>{/if}
      {#if sheet.spells.length}
        <div class="ov-section">
          <h4>Night Rest — Memorise Spells</h4>
          <form method="post" action="{base}/rest/night">
            {@render loadout()}
            <button class="btn solid" type="submit" data-close>Rest &amp; Memorise</button>
          </form>
        </div>
      {/if}
      <div class="ov-section">
        <h4>Full Day Rest</h4>
        {#if sheet.pending_rest_heal === null || sheet.pending_rest_heal === undefined}
          <form method="post" action="{base}/rest/full-day/roll">
            <button class="btn solid" type="submit">Roll 1d3</button>
          </form>
        {:else}
          <p style="margin:0 0 8px">Rolled: <span class="stat-big">{sheet.pending_rest_heal}</span></p>
          {#if !sheet.strict_mode}
            <form method="post" action="{base}/rest/full-day/roll" style="margin-bottom:6px">
              <button class="btn" type="submit">Re-roll</button>
            </form>
          {/if}
          <form method="post" action="{base}/rest/full-day">
            {#if sheet.spells.length}
              {@render loadout()}
            {:else}
              <input type="hidden" name="mode" value="keep">
            {/if}
            <button class="btn solid" type="submit" data-close>Full Day Rest</button>
          </form>
        {/if}
      </div>
    {/if}
  </div>
</Overlay>

<Overlay id="pop-hp" kind="pop" label="Hit points">
  <h4>Hit Points — {sheet.current_hp} / {sheet.max_hp}</h4>
  {#if sheet.bonus_hp > 0}<p class="hint" style="margin:0 0 6px">Includes {sheet.bonus_hp} bonus hp ({[...sheet.states.filter((st) => st.bonus_hp_left > 0), ...sheet.effects.active.filter((e) => e.bonus_hp_left > 0)].map((st) => st.name).join(', ')}): lost first, gone when switched off or ended.</p>{/if}
  {#if !sheet.is_dead}
    <form method="post" action="{base}/hp/damage" data-reset>
      <div class="inline-form"><input type="number" name="amount" value="1" min="0"><button class="btn" type="submit">Damage</button>
        {#if sheet.subduing && sheet.death_state === 'alive'}<label class="hint"><input type="checkbox" name="subdual" value="true"> Subdual</label>{/if}</div>
    </form>
    <form method="post" action="{base}/hp/heal" data-reset>
      <div class="inline-form"><input type="number" name="amount" value="1" min="0"><button class="btn" type="submit">Heal</button>
        <label class="hint"><input type="checkbox" name="magical" value="true"> Magical</label></div>
    </form>
    <form method="post" action="{base}/hp/set">
      <div class="inline-form"><input type="number" name="value" value={sheet.current_hp} min={sheet.deaths_door ? -10 : 0} max={sheet.max_hp + sheet.bonus_hp}><button class="btn solid" type="submit">Set</button></div>
    </form>
    {#if sheet.subduing && sheet.subdual_taken > 0}
      <form method="post" action="{base}/hp/subdual/clear">
        <div class="inline-form"><span>Subdual <strong>{sheet.subdual_taken}</strong>{#if sheet.is_subdued}{' — subdued'}{/if}</span><button class="btn" type="submit">Clear</button></div>
      </form>
      {#if sheet.subdual_recovery}
        <form method="post" action="{base}/hp/subdual/recover">
          <div class="inline-form"><input type="number" name="hours" value="1" min="1" max="24" aria-label="Hours of rest"><button class="btn" type="submit">Recover</button>
            <span class="hint">{sheet.subdual_recovery} an hour</span></div>
        </form>
      {/if}
    {/if}
    {#if sheet.subduing && sheet.subdual_recovery && sheet.death_state === 'alive'}
      <p class="hint">Bladed weapons: −2 Attack, half damage.</p>
    {/if}
  {/if}
  <DeathPanel {sheet} {base} strict={sheet.strict_mode} />
</Overlay>

<Overlay id="pop-weapon-sets" kind="pop" label="Weapon sets">
  <h4>Weapon sets</h4>
  <form method="post" action="{base}/loadout/1/save">
    <div class="inline-form"><span>Save current weapons to</span>
      <button class="btn solid" type="submit" aria-label="Save current weapons to weapon set I">I</button>
      <button class="btn solid" type="submit" formaction="{base}/loadout/2/save" aria-label="Save current weapons to weapon set II">II</button></div>
  </form>
  <p class="hint" style="margin:4px 0 0">Hands only. Saving empty hands empties the set.</p>
</Overlay>

<Overlay id="pop-temp" kind="pop" label="Temporary modifier">
  <h4><span data-role="ability">{overlay.payload.ability || 'Ability'}</span> — temporary</h4>
  <form method="post" action="{base}/abilities/temp-modifier" id="temp-mod-form">
    <input type="hidden" name="ability" id="temp-mod-ability" value={overlay.payload.ability ?? ''}>
    <div class="inline-form"><input type="number" name="value" id="temp-mod-value" value={overlay.payload.tempDelta ?? 0} step="1"><button class="btn solid" data-close type="submit">Set</button></div>
  </form>
  <p class="hint" style="margin:4px 0 0">Signed, e.g. −2 for drain.</p>
</Overlay>
