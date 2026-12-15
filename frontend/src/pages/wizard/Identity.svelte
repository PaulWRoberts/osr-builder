<script>
  // Name · portrait · alignment · secondary skill (a kindred's background) · languages.
  // Each choice is saved as it is made (savePicks), so rolling the skill —
  // which refreshes the page — or leaving and coming back keeps it.
  import { savePicks } from '../../lib/state.svelte.js';
  import PortraitPicker from '../../components/PortraitPicker.svelte';
  let { data } = $props();
  const d = $derived(data);
  const slots = $derived(d.language_slots ?? 0);
  let name = $derived(d.draft.name ?? '');
  let langs = $derived([...(d.chosen_languages ?? [])]);
  let alignment = $derived(d.draft.alignment ?? '');
  let skillChoice = $derived(d.skill_choice ?? '');
  // starting age: typed, or rolled by race under the Age and Lifespan rule
  const ageRoll = $derived(d.age_roll);
  let age = $derived(d.age == null ? '' : String(d.age));
  const remember = (picks) => savePicks(`/wizard/${d.draft_id}/picks/identity`, picks);
  function toggleLang(id, on) {
    langs = on ? [...langs, id] : langs.filter((x) => x !== id);
    remember({ language: langs });
  }
  const ready = $derived(!!name.trim() && !!alignment
    && (!d.show_skill || d.skill_optional || !!d.skill_rolled)
    && (!ageRoll || ageRoll.rolled));
  const current = $derived(d.current_skills ?? []);
  const skillRolls = $derived(d.skill_rolls ?? []);
  const keptSoFar = $derived(skillRolls.filter((r) => r.status === 'kept').length);
  // a d100 face reads 01–00; a kindred's d20 background reads 1–20
  const face = (v) => ((d.skill_die ?? 100) === 100
    ? (v === 100 ? '00' : String(v).padStart(2, '0')) : String(v));
  // "Background" for a kindred's table (optional: roll or choose); else "skill"
  const noun = $derived(d.skill_optional ? (d.skill_label ?? 'Background').toLowerCase() : 'skill');
</script>

<h2>Identity &amp; Background</h2>

