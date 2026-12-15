<script>
  // Magical research (3r): the project under way and its weekly payments,
  // what each class could research, the player's own spells, writing a new
  // one, and rewriting a lost spell book. Opened from the Grimoire's Spells
  // ribbon; rendered beside the sheaf. Every form posts to a research route
  // (aose/web/research_routes.py), which answers 303 to the sheet.
  //
  // A player's own spell text is shown as plain text (pre-wrap), never through
  // md() or {@html}: only the spell modal renders it, from the server's
  // markdown_inert copy.
  import Overlay from '../../components/Overlay.svelte';
  import { app } from '../../lib/state.svelte.js';
  import { byLevel, capital, payCost, rewriteCost } from '../../lib/research.js';

  let { research, base } = $props();
  const terms = $derived(app.game?.terms ?? {});
  const Level = $derived(capital(terms.spell_level ?? 'level'));
  const gp = (n) => `${n}gp`;
  const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;

  const project = $derived(research.project);
  const remaining = $derived(project ? project.weeks - project.weeks_done : 0);

  // Local picks, cleared whenever the server answers (STYLE-GUIDE §6.6).
  let weeks = $state(1);
  let bookPick = $state('');
  let editing = $state(null);
  let writeClass = $state('');
  let revPick = $state({});        // spell id ('' for a new one) -> Reversible ticked
  let rewritePicks = $state({});    // arcane class id -> the spells ticked to rewrite
  $effect(() => {
    app.dataVersion;
    weeks = 1;
    bookPick = '';
    editing = null;
    writeClass = '';
    revPick = {};
    rewritePicks = {};
  });

  const nWeeks = $derived(Math.min(Math.max(1, Math.floor(Number(weeks) || 1)), Math.max(1, remaining)));
  const due = $derived(project ? payCost(project.gp, project.weeks, project.weeks_done, nWeeks) : 0);
  const finalWeek = $derived(!!project && project.weeks_done + nWeeks >= project.weeks);
  const targets = $derived(project?.book_targets ?? []);
  const book = $derived(bookPick || targets[0]?.id || '');
  const needsBook = $derived(finalWeek && project?.kind === 'spell' && project?.needs_book);

  const writeCls = $derived(research.classes.find((c) => c.class_id === writeClass) ?? research.classes[0]);
  const levels = (max) => Array.from({ length: Math.max(0, max) }, (_, i) => i + 1);

  // One rewrite form per arcane class (each rewrites its own spells).
  const picks = (rw) => rewritePicks[rw.class_id] ?? [];
  const rwFull = (rw) => rw.capacity != null && picks(rw).length >= rw.capacity;
  const rwCost = (rw) => rewriteCost(
    rw.spells.filter((s) => picks(rw).includes(s.id)).map((s) => s.level),
    rw.weeks_per_level, rw.gp_per_level);
  const rwNeedsBlank = (rw) => !!rw.blank_book_name && rw.blank_books_carried < 1;
  const isRev = (cs) => revPick[cs?.id ?? ''] ?? (cs ? cs.reversible : false);
  const BUSY = 'One project at a time: finish or abandon the research under way.';
  function flip(rw, id, on) {
    const now = picks(rw);
    rewritePicks = { ...rewritePicks, [rw.class_id]: on ? [...now, id] : now.filter((x) => x !== id) };
  }
</script>

