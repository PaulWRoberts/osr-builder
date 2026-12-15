<script>
  // HP · weapon proficiencies · starting spells · feature choices (was
  // class_setup.html + its counters and csValidate). Picks start from the
  // server's view, which includes every pick made so far: each one is saved as
  // it is made (savePicks), so a roll that refreshes the page keeps them. Next
  // waits until every section is exactly spent.
  import { SvelteSet } from 'svelte/reactivity';
  import { savePicks } from '../../lib/state.svelte.js';
  import BookEntry from '../../components/BookEntry.svelte';
  import FaithPicker from '../../components/FaithPicker.svelte';
  import { signed, spellTerms } from '../../lib/format.js';
  import { app } from '../../lib/state.svelte.js';

  let { data } = $props();
  const d = $derived(data);
  const required = $derived(d.required ?? 0);

  // ── proficiencies ──
  let profWeapons = $derived((d.weapons ?? []).filter((w) => w.selected).map((w) => w.id));
  let profSpecial = $derived((d.weapons ?? []).filter((w) => w.specialised).map((w) => w.id));
  const profSpent = $derived(profWeapons.length + profSpecial.length);
  function toggleWeapon(id, on) {
    profWeapons = on ? [...profWeapons, id] : profWeapons.filter((x) => x !== id);
    if (!on) profSpecial = profSpecial.filter((x) => x !== id);
    remember();
  }
  function toggleSpecial(id, on) {
    profSpecial = on ? [...profSpecial, id] : profSpecial.filter((x) => x !== id);
    // Specialising implies proficiency.
    if (on && !profWeapons.includes(id)) profWeapons = [...profWeapons, id];
    remember();
  }

  // ── spells: one grid per (class, kind) ──
  const spellGrids = $derived((d.caster_classes ?? []).filter((c) => c.caster_type !== 'divine' && !c.books).flatMap((c) => [
    { key: `spell_${c.class_id}`, required: c.required, candidates: c.candidates },
    ...(c.cantrip_required ? [{ key: `cantrip_${c.class_id}`, required: c.cantrip_required, candidates: c.cantrip_candidates }] : []),
  ]));
  let learned = $derived(Object.fromEntries(spellGrids.map((g) => [g.key, g.candidates.filter((s) => s.selected).map((s) => s.id)])));
  function toggleLearn(grid, id) {
    const cur = learned[grid.key] ?? [];
    if (cur.includes(id)) learned = { ...learned, [grid.key]: cur.filter((x) => x !== id) };
    else if (cur.length < grid.required) learned = { ...learned, [grid.key]: [...cur, id] };
    else return;
    remember();
  }
  // A class with premade starting books (DPB p72) rolls or chooses one book.
  const bookClasses = $derived((d.caster_classes ?? []).filter((c) => c.books));
  let bookPick = $derived(Object.fromEntries(bookClasses.map((c) => [c.class_id, c.books.find((b) => b.selected)?.index ?? null])));
  function chooseBook(c, index) {
    bookPick = { ...bookPick, [c.class_id]: index };
    remember();
  }
  const expanded = new SvelteSet();
  function toggleExpand(event, key) {
    if (event.target.closest('.btn-learn, input')) return;
    if (expanded.has(key)) expanded.delete(key); else expanded.add(key);
  }
  // A starting book's spell opens in place; the click must not pick the book.
  function readBookSpell(event, key) {
    event.preventDefault();
    event.stopPropagation();
    if (expanded.has(key)) expanded.delete(key); else expanded.add(key);
  }
  // "L1" and "high enough level" (OSE), "R1" and "a Rank" (Dolmenwood).
  const st = $derived(spellTerms(app.game?.terms));

  // ── feature choices (manual-pick grids) ──
  const manualGroups = $derived((d.feature_groups ?? []).filter((g) =>
    !(!g.rolled && g.roll_dice) && !(d.feature_choices_locked && g.roll_dice)));
  let chosen = $derived(Object.fromEntries((d.feature_groups ?? []).map((g) => [g.id, g.options.filter((o) => o.selected).map((o) => o.id)])));
  function toggleChoice(g, id, on) {
    const cur = chosen[g.id] ?? [];
    chosen = { ...chosen, [g.id]: on ? [...cur, id] : cur.filter((x) => x !== id) };
    remember();
  }
  // Parameters some options need (a weapon, a name): option id → value.
  let params = $derived(Object.fromEntries((d.feature_groups ?? []).flatMap((g) => g.options
    .filter((o) => o.param)
    .map((o) => [o.id, o.param_value || (o.param.kind === 'weapon' ? (d.feature_weapon_options?.[0]?.id ?? '') : '')]))));
  function setParam(id, value) {
    params = { ...params, [id]: value };
  }
  const needsParam = (g) => g.options.some((o) => o.param && (chosen[g.id] ?? []).includes(o.id) && !String(params[o.id] ?? '').trim());

  // Everything picked so far, keyed like the form's fields.
  function remember() {
    const picks = {};
    if (d.show_proficiencies) { picks.weapon = profWeapons; picks.specialise = profSpecial; }
    for (const g of spellGrids) picks[g.key] = learned[g.key] ?? [];
    for (const c of bookClasses) picks[`book_${c.class_id}`] = bookPick[c.class_id] === null ? [] : [String(bookPick[c.class_id])];
    for (const g of manualGroups) {
      picks[`choice_${g.id}`] = chosen[g.id] ?? [];
      for (const o of g.options) if (o.param) picks[`param_${o.id}`] = String(params[o.id] ?? '');
    }
    savePicks(`/wizard/${d.draft_id}/picks/class_setup`, picks);
  }

  const valid = $derived(
    (!d.show_proficiencies || profSpent === required)
    && spellGrids.every((g) => (learned[g.key] ?? []).length === g.required)
    && bookClasses.every((c) => bookPick[c.class_id] !== null)
    && manualGroups.every((g) => (chosen[g.id] ?? []).length === g.pick && !needsParam(g)),
  );
  const nextDisabled = $derived(!(d.rolls_ready && valid));
