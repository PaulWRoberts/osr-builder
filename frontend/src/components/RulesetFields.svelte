<script>
  import { md } from '../lib/format.js';
  // Shared ruleset form body (settings preset editor, wizard Customise step,
  // campaign policy). A bookshelf, one collapsible shelf per kind of book:
  //   1. the core game: its content (all, or B/X only) and the book's
  //      optional rules in the book's groups;
  //   2. supplements, 3. Carcass Crawler issues, 4. adventures: one content
  //      switch per book (with what it adds) and that book's own rules.
  // Each shelf's summary line says what is on, so a closed shelf still reads.
  // A rule greys out and switches off while its parent is off or a choice it
  // `requires` is not picked. The core shelf's "B/X rules only" switch hides
  // every core rule the book does not mark B/X and switches it off. Strict
  // Mode is not a rule: campaign pages post it beside this form
  // (CampaignRestrictions.svelte).
  let { data } = $props();

  // Writable derived: follows the server's ruleset, holds local edits until the
  // next payload replaces it.
  let values = $derived({ ...data.ruleset });

  function set(field, value) {
    values = { ...values, [field]: value };
  }

  // GM preset buttons (campaign pages): fill the whole form from a preset —
  // rules and content alike. Nothing submits, and Strict Mode (a separate
  // fieldset) is untouched.
  function applyPreset(preset) {
    values = { ...values, ...preset.ruleset };
  }

  // "B/X rules only": core rule rows the book does not mark B/X are hidden,
  // and switching it on turns them all off (the server enforces the same).
  // Only core rows carry `bx`; supplement rows (no flag) are never filtered.
  const bxOnly = $derived(!!values.bx_rules_only);
  const shown = (row) => !bxOnly || row.bx !== false;
  const shownRules = (group) => (group.rules ?? []).filter(shown);

  function nonBxSettings(rows, out = []) {
    for (const row of rows ?? []) {
      if (row.kind !== 'choice' && row.bx === false) out.push(row.setting);
      nonBxSettings(row.children, out);
    }
    return out;
  }

  function setBxOnly(on) {
    const next = { ...values, bx_rules_only: on };
    if (on) {
      for (const g of data.core_groups ?? []) {
        if (g.kind !== 'pick_any') continue;
        for (const field of nonBxSettings(g.rules)) next[field] = false;
      }
    }
    values = next;
  }

  const sourceOn = (book) => (values.content_sources ?? []).includes(book.id);

  function setSource(book, on) {
    const rest = (values.content_sources ?? []).filter((id) => id !== book.id);
    set('content_sources', on ? [...rest, book.id] : rest);
  }

  const requiresMet = (rule) =>
    Object.entries(rule.requires ?? {}).every(([field, allowed]) => allowed.includes(values[field]));

  // How many of these rule rows (and their children) are on and in force.
  function rulesOn(rows, parentOff = false) {
    let n = 0;
    for (const row of rows ?? []) {
      if (row.kind === 'choice' || !shown(row)) continue;
      const off = parentOff || !requiresMet(row) || !values[row.setting];
      if (!off) n += 1;
      n += rulesOn(row.children, off);
    }
    return n;
  }

  const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

  const coreContentName = $derived(
    data.core_content_options?.find((o) => o.id === values.core_content)?.name ?? '');
  const coreRulesOn = $derived(
    (data.core_groups ?? []).reduce((n, g) => n + rulesOn(g.rules), 0));
  const coreStatus = $derived(
    coreRulesOn ? `${coreContentName} · ${plural(coreRulesOn, 'rule')} on` : coreContentName);

  function shelfStatus(shelf) {
    if (!shelf.books.length) return 'none yet';
    const on = shelf.books.filter(sourceOn);
    const rules = shelf.books.reduce((n, b) => n + rulesOn(b.rules), 0);
    let text;
    if (shelf.books.length === 1) text = on.length ? 'content on' : 'content off';
    else if (!on.length) text = 'no content';
    else if (on.length === shelf.books.length) text = 'all content';
    else text = `content from ${on.map((b) => b.name).join(', ')}`;
    return rules ? `${text} · ${plural(rules, 'rule')} on` : text;
  }
</script>

