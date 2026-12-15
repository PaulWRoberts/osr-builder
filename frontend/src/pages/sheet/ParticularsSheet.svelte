<script>
  // Sheet II · Particulars: special abilities, innate daily powers, tongues,
  // trade & arms; the sketch frame and the notes.
  import { payload } from '../../lib/overlay.svelte.js';
  import { app, postForm } from '../../lib/state.svelte.js';
  import { capitalize, md } from '../../lib/format.js';
  import { usesPer, usesPeriod } from '../../lib/uses.js';
  import ScrollArea from '../../components/sheaf/ScrollArea.svelte';
  import Ribbon from '../../components/sheaf/Ribbon.svelte';
  import { rollClick } from '../../lib/rolls.svelte.js';

  let { data } = $props();
  const sheet = $derived(data.sheet);
  // the face drops creation-time referee options (data flag; print keeps them),
  // and names every source inline so a race's and a class's "Combat" read apart
  // the sheet's race features name their source "<race term>: <race>"
  const racePrefix = $derived(app.game.terms?.race ? `${app.game.terms.race}: ` : null);
  const features = $derived([
    ...sheet.race_features.map((f) => ({ f, src: racePrefix && f.source.startsWith(racePrefix) ? f.source.slice(racePrefix.length) : f.source })),
    ...sheet.class_features.map((f) => ({ f, src: f.source.replace(/^Class: /, '') })),
  ].filter(({ f }) => !f.referee_option).map(({ f, src }) => {
    // "(Optional Rule)" moves from the name into the inline source, like C5's
    // "Staves · optional rule"; the modal keeps the full rules title
    const opt = /\s*\(optional rule\)\s*$/i;
    return opt.test(f.name)
      ? { f, src, name: f.name.replace(opt, ''), note: ' · optional rule' }
      : { f, src, name: f.name, note: '' };
  }));
  // A feature that is also an innate ability (a glamour, a rune, a knack's
  // talent) names its use period on its card, from the innate row it names by id.
  const innateById = $derived(new Map(sheet.innate_abilities.map((ab) => [ab.id, ab])));
  const usesOf = (f) => { const ab = f.innate_id && innateById.get(f.innate_id); return ab ? usesPeriod(ab) : null; };
  const profs = $derived(sheet.weapon_proficiency_active && sheet.proficiencies?.weapons.length ? sheet.proficiencies : null);
  const innate = $derived(sheet.innate_abilities);
  const skills = $derived(sheet.skills ?? []);
  // The classes' printed skills tables (PB p66), laid out as the book prints
  // them: the column headings open the class feature that explains them, the
  // values roll (lib/rolls.svelte.js).
  const tables = $derived(sheet.skill_tables ?? []);
  const featureOf = (name) => sheet.class_features.find((f) => f.name === name) ?? null;
  // The portrait (aose/web/portrait_routes.py): the pick, else the race's default.
  const portrait = $derived(data.portrait ?? null);
  const portraitCaption = $derived(portrait
    ? (portrait.label ? `${portrait.race}, ${portrait.label.toLowerCase()}` : portrait.race) : '');
  const cellTitle = (c) => `${c.name}: ${c.roll === 'percent' ? `${c.display}%` : c.roll === 'in_six' ? `${c.display} on 1d6` : c.display}`;
  // Turning the undead (PB p50): the class's printed row at its Level, one
  // cell per undead HD; a cell rolls the turning and the HD affected.
  const turning = $derived(sheet.turning ?? []);
  // Limits on turning the undead (PB p135): the encounter's state, cleared here
  const newEncounter = () => postForm(`/character/${encodeURIComponent(data.character_id)}/turning/reset`, new FormData());
  const turnWords = (r) => r === 'T' ? 'turned, no roll' : r === 'D' ? 'destroyed, no roll' : `needs ${r}+ on 2d6`;
  // Grant rolls made (a rune granted at each Level), one list per roll, kept
  // in view after the Level's choices are done (a "no rune" result included);
  // beside the sketch, so the abilities column keeps its room.
  // (no Object.groupBy: older Safari)
  const grantRolls = $derived([...new Set((sheet.grant_roll_results ?? []).map((r) => r.name))]
    .map((name) => [name, sheet.grant_roll_results.filter((r) => r.name === name)]));
  // Faith (cults): the deity line, then one line per mark of servitude earned.
  const faith = $derived(sheet.faith);
  const faithLines = $derived(faith ? 1 + faith.marks_earned.length : sheet.faith_offer ? 1 : 0);
  // Skills show in full (a Dolmenwood thief has nine) when they are the only
  // band under Special Abilities; beside a class table, turning, innate powers
  // or faith they keep four rows and scroll.
  const skillRows = $derived(Math.min(skills.length,
    tables.length || turning.length || innate.length || faithLines ? 4 : 9));