<form method="post" action="/wizard/{d.draft_id}/identity" class="step-form">
  <label class="wfield">
    <span>Character Name</span>
    <!-- svelte-ignore a11y_autofocus -->
    <input type="text" name="name" required value={name} autofocus
           oninput={(e) => { name = e.currentTarget.value; }}
           onchange={() => remember({ name })}>
  </label>

  {#if d.portraits?.length}
    <fieldset class="wfield portrait-field">
      <legend>Portrait</legend>
      <PortraitPicker choices={d.portraits} selected={d.portrait_selected}
                      onpick={(portrait) => remember({ portrait })} />
    </fieldset>
  {/if}

  {#if ageRoll}
    <fieldset class="wfield age-field">
      <legend>Starting Age</legend>
      {#if !ageRoll.rolled}
        <button type="submit" formaction="/wizard/{d.draft_id}/identity/age-roll" formnovalidate>Roll age ({ageRoll.formula} years)</button>
      {:else if ageRoll.locked}
        <p style="margin:0"><strong>{d.age}</strong> years <span class="muted small">({ageRoll.formula}; Strict Mode — locked)</span></p>
      {:else}
        <div class="skill-row">
          <label class="wfield">
            <span>Age (rolled — or type one)</span>
            <input type="number" name="age" min="1" max="9999" step="1" value={age}
                   oninput={(e) => { age = e.currentTarget.value; }}
                   onchange={() => remember({ age })}>
          </label>
          <button type="submit" formaction="/wizard/{d.draft_id}/identity/age-roll" formnovalidate>Re-roll age ({ageRoll.formula})</button>
        </div>
      {/if}
    </fieldset>
    {#if d.immortal}
      <fieldset class="wfield lifespan-field">
        <legend>Lifespan</legend>
        <p class="age-lifespan" style="margin:0"><strong>Immortal</strong></p>
      </fieldset>
    {:else if ageRoll.lifespan_formula}
      <fieldset class="wfield lifespan-field">
        <legend>Lifespan</legend>
        {#if ageRoll.lifespan == null}
          <button type="submit" formaction="/wizard/{d.draft_id}/identity/lifespan-roll" formnovalidate>Roll lifespan ({ageRoll.lifespan_formula} years)</button>
        {:else}
          <div class="skill-row">
            <p class="age-lifespan" style="margin:0"><strong>{ageRoll.lifespan}</strong> years</p>
            <button type="submit" formaction="/wizard/{d.draft_id}/identity/lifespan-roll" formnovalidate>Re-roll lifespan ({ageRoll.lifespan_formula})</button>
          </div>
        {/if}
      </fieldset>
    {/if}
  {:else}
    <label class="wfield">
      <span>Starting Age <span class="muted small">(optional)</span></span>
      <input type="number" name="age" min="1" max="9999" step="1" value={age}
             oninput={(e) => { age = e.currentTarget.value; }}
             onchange={() => remember({ age })}>
    </label>
  {/if}

  <fieldset class="wfield">
    <legend>Alignment</legend>
    {#if d.faith_note}<p class="muted small faith-note">{d.faith_note}</p>{/if}
    <div class="radio-stack">
      {#each d.alignments as a (a.id)}
        <label class={['radio-card', alignment === a.id && 'selected']}>
          <input type="radio" name="alignment" value={a.id} required checked={alignment === a.id}
                 onchange={() => { alignment = a.id; remember({ alignment }); }}>
          <span class="radio-label">{a.label}</span>
        </label>
      {/each}
    </div>
  </fieldset>

  {#if d.show_skill}
    <fieldset class="wfield">
      <legend>{d.skill_optional ? d.skill_label : 'Secondary Skill'}</legend>
      {#if skillRolls.length}
        <ol class="skill-rolls">
          {#each skillRolls as r, i (i)}
            <li class={['skill-roll', r.status]}>
              <span class="skill-d100">{face(r.value)}</span>
              {#if r.status === 'reroll'}<s>{r.name}</s>
                <span class="muted small">&mdash; {r.name === skillRolls[0].name ? 'roll again' : 'already have it, roll again'}</span>
              {:else if r.status === 'roll_twice'}<strong>{r.name}</strong>
                <span class="muted small">&mdash; roll twice more</span>
              {:else}<strong>{r.name}</strong>{/if}
            </li>
          {/each}
        </ol>
      {/if}
      {#if d.skill_optional && !d.skill_rolled && !d.skill_rolling}
        <p class="muted">Optional: a trade from before adventuring — roll for it, choose one, or leave it blank.</p>
        <div class="skill-row">
          <label class="wfield">
            <span>Choose a {noun}</span>
            <select name="secondary_skill" value={skillChoice}
                    onchange={(e) => { skillChoice = e.currentTarget.value; remember({ secondary_skill: skillChoice }); }}>
              <option value="">— none —</option>
              {#each d.skills as s (s)}<option value={s}>{s}</option>{/each}
            </select>
          </label>
          <button type="submit" formaction="/wizard/{d.draft_id}/identity/skill-roll" formnovalidate>Roll {noun}</button>
        </div>
      {:else if !d.skill_rolled && !d.skill_rolling}
        <p class="muted">A humble trade from before adventuring — roll for it.</p>
        <button type="submit" formaction="/wizard/{d.draft_id}/identity/skill-roll" formnovalidate>Roll skill</button>
      {:else if d.skill_rolling}
        <button type="submit" class="primary" formaction="/wizard/{d.draft_id}/identity/skill-roll" formnovalidate>Roll {keptSoFar === 0 ? 'first' : 'second'} skill</button>
      {:else if d.skill_locked}
        <p class="muted">A humble trade rolled at character creation (Strict Mode — locked).</p>
        {#if !skillRolls.length}<p style="margin:0">{current.length ? current.join(', ') : '—'}</p>{/if}
      {:else}
        <p class="muted">A humble trade from before adventuring — re-roll, or choose one instead.</p>
        {#if !skillRolls.length}
          <p style="margin:0 0 6px"><strong>Rolled:</strong>
             {current.length ? current.join(', ') : '—'}</p>
        {/if}
        <div class="skill-row">
          <label class="wfield">
            <span>Or choose a {noun}</span>
            <select name="secondary_skill" value={skillChoice}
                    onchange={(e) => { skillChoice = e.currentTarget.value; remember({ secondary_skill: skillChoice }); }}>
              <option value="">— keep rolled —</option>
              {#each d.skills as s (s)}<option value={s}>{s}</option>{/each}
            </select>
          </label>
          <button type="submit" formaction="/wizard/{d.draft_id}/identity/skill-roll" formnovalidate>Re-roll {noun}</button>
        </div>
      {/if}
    </fieldset>
  {/if}

  <fieldset class="wfield">
    <legend>Languages</legend>
    <p class="muted small">Native: {(d.native_languages ?? []).join(', ')}</p>
    {#if d.alignment_language}
      <p class="muted small">Alignment tongue: {d.alignment_language}</p>
    {/if}
    {#if d.granted_languages?.length}
      <p class="muted small">Granted: {d.granted_languages.join(', ')}</p>
    {/if}
    {#if d.broken_speech}
      <p class="muted small">Your character speaks only in broken sentences (INT 3) — no additional languages.</p>
    {/if}
    {#if slots > 0}
      <p class="muted small">You may choose up to {slots} additional language(s). Choosing fewer is allowed.</p>
      <div class="checkbox-stack" data-language-slots={slots}>
        {#each d.language_options as lang (lang.id)}
          {@const on = langs.includes(lang.id)}
          <label class="checkbox-row">
            <input type="checkbox" name="language" value={lang.id} checked={on}
                   disabled={!on && langs.length >= slots}
                   onchange={(e) => toggleLang(lang.id, e.currentTarget.checked)}>
            <span>{lang.name}</span>
          </label>
        {/each}
      </div>
    {/if}
  </fieldset>

  <button type="submit" class="primary" disabled={!ready}>Next: Equipment &rarr;</button>
</form>