</script>

<h2>HP &amp; Skills</h2>

<section class="class-setup-section">
  <h3>Hit Points</h3>
  <p>
    {d.hp_class_name} rolls
    {#if d.is_multi}one hit die per class{:else}<strong>{d.hit_die}</strong>{/if}
    for level&nbsp;1 HP. CON modifier: <strong>{signed(d.con_mod)}</strong>.
  </p>
  {#if d.reroll_rule}
    <p class="rule-active"><strong>Reroll 1s &amp; 2s at L1</strong> is active &mdash; a hit die
       showing a 1 or 2 must be rolled again until it doesn&rsquo;t.</p>
  {/if}
  {#if d.hp_best_of}
    <p class="rule-active"><strong>{d.hp_best_of}</strong> &mdash; roll two sets and keep the better.</p>
  {/if}
  {#if d.is_multi}
    <p class="muted small">Multi-class HP: <em>floor(average of class rolls)</em> + CON modifier (minimum&nbsp;1).</p>
  {/if}

  {#if d.hp_sets?.length}
    <div class="hp-display">
      {#each d.hp_sets as s, i (i)}
        {#if d.hp_best_of}
          <p class="muted small hp-set-label">{i === 0 ? 'First' : 'Second'} set{#if s.kept}{' '}&mdash; kept{/if}</p>
        {/if}
        {#each s.dice as die, j (j)}
          <div class="stat-row">
            <span>{die.class_name} ({die.hit_die})</span>
            <span class="hp-die">
              {#each die.rerolled as v, k (k)}<s class="hp-rerolled" title="re-rolled">{v}</s>{' '}{/each}
              <span class={['stat-big', die.low && 'hp-low']}>{die.value}</span>
            </span>
          </div>
          {#if die.low}
            <p class="creation-note hp-low-note">A {die.value} &mdash; roll this die again.</p>
          {/if}
        {/each}
        {#if d.hp_best_of || d.is_multi}
          <div class="stat-row muted">
            <span>Set total</span>
            <span>{#if s.kept}<strong>{s.total}</strong>{:else}{s.total}{/if}</span>
          </div>
        {/if}
      {/each}
      {#if d.total_hp !== null && d.total_hp !== undefined}
        <div class="stat-row" style="border-top: 1px solid #c8b89a; margin-top: 6px; padding-top: 6px;">
          <span><strong>Total HP</strong></span>
          <span class="stat-big">{d.total_hp}</span>
        </div>
      {/if}
    </div>
  {:else}
    <div class="hp-display">
      {#each d.hp_dice as die, j (j)}
        <div class="stat-row">
          <span>{die.class_name} ({die.hit_die})</span>
          <span class="stat-big">{d.hp_done ? d.hp_rolls_kept[j] : '—'}</span>
        </div>
      {/each}
      {#if d.hp_done}
        <div class="stat-row" style="border-top: 1px solid #c8b89a; margin-top: 6px; padding-top: 6px;">
          <span><strong>Total HP</strong></span>
          <span class="stat-big">{d.total_hp}</span>
        </div>
      {/if}
    </div>
  {/if}

  {#if d.hp_action}
    <form method="post" action="/wizard/{d.draft_id}/hp/roll" class="inline-form">
      <button type="submit" class="primary">{d.hp_action}</button>
    </form>
  {:else if d.can_reroll_hp}
    <form method="post" action="/wizard/{d.draft_id}/hp/roll" class="inline-form">
      <button type="submit">Re-roll HP</button>
    </form>
  {:else}
    <p class="muted small">Hit points are locked. To re-roll, cancel and start over.</p>
  {/if}
</section>

{#if d.show_faith}
  <section class="class-setup-section faith-section">
    <h3>Faith <span class="muted small">(optional)</span></h3>
    <p>A clerical spell caster may serve a deity or demon lord whose cult admits
       their alignment. A cult swaps some cleric spells for its own, marks its
       servants as they gain each spell level{#if d.faith_cults.some((g) => g.cults.some((c) => c.cleric_weapons_label))}, and a demon lord sets which weapons its clerics may use{/if}.
       Choosing a cult narrows the alignments offered on the next step.</p>
    <FaithPicker groups={d.faith_cults} selected={d.faith_selected} action="/wizard/{d.draft_id}/cult" />
  </section>
{/if}

<form method="post" action="/wizard/{d.draft_id}/hp" id="class-setup-form" class="step-form">
  {#if d.show_proficiencies}
    <section class="class-setup-section">
      <h3>Weapon Proficiencies</h3>
      <p>{d.class_name} starts with <strong>{d.earned_proficiencies}</strong> weapon
         proficiency slot{d.earned_proficiencies !== 1 ? 's' : ''}.{#if d.allow_specialise}{' '}A martial character may <strong>specialise</strong> in a single weapon
         (costs 2 slots) for +1 to hit and +1 damage.{/if}</p>
      {#if d.reserved_proficiencies}
        <p class="muted">Spend {required} on the available weapons. The remaining
           {d.reserved_proficiencies} slot{d.reserved_proficiencies !== 1 ? 's' : ''}
           will remain unspent on your sheet.</p>
      {/if}
      <input type="hidden" name="section" value="proficiencies">
      <table class="prof-table" data-required={required} data-specialise={d.allow_specialise ? 1 : 0}>
        <thead>
          <tr><th>Proficient</th><th>Weapon</th><th>Qualities</th>
          {#if d.allow_specialise}<th>Specialise (2)</th>{/if}</tr>
        </thead>
        <tbody>
          {#each d.weapons as w (w.id)}
            {@const isProf = profWeapons.includes(w.id)}
            {@const isSpec = profSpecial.includes(w.id)}
            <tr>
              <td><input type="checkbox" name="weapon" value={w.id} class="prof-weapon"
                         checked={isProf} disabled={!isProf && profSpent >= required}
                         onchange={(e) => toggleWeapon(w.id, e.currentTarget.checked)}></td>
              <td>{w.name}</td>
              <td class="muted small">{w.qualities}</td>
              {#if d.allow_specialise}
                <td><input type="checkbox" name="specialise" value={w.id} class="prof-special"
                           checked={isSpec}
                           disabled={!isSpec && (profSpecial.length >= 1 || profSpent + (isProf ? 1 : 2) > required)}
                           onchange={(e) => toggleSpecial(w.id, e.currentTarget.checked)}></td>
              {/if}
            </tr>
          {/each}
        </tbody>
      </table>
      <p class={profSpent === required ? '' : 'muted'} id="prof-counter">Spent {profSpent} of {required}.</p>
    </section>
  {/if}

  {#if d.show_spells}
    <section class="class-setup-section">
      <h3>Spells</h3>
      <input type="hidden" name="section" value="spells">
      {#each d.caster_classes as c (c.class_id)}
        <div class="spell-class">
          <h4>{c.class_name}</h4>
          {#if c.caster_type === 'divine'}
            <p>{c.class_name} casters know <strong>every spell</strong> on their list
               {st.ordinal ? 'that they are high enough level to cast' : `of a ${st.word} they can cast`}. Click a spell to read it.</p>
            <div class="card-grid">
              {#each c.candidates as s (s.id)}
                {@const key = `divine_${c.class_id}_${s.id}`}
                <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
                <div class={['card', 'spell-card', expanded.has(key) && 'expanded']} data-spell onclick={(e) => toggleExpand(e, key)}>
                  <div class="card-name">{s.name} <span class="spell-meta">{st.short(s.level)}</span></div>
                  <div class="spell-detail"><BookEntry entry={s.entry} /></div>
                </div>
              {/each}
            </div>
          {:else if c.books}
            <p>Roll {c.book_die} or choose one premade spell book{#if c.book_page}{' '}({c.book_page}){/if}.
               Its spells are your spell book; you keep the book with your gear. Click a spell to read it.</p>
            <div class="card-grid" role="radiogroup" aria-label="{c.class_name} starting spell book">
              {#each c.books as b (b.index)}
                {@const on = bookPick[c.class_id] === b.index}
                <label class={['card', on && 'selected']}>
                  <input type="radio" name="book_{c.class_id}" value={b.index} checked={on}
                         onchange={() => chooseBook(c, b.index)}>
                  <div class="card-name">{b.index + 1}. {b.name}</div>
                  <ul class="card-detail small">
                    {#each b.spells as s (s.id)}
                      {@const key = `book_${c.class_id}_${b.index}_${s.id}`}
                      <li><button type="button" class="btn link" aria-expanded={expanded.has(key) ? 'true' : 'false'}
                                  onclick={(e) => readBookSpell(e, key)}>{s.name}</button>
                        {#if expanded.has(key)}<div class="book-spell"><BookEntry entry={s.entry} /></div>{/if}</li>
                    {/each}
                  </ul>
                </label>
              {/each}
            </div>
            <button type="submit" formnovalidate formaction="/wizard/{d.draft_id}/spells/roll-book"
                    name="class_id" value={c.class_id}>Roll {c.book_die}</button>
          {:else}
            <p>Choose <strong>{c.required}</strong> starting spell(s) for your spell
               book{#if c.advanced} (Advanced Spell Book rules: determined by Intelligence){:else} (the spells you can memorise at this level){/if}. Click a card to read it; press Learn to add it.</p>
            {@render spellGrid(spellGrids.find((g) => g.key === `spell_${c.class_id}`))}
            {#if c.cantrip_required}
              <h5 style="margin-top:10px">Cantrips</h5>
              <p>Choose <strong>{c.cantrip_required}</strong> cantrip(s) (level-0 spells) for your spell book.</p>
              {@render spellGrid(spellGrids.find((g) => g.key === `cantrip_${c.class_id}`))}
            {/if}
          {/if}
        </div>
      {/each}
    </section>
  {/if}

  {#if d.has_feature_choices && (!d.feature_choices_locked || d.has_pick_groups)}
    <input type="hidden" name="section" value="features">
  {/if}
  {#if d.has_feature_choices}
    <section class="class-setup-section">
      <h3>Features</h3>
      {#each d.feature_groups as g (g.id)}
        <div class="feature-group" data-required={g.pick}>
          <h4>{g.name}{#if g.cosmetic} <span class="muted small">(cosmetic)</span>{/if}</h4>
          {#if g.text}<p class="muted small">{g.text}</p>{/if}

          {#if !g.rolled && g.roll_dice}
            <p class="muted small">Roll <strong>{g.pick}</strong> on the {g.roll_dice} table.</p>
            <button type="submit" formnovalidate formaction="/wizard/{d.draft_id}/feature-choices/roll"
                    name="group_id" value={g.id}>Roll {g.roll_dice}</button>
          {:else if d.feature_choices_locked && g.roll_dice}
            <ul>
              {#each g.options.filter((o) => o.selected) as o (o.id)}
                <li><strong>{o.name}</strong>{#if o.text} — <span class="muted small">{o.text}</span>{/if}</li>
              {/each}
            </ul>
          {:else}
            {@const picks = chosen[g.id] ?? []}
            <div class="card-grid" data-required={g.pick}>
              {#each g.options as o (o.id)}
                {@const on = picks.includes(o.id)}
                <label class={['card', on && 'selected']}>
                  <input type="checkbox" name="choice_{g.id}" value={o.id} class="choice-checkbox"
                         checked={on} disabled={!on && picks.length >= g.pick}
                         onchange={(e) => toggleChoice(g, o.id, e.currentTarget.checked)}>
                  <div class="card-name">{o.name}</div>
                  {#if o.text}<div class="card-detail small">{o.text}</div>{/if}
                </label>
                {#if o.param}
                  {#if o.param.kind === 'weapon'}
                    <select name="param_{o.id}" style="margin-bottom:4px" value={params[o.id]}
                            onchange={(e) => { setParam(o.id, e.currentTarget.value); remember(); }}>
                      {#each d.feature_weapon_options ?? [] as w (w.id)}<option value={w.id}>{w.name}</option>{/each}
                    </select>
                  {:else}
                    <input type="text" name="param_{o.id}" placeholder={o.param.label} style="margin-bottom:4px"
                           value={params[o.id]} oninput={(e) => setParam(o.id, e.currentTarget.value)}
                           onchange={remember}>
                  {/if}
                {/if}
              {/each}
            </div>
            {#if g.roll_dice}
              <button type="submit" formnovalidate formaction="/wizard/{d.draft_id}/feature-choices/roll"
                      name="group_id" value={g.id}>Re-roll {g.roll_dice}</button>
            {/if}
          {/if}
        </div>
      {/each}
    </section>
  {/if}

  <button type="submit" class="primary" id="cs-next" data-rolls-ready={d.rolls_ready ? 1 : 0}
          disabled={nextDisabled}>Next: Identity &rarr;</button>
</form>

{#snippet spellGrid(grid)}
  {@const picks = learned[grid.key] ?? []}
  <div class="card-grid spell-grid" data-required={grid.required}>
    {#each grid.candidates as s (s.id)}
      {@const on = picks.includes(s.id)}
      {@const key = `${grid.key}_${s.id}`}
      <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
      <div class={['card', 'spell-card', on && 'learned', on && 'selected', expanded.has(key) && 'expanded']}
           data-spell onclick={(e) => toggleExpand(e, key)}>
        <!-- A plain hidden input, not a `hidden` checkbox: the sheaf's
             checkbox styling overrides [hidden] and a ticked box bypasses Learn. -->
        {#if on}<input type="hidden" name={grid.key} value={s.id}>{/if}
        <div class="card-name">{s.name} <span class="spell-meta">{st.short(s.level)}</span></div>
        <div class="spell-actions">
          <button type="button" class="btn-learn" disabled={!on && picks.length >= grid.required}
                  onclick={() => toggleLearn(grid, s.id)}>{on ? 'Forget' : 'Learn'}</button>
        </div>
        <div class="spell-detail"><BookEntry entry={s.entry} /></div>
      </div>
    {/each}
  </div>
  <p class="muted spell-counter">Picked {picks.length} of {grid.required}.</p>
{/snippet}