</script>

<div class="strip"><h1>Particulars</h1><span class="of">of <b>{sheet.name}</b></span>
  <span class="r"><span class="hint">{sheet.race_as_class ? '' : `${sheet.race_name} · `}{sheet.class_summary}</span></span></div>
<div class="cols2">
  <div class="fcol">
    <Ribbon text="Special Abilities" />
    <ScrollArea style="flex:1" label="Special abilities">
      <ul class="lines abil-list">
        {#each features as { f, src, name, note }, i (i)}
          <li data-modal="modal-feature" data-title={f.name} data-text={md(f.text)} data-spell={f.spell_detail ? '1' : undefined}
              {@attach payload({ title: f.name, text: md(f.text), spellDetail: f.spell_detail ?? null, uses: usesOf(f) })}>
            {name} <em class="src">{src.toLowerCase()}{note}</em>
          </li>
        {:else}
          <li class="empty">none</li>
        {/each}
      </ul>
    </ScrollArea>

    {#if innate.length}
      <Ribbon text="Innate · Daily" style="margin-top:10px" />
      <ScrollArea style="flex:none;height:{Math.min(innate.length, 3) * 31 + 2}px" fill={false} label="Innate abilities">
        <ul class="lines innate-list">
          {#each innate as ab (ab.id)}
            <li data-modal="modal-innate-{ab.id}" class={ab.remaining === 0 ? 'spent' : undefined}>
              <span class="pips">{#each { length: ab.remaining } as _, i (i)}<i class="pip on"></i>{/each}{#each { length: ab.used } as _, i (i)}<i class="pip"></i>{/each}</span>
              {ab.name} <em>{ab.source.toLowerCase()} · {usesPer(ab)}</em>
              <span class={['tag', ab.remaining > 0 && 'r']}>{ab.remaining > 0 ? 'READY' : 'SPENT'}</span>
            </li>
          {/each}
        </ul>
      </ScrollArea>
    {/if}

    {#if skills.length}
      <Ribbon text="Skills" style="margin-top:10px" />
      <ScrollArea style="flex:none;height:{skillRows * 31 + 2}px" fill={false} label="Skills">
        <ul class="lines skills-list">
          {#each skills as k (k.id)}
            <li data-modal="modal-skill-{k.id}">
              {k.name}{#if k.when}<span class="sk-when">{k.when}</span>{/if}{#if k.lines.some((ln) => ln.conditional)}<span class="dag" title="Conditional — touch to read">†</span>{/if}
              <button type="button" class="w rollfig" onclick={rollClick(data.character_id, 'skill', k.id, { inCampaign: !!data.roll_campaign })}
                      aria-label="Roll {k.name} ({k.display})" title="Roll {k.name}">{k.display}</button>
            </li>
          {/each}
        </ul>
      </ScrollArea>
    {/if}

    {#each tables as t (t.class_id)}
      {@const feat = featureOf(t.feature)}
      <Ribbon text={t.name} style="margin-top:10px" />
      <table class="sktab" aria-label="{t.name} chance of success" data-testid="skill-table-{t.class_id}">
        <thead><tr><th class="lv" title="Level">Lvl</th>
          {#each t.cells as c (c.id)}
            <th>{#if feat}<button type="button" class="skh" title="{c.name} — what it does" data-modal="modal-feature"
                  {@attach payload({ title: feat.name, text: md(feat.text) })}>{c.short}</button>{:else}<abbr title={c.name}>{c.short}</abbr>{/if}</th>
          {/each}</tr></thead>
        <tbody><tr><td class="lv num">{t.level}</td>
          {#each t.cells as c (c.id)}
            <td>{#if c.roll === 'none'}<span class="num" title={cellTitle(c)}>{c.display}</span>{:else}<button type="button" class="rollfig"
                  onclick={rollClick(data.character_id, 'table', `${t.class_id}:${c.id}`, { inCampaign: !!data.roll_campaign })}
                  aria-label="Roll {c.name} ({c.roll === 'percent' ? `${c.display}%` : c.display})" title="Roll {cellTitle(c)}">{c.display}</button>{/if}</td>
          {/each}</tr></tbody>
      </table>
    {/each}

    {#each turning as t (t.class_id)}
      {@const feat = featureOf(t.feature)}
      <Ribbon text={t.name} style="margin-top:10px" />
      <table class="sktab turntab" aria-label="{t.name} by undead Hit Dice" data-testid="turning-{t.class_id}">
        <thead><tr><th class="lv" title="Level · undead Hit Dice">{#if feat}<button type="button" class="skh" title="{feat.name} — how it works" data-modal="modal-feature"
              {@attach payload({ title: feat.name, text: md(feat.text) })}>Lvl</button>{:else}Lvl{/if}</th>
          {#each t.cells as c (c.id)}<th><abbr title={c.note || `${c.label} Hit Dice`}>{c.label}</abbr></th>{/each}</tr></thead>
        <tbody><tr><td class="lv num" title="Level {t.level}">{t.level}</td>
          {#each t.cells as c (c.id)}
            <td>{#if c.rollable && c.blocked}<button type="button" class="rollfig" disabled
                  aria-label="Turn {c.label} HD undead ({turnWords(c.result)}) — {c.blocked}" title={c.blocked}>{c.result}</button>{:else if c.rollable}<button type="button" class="rollfig"
                  onclick={rollClick(data.character_id, 'turn', `${t.class_id}:${c.id}`, { inCampaign: !!data.roll_campaign })}
                  aria-label="Turn {c.label} HD undead ({turnWords(c.result)})" title="Turn {c.label} HD undead: {turnWords(c.result)}">{c.result}</button>{:else}<span class="num" title="{c.label} HD undead can't be turned yet">{c.result}</span>{/if}</td>
          {/each}</tr></tbody>
      </table>
      {#if t.limited && t.state}
        <p class="turn-state" data-testid="turning-state-{t.class_id}">{t.state}
          <button type="button" class="gbtn plain" onclick={newEncounter}>New encounter</button></p>
      {/if}
    {/each}

    {#if faithLines}
      <Ribbon text="Faith" style="margin-top:10px" />
      <ScrollArea style="flex:none;height:{Math.min(faithLines, 3) * 31 + 2}px" fill={false} label="Faith">
        <ul class="lines faith-list">
          {#if faith}
            <li data-modal="modal-faith">{faith.card.name} <em class="src">{faith.card.epithet.toLowerCase()}</em></li>
            {#each faith.marks_earned as m (m.level)}
              <li data-modal="modal-faith" class="mark">{m.text} <em class="src">mark · {m.ordinal}</em></li>
            {/each}
          {:else}
            <li data-modal="modal-faith" class="empty">no cult <em class="src">join one</em></li>
          {/if}
        </ul>
      </ScrollArea>
    {/if}

  </div>

  <div class="fcol">
    <div class="likeness">
      <figure class="portrait"><figcaption class="cap">Portrait</figcaption>
        <button type="button" class="pframe" data-modal="modal-portrait"
                aria-label={portrait ? `Change portrait (${portraitCaption})` : 'Choose a portrait'}>
          {#if portrait}
            <img src={portrait.url} alt="Portrait: {portraitCaption}" width="600" height="900">
          {:else}
            <span class="pframe-empty">Choose a portrait</span>
          {/if}
          <span class="pframe-hint" aria-hidden="true">{portrait ? 'Change' : 'Choose'} ☞</span>
        </button>
      </figure>
      <div class="beside">
        <Ribbon text="Tongues & Trade" />
        <div class="tongues">
          <div class="f"><span class="k">Languages:</span><span class="v">{sheet.languages.length ? sheet.languages.join(', ') : '—'}</span></div>
          <div class="f"><span class="k">Literacy:</span><span class="v">{capitalize(sheet.literacy)}{#if sheet.broken_speech} <i class="over">· speaks only in broken sentences</i>{/if}</span></div>
          {#if sheet.secondary_skills.length}<div class="f"><span class="k">{sheet.secondary_skills_label ?? 'Secondary skill'}:</span><span class="v">{sheet.secondary_skills.join(', ')}</span></div>{/if}
        </div>
      </div>
    </div>
    {#if profs}
      <Ribbon text="Arms" />
      <div class="tongues">
        <div class="f"><span class="k">Weapons:</span><span class="v">{profs.weapons.map((w) => w.name + (w.specialised ? ' (specialised)' : '')).join(', ')}</span></div>
        {#if profs.penalty != null}<div class="f"><span class="k">Non-proficient:</span><span class="v num">{profs.penalty}</span></div>{/if}
      </div>
    {/if}
    {#each grantRolls as [name, rows] (name)}
      <Ribbon text={name} />
      <ScrollArea style="flex:none;height:{Math.min(rows.length, 3) * 31 + 2}px" fill={false} label={name}>
        <ul class="lines grant-roll-list">
          {#each rows as r (r.level)}
            <li>Level <span class="num">{r.level}</span> · <span class="num">{r.total}</span> <em class="src">{r.text}</em></li>
          {/each}
        </ul>
      </ScrollArea>
    {/each}
    <Ribbon text="Notes" style="margin-top:10px" />
    <ScrollArea class="notes-sa" style="flex:1" fill={false} label="Notes" scrollerClass="notes">
      <button type="button" class="notes-body" data-modal="modal-notes"><span class="notes-text">{sheet.notes || ' '}</span></button>
    </ScrollArea>
  </div>
</div>