{#snippet pageRef(page)}
  {#if page}<span class="rule-page">{page}</span>{/if}
{/snippet}

{#snippet choiceStack(field, options, disabled = false)}
  <div class="radio-stack">
    {#each options as opt (opt.id)}
      <label class={['radio-card', values[field] === opt.id && 'selected']}>
        <input type="radio" name={field} value={opt.id} checked={values[field] === opt.id}
               {disabled} onchange={() => set(field, opt.id)}>
        <span class="radio-label">{opt.name}</span>{@render pageRef(opt.page)}
        {#if opt.description}<span class="rule-desc prose">{@html md(opt.description)}</span>{/if}
      </label>
    {/each}
  </div>
{/snippet}

{#snippet ruleRow(rule, depth, parent, parentOff)}
  {#if rule.kind === 'choice' && !rule.options.some((o) => o.description)}
    <!-- Bare options (no descriptions): one compact labelled select, not cards. -->
    <label class={['rule', 'rule-choice', 'rule-select', parentOff && 'rule-disabled']}
           style="--rule-depth: {depth};" data-rule={rule.setting} data-parent={parent || undefined}>
      <span class="rule-name">{rule.name}{@render pageRef(rule.page)}</span>
      <select name={rule.setting} disabled={!!parentOff}
              onchange={(e) => set(rule.setting, e.currentTarget.value)}>
        {#each rule.options as opt (opt.id)}
          <option value={opt.id} selected={values[rule.setting] === opt.id}>{opt.name}</option>
        {/each}
      </select>
    </label>
  {:else if rule.kind === 'choice'}
    <div class={['rule', 'rule-choice', parentOff && 'rule-disabled']} style="--rule-depth: {depth};" data-rule={rule.setting}
         data-parent={parent || undefined}>
      <span class="rule-body">
        <span class="rule-name">{rule.name}{@render pageRef(rule.page)}</span>
        {@render choiceStack(rule.setting, rule.options, !!parentOff)}
      </span>
    </div>
  {:else}
    {@const off = parentOff || !requiresMet(rule)}
    <label class={['rule', off && 'rule-disabled']} style="--rule-depth: {depth};"
           data-rule={rule.setting} data-parent={parent || undefined}>
      <input type="checkbox" name={rule.setting} checked={!off && !!values[rule.setting]}
             disabled={off} onchange={(e) => set(rule.setting, e.currentTarget.checked)}>
      <span class="rule-body">
        <span class="rule-name">{rule.name}{@render pageRef(rule.page)}</span>
        {#if rule.description}<span class="rule-desc prose">{@html md(rule.description)}</span>{/if}
      </span>
    </label>
    {#each rule.children.filter(shown) as child (child.id)}
      {@render ruleRow(child, depth + 1, rule.setting, off || !values[rule.setting])}
    {/each}
  {/if}
{/snippet}

{#if data.presets?.length}
  <div class="preset-buttons" role="group" aria-label="Fill rules and content from a preset">
    <span class="preset-buttons-label">Start from a preset</span>
    {#each data.presets as preset (preset.id)}
      <button type="button" class="btn mini" data-preset={preset.id}
              onclick={() => applyPreset(preset)}>{preset.name}</button>
    {/each}
  </div>
{/if}

{#if data.core_groups?.length || data.core_content_options?.length}
  <details class="source-panel shelf core-rules" data-shelf="core" open>
    <summary class="source-panel-summary">
      <span class="shelf-name">{data.core_source?.name ?? 'Core rules'}</span>
      <span class="rule-core" title="Core rules">core</span>
      <span class="shelf-status">{coreStatus}</span>
    </summary>
    {#if data.core_content_options?.length}
      <fieldset class="rule-group content-group" data-group="core_content">
        <legend>Content</legend>
        {@render choiceStack('core_content', data.core_content_options)}
      </fieldset>
    {/if}
    {#if data.core_groups?.length && data.bx_rules_offered}
      <label class="rule bx-rules-only" data-rule="bx_rules_only">
        <input type="checkbox" name="bx_rules_only" checked={bxOnly}
               onchange={(e) => setBxOnly(e.currentTarget.checked)}>
        <span class="rule-body">
          <span class="rule-name">B/X rules only</span>
          <span class="rule-desc">Offer only the optional rules the book marks for B/X play; every other optional rule is switched off.</span>
        </span>
      </label>
    {/if}
    {#each data.core_groups ?? [] as group (group.id)}
      {#if group.kind === 'choose_one' || shownRules(group).length}
        <fieldset class="rule-group" data-group={group.id}>
          <legend>{group.name}</legend>
          {#if group.kind === 'choose_one'}
            {@render choiceStack(group.setting, group.options)}
          {:else}
            {#each shownRules(group) as rule (rule.id)}
              {@render ruleRow(rule, 0, null, false)}
            {/each}
          {/if}
        </fieldset>
      {/if}
    {/each}
  </details>
{/if}

{#each data.shelves ?? [] as shelf (shelf.id)}
  <details class="source-panel shelf" data-shelf={shelf.id} open={shelf.books.length > 0}>
    <summary class="source-panel-summary">
      <span class="shelf-name">{shelf.name}</span>
      <span class="shelf-status">{shelfStatus(shelf)}</span>
    </summary>
    {#if !shelf.books.length}
      <p class="shelf-empty">{shelf.empty}</p>
    {/if}
    {#each shelf.books as book (book.id)}
      <section class="book" data-source={book.id} aria-label={book.full_name}>
        <h4 class="book-name">{book.name}</h4>
        <label class="rule book-content">
          <input type="checkbox" name={book.field} checked={sourceOn(book)}
                 onchange={(e) => setSource(book, e.currentTarget.checked)}>
          <span class="rule-body">
            <span class="rule-name">Use this {shelf.unit ?? 'book'}'s content</span>
            <span class="rule-desc">{book.adds}</span>
          </span>
        </label>
        {#if book.rules.length}
          <p class="book-rules-label">Optional rules</p>
          {#each book.rules as rule (rule.id)}
            {@render ruleRow(rule, 0, null, false)}
          {/each}
        {/if}
      </section>
    {/each}
  </details>
{/each}