{#snippet spellFields(cs, maxLevel)}
  <label class="f"><span class="lab">Name</span>
    <input type="text" name="name" required maxlength="80" value={cs?.name ?? ''}></label>
  <label class="f"><span class="lab">{Level}</span>
    <select name="level" value={String(cs?.level ?? 1)}>
      {#each levels(maxLevel) as l (l)}<option value={String(l)}>{l}</option>{/each}
    </select></label>
  <label class="f"><span class="lab">Range</span><input type="text" name="range" maxlength="80" value={cs?.range ?? ''}></label>
  <label class="f"><span class="lab">Duration</span><input type="text" name="duration" maxlength="80" value={cs?.duration ?? ''}></label>
  <label class="f"><span class="lab">Description</span>
    <textarea name="description" rows="4" required maxlength="4000" value={cs?.description ?? ''}></textarea></label>
  <label class="rs-check"><input type="checkbox" name="reversible" value="true" checked={isRev(cs)}
    onchange={(e) => { revPick = { ...revPick, [cs?.id ?? '']: e.currentTarget.checked }; }}> Reversible</label>
  {#if isRev(cs)}
    <label class="f"><span class="lab">Reversed name</span>
      <input type="text" name="reverse_name" maxlength="80" value={cs?.reverse_name ?? ''}></label>
  {/if}
{/snippet}

{#snippet busy()}
  {#if !research.can_start}<p class="hint" data-testid="research-busy">{BUSY}</p>{/if}
{/snippet}

<Overlay id="drawer-research" kind="drawer" tag="aside" label="Spell research">
  <div class="ov-head"><h3>Spell Research</h3><button class="x" data-close>×</button></div>
  <div class="ov-body research-drawer">

    <!-- 1. The project under way, and finished ones -->
    {#if project}
      <section class="ov-section" aria-label="Research under way">
        <h4>{project.title}</h4>
        <p class="hint"><span class="num">{project.class_name}</span> ·
          week <span class="num">{project.weeks_done}</span> of <span class="num">{project.weeks}</span> ·
          <span class="num">{gp(project.gp_paid)}</span> of <span class="num">{gp(project.gp)}</span> paid
          {#if project.failure_text}· {project.failure_text} chance of failure{/if}</p>
        <form method="post" action="{base}/research/{project.id}/pay" class="rs-form">
          <input type="hidden" name="weeks_done" value={project.weeks_done}>
          <label class="f"><span class="lab">Weeks</span>
            <input type="number" name="weeks" min="1" max={remaining} bind:value={weeks}></label>
          {#if needsBook}
            {#if project.book_choice === false && targets.length && book !== 'new'}
              <p class="hint">Written into {targets[0].name}, the character's spell book.</p>
            {:else if targets.length}
              <label class="f"><span class="lab">Write it into</span>
                <select name="book" value={book} onchange={(e) => { bookPick = e.currentTarget.value; }}>
                  {#each targets as t (t.id)}<option value={t.id}>{t.name}</option>{/each}
                </select></label>
              {#if book === 'new'}
                <label class="f"><span class="lab">New book's name</span>
                  <input type="text" name="book_name" placeholder="e.g. Folio of the Fen"></label>
                <label class="f"><span class="lab">Language</span>
                  <select name="language">
                    {#each project.book_languages as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
                  </select></label>
              {/if}
            {:else}
              <p class="hint">The spell must be written into a spell book: carry one with room, or a blank spell book.</p>
            {/if}
          {/if}
          <div class="rs-actions">
            <button class="gbtn" type="submit" disabled={needsBook && !targets.length}><span class="gem"></span>Pay {gp(due)}</button>
          </div>
        </form>
        <form method="post" action="{base}/research/{project.id}/abandon" class="rs-actions">
          <button class="mini danger" type="submit" title="Gold already paid is not refunded"><span class="gem"></span>Abandon research</button>
        </form>
      </section>
    {/if}
    {#each research.finished as p (p.id)}
      <section class="ov-section rs-done" aria-label="Finished research">
        <p data-testid="research-outcome">{#if p.outcome === 'succeeded'}{p.kind === 'spell' ? `Succeeded: ${p.title} learned` : `Finished: ${p.title}`}{:else}Failed (rolled {p.roll}): the time and gold are lost{/if}</p>
        <form method="post" action="{base}/research/{p.id}/dismiss" class="rs-actions">
          <button class="mini" type="submit"><span class="gem"></span>Dismiss</button>
        </form>
      </section>
    {/each}

    <!-- 2. Each class's research -->
    {#each research.classes as c (c.class_id)}
      <section class="ov-section" aria-label="{c.class_name} research">
        <h4>{c.class_name} research</h4>
        {#if c.spells.length}
          <form method="post" action="{base}/research/start" class="rs-form">
            <input type="hidden" name="class_id" value={c.class_id}>
            <label class="f"><span class="lab">Spell to research</span>
              <select name="spell_id">
                {#each byLevel(c.spells) as g (g.level)}
                  <optgroup label="{Level} {g.level}">
                    {#each g.spells as s (s.id)}<option value={s.id}>{s.name} · {s.weeks} weeks · {gp(s.gp)}</option>{/each}
                  </optgroup>
                {/each}
              </select></label>
            <div class="rs-actions">
              <button class="gbtn" type="submit" disabled={!research.can_start}><span class="gem"></span>Begin research</button>
            </div>
            {@render busy()}
          </form>
        {:else}
          <p class="hint">No spell of a {terms.spell_level ?? 'level'} this class casts is left to research.</p>
        {/if}
        <p class="hint">{research.failure_text} chance of failure ({research.page})</p>
      </section>
    {/each}

    <!-- 3. The player's own spells -->
    {#if research.custom_spells.length}
      <section class="ov-section" aria-label="Your own spells">
        <h4>Your own spells</h4>
        {#if research.custom_spells.some((cs) => cs.ready && !cs.learned && !cs.researching)}{@render busy()}{/if}
          <ul class="rs-customs">
            {#each research.custom_spells as cs (cs.id)}
              <li>
                <div class="rs-name"><b>{cs.name}</b> <em>{cs.class_name} · {Level} {cs.level} · {cs.status_text}{#if cs.learned} · learned{/if}{#if cs.researching} · researching{/if}</em></div>
                <p class="rs-text">{cs.description}</p>
                {#if cs.referee_note}<p class="rs-text hint">Referee: {cs.referee_note}</p>{/if}
                <div class="rs-actions">
                  {#if cs.ready && !cs.learned && !cs.researching}
                    <form method="post" action="{base}/research/start">
                      <input type="hidden" name="class_id" value={cs.class_id}>
                      <input type="hidden" name="spell_id" value={cs.id}>
                      <button class="mini" type="submit" disabled={!research.can_start}
                              title="{cs.weeks} weeks · {gp(cs.gp)} · {cs.failure_text} chance of failure"><span class="gem"></span>Research</button>
                    </form>
                  {/if}
                  {#if cs.editable}
                    <button class="mini" type="button" onclick={() => { editing = editing === cs.id ? null : cs.id; }}><span class="gem"></span>Edit</button>
                    <form method="post" action="{base}/custom-spells/{cs.id}/delete">
                      <button class="mini danger" type="submit"><span class="gem"></span>Delete</button>
                    </form>
                  {/if}
                </div>
                {#if editing === cs.id}
                  <form method="post" action="{base}/custom-spells/{cs.id}" class="rs-form" aria-label="Edit {cs.name}">
                    {@render spellFields(cs, research.classes.find((c) => c.class_id === cs.class_id)?.max_level ?? cs.level)}
                    <div class="rs-actions"><button class="gbtn" type="submit"><span class="gem"></span>Save changes</button></div>
                  </form>
                {/if}
              </li>
            {/each}
          </ul>
      </section>
    {/if}

    <!-- 4. Writing a new spell -->
    {#if research.classes.length}
      <section class="ov-section" aria-label="Write a new spell">
        <h4>Write a new spell</h4>
        <form method="post" action="{base}/custom-spells" class="rs-form" data-reset>
          {#if research.classes.length > 1}
            <label class="f"><span class="lab">Class</span>
              <select name="class_id" value={writeCls.class_id} onchange={(e) => { writeClass = e.currentTarget.value; }}>
                {#each research.classes as c (c.class_id)}<option value={c.class_id}>{c.class_name}</option>{/each}
              </select></label>
          {:else}
            <input type="hidden" name="class_id" value={writeCls.class_id}>
          {/if}
          {@render spellFields(null, writeCls.max_level)}
          <div class="rs-actions">
            <button class="gbtn" type="submit"><span class="gem"></span>{research.in_campaign ? 'Propose to the referee' : 'Write spell'}</button>
          </div>
        </form>
      </section>
    {/if}

    <!-- 5. Rewriting a lost spell book -->
    {#each research.rewrites as rw (rw.class_id)}
      {@const label = research.rewrites.length > 1 ? `Rewrite a lost spell book: ${rw.class_name}` : 'Rewrite a lost spell book'}
      {@const cost = rwCost(rw)}
      <section class="ov-section" aria-label={label}>
        <h4>{label}</h4>
        {#if rw.spells.length}
          <form method="post" action="{base}/research/rewrite" class="rs-form">
            <input type="hidden" name="class_id" value={rw.class_id}>
            <fieldset class="rs-picks"><legend>{rw.capacity != null ? `Spells (at most ${rw.capacity})` : 'Spells'}</legend>
              {#each rw.spells as s (s.id)}
                {@const on = picks(rw).includes(s.id)}
                <label class="rs-check"><input type="checkbox" name="spell_ids" value={s.id} checked={on}
                  disabled={!on && rwFull(rw)} onchange={(e) => flip(rw, s.id, e.currentTarget.checked)}>
                  {s.name} <em>· {Level} {s.level}</em></label>
              {/each}
            </fieldset>
            <label class="f"><span class="lab">Book name</span><input type="text" name="book_name"></label>
            <label class="f"><span class="lab">Language</span>
              <select name="language">
                {#each rw.languages as l (l.id)}<option value={l.id}>{l.name}</option>{/each}
              </select></label>
            <p class="hint" data-testid="rewrite-cost"><span class="num">{plural(cost.weeks, 'week')} · {gp(cost.gp)}</span> ({research.rewrite_page})</p>
            {#if rw.blank_book_name}
              <p class="hint">Needs a blank spell book (you carry {rw.blank_books_carried})</p>
            {/if}
            <div class="rs-actions">
              <button class="gbtn" type="submit" disabled={!picks(rw).length || !research.can_start || rwNeedsBlank(rw)}><span class="gem"></span>Begin rewriting</button>
            </div>
            {@render busy()}
          </form>
        {:else}
          <p class="hint">No spell in the book to rewrite.</p>
        {/if}
      </section>
    {/each}
  </div>
</Overlay>
