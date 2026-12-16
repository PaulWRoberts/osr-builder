<script>
  import { md } from '../lib/format.js';
  // Shared ruleset form body (settings preset editor, wizard Customise step,
  // campaign policy). A bookshelf, one collapsible shelf per kind of book:
  //   1. the core game: a "B/X Options Only" switch in its header, its
  //      content ("B/X content only") and the book's optional rules in the
  //      book's groups;
  //   2. supplements, 3. Carcass Crawler issues, 4. adventures: one content
  //      switch per book (with what it adds) and that book's own rules.
  // Each shelf's summary line says what is on, so a closed shelf still reads,
  // and a shelf lays its groups or books out in two columns where it is wide.
  // A rule greys out and switches off while its parent is off or a choice it
  // `requires` is not picked. A core rule or option with a `source` (Slots,
  // Carcass Crawler 2) is offered on that book's shelf instead. A nested
  // choice with a "none" option is at most one ticked checkbox (none ticked
  // posts "none"). "B/X Options Only" (`bx_rules_only`) takes B/X content only,
  // keeps only the B/X options of a choose-one group (hidden when that leaves
  // one: demihuman classes, the attack matrix), and hides every core rule the book does not mark B/X and switches
  // it off; rules from another book are left alone. Strict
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

  // Core rows and options with a `source` the shelves hold are offered on
  // that book's shelf, not the core one.
  const books = $derived(new Map((data.shelves ?? []).flatMap((s) => s.books.map((b) => [b.id, b]))));
  const onShelf = (row) => !!row.source && books.has(row.source);

  // "B/X Options Only": core rule rows the book does not mark B/X are hidden,
  // and switching it on turns them all off, takes B/X content only and a B/X
  // option of each choose-one group that has one (the server enforces the
  // same). Only core rows carry `bx`; supplement rows (no flag) and core rows
  // from another book (`source`) are never filtered.
  const bxOnly = $derived(!!values.bx_rules_only);
  const shown = (row) => !onShelf(row) && (!bxOnly || row.bx !== false);
  const shownRules = (group) => (group.rules ?? []).filter(shown);
  const groupOptions = (group) => {
    const bx = bxOnly ? group.options.filter((o) => o.bx) : [];
    return bx.length ? bx : group.options;
  };

  function nonBxSettings(rows, out = []) {
    for (const row of rows ?? []) {
      if (row.source) continue;
      if (row.kind !== 'choice' && row.bx === false) out.push(row.setting);
      nonBxSettings(row.children, out);
    }
    return out;
  }

  function setBxOnly(on) {
    const next = { ...values, bx_rules_only: on };
    if (on) {
      if (data.core_content_options?.length) next.core_content = 'bx';
      for (const g of data.core_groups ?? []) {
        if (g.kind === 'choose_one') {
          const bx = g.options.filter((o) => o.bx);
          if (bx.length && !bx.some((o) => o.id === next[g.setting])) next[g.setting] = bx[0].id;
          continue;
        }
        for (const field of nonBxSettings(g.rules)) next[field] = false;
      }
    }
    values = next;
  }

  // A nested choice with a "none" option is offered as at most one ticked
  // checkbox; with none ticked, a hidden field posts "none".
  const pickOne = (row) => row.kind === 'choice' && row.options.some((o) => o.id === 'none');
  function choiceRows(rows, out = []) {
    for (const row of rows ?? []) {
      if (row.kind === 'choice') out.push(row);
      else choiceRows(row.children, out);
    }
    return out;
  }
  const pickOneChoices = $derived(
    (data.core_groups ?? []).flatMap((g) => choiceRows(g.rules)).filter(pickOne));

  // Per book: the core options and rules its shelf offers. A rule that
  // `requires` one of those options sits under it.
  function shelfItems(book) {
    const options = [];
    for (const choice of pickOneChoices)
      for (const opt of choice.options)
        if (opt.source === book.id) options.push({ choice, opt, rules: [] });
    const rules = [];
    const walk = (rows) => {
      for (const row of rows ?? []) {
        if (row.kind === 'choice') continue;
        if (row.source === book.id) {
          const under = options.find((o) => (row.requires?.[o.choice.setting] ?? []).includes(o.opt.id));
          (under ? under.rules : rules).push(row);
        }
        walk(row.children);
      }
    };
    for (const g of data.core_groups ?? []) walk(g.rules);
    return { options, rules };
  }
  const bxRules = $derived(!!(data.core_groups?.length && data.bx_rules_offered));
  // Choose-one groups "B/X Options Only" leaves one option: not asked.
  const fixed = $derived((data.core_groups ?? []).filter(
    (g) => g.kind === 'choose_one' && bxOnly && groupOptions(g).length === 1));
  // What "B/X Options Only" settles: each choose-one group's one B/X option.
  const bxLocked = $derived((data.core_groups ?? [])
    .filter((g) => g.kind === 'choose_one' && g.options.filter((o) => o.bx).length === 1)
    .map((g) => lowerFirst(g.options.find((o) => o.bx).name)).join(', '));
  const lowerFirst = (text) => text ? text[0].toLowerCase() + text.slice(1) : '';

  const sourceOn = (book) => (values.content_sources ?? []).includes(book.id);

  function setSource(book, on) {
    const rest = (values.content_sources ?? []).filter((id) => id !== book.id);
    set('content_sources', on ? [...rest, book.id] : rest);
  }

  const requiresMet = (rule) =>
    Object.entries(rule.requires ?? {}).every(([field, allowed]) => allowed.includes(values[field]));

  // How many of these rule rows (and their children) are on and in force.
  // `keep`: which rows count (the core shelf's are the rows it shows).
  function rulesOn(rows, parentOff = false, keep = shown) {
    let n = 0;
    for (const row of rows ?? []) {
      if (row.kind === 'choice' || !keep(row)) continue;
      const off = parentOff || !requiresMet(row) || !values[row.setting];
      if (!off) n += 1;
      n += rulesOn(row.children, off, keep);
    }
    return n;
  }

  const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

  const bxContent = $derived(data.core_content_options?.find((o) => o.id !== 'all'));
  const coreContentName = $derived(
    data.core_content_options?.find((o) => o.id === values.core_content)?.name ?? '');
  const coreRulesOn = $derived(
    (data.core_groups ?? []).reduce((n, g) => n + rulesOn(g.rules), 0));
  const coreStatus = $derived(
    coreRulesOn ? `${coreContentName} · ${plural(coreRulesOn, 'rule')} on` : coreContentName);

  function shelfStatus(shelf) {
    if (!shelf.books.length) return 'none yet';
    const on = shelf.books.filter(sourceOn);
    const rules = shelf.books.reduce((n, b) => {
      const { options, rules: loose } = shelfItems(b);
      for (const { choice, opt, rules: under } of options)
        if (values[choice.setting] === opt.id) n += 1 + rulesOn(under, false, () => true);
      return n + rulesOn(b.rules) + rulesOn(loose, false, () => true);
    }, 0);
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

{#snippet pickOneBox(choice, opt, depth, label, note)}
  <label class="rule" style="--rule-depth: {depth};" data-rule={choice.setting} data-option={opt.id}>
    <input type="checkbox" name={choice.setting} value={opt.id} checked={values[choice.setting] === opt.id}
           onchange={(e) => set(choice.setting, e.currentTarget.checked ? opt.id : 'none')}>
    <span class="rule-body">
      <span class="rule-name">{label ?? opt.name}{@render pageRef(opt.page)}</span>
      {#if opt.description}<span class="rule-desc prose">{@html md(opt.description)}</span>{/if}
      {#if note}<span class="rule-desc">{note}</span>{/if}
    </span>
  </label>
{/snippet}

{#snippet ruleRow(rule, depth, parent, parentOff)}
  {#if pickOne(rule)}
    <!-- At most one ticked: none ticked is the "none" option. -->
    {@const none = rule.options.find((o) => o.id === 'none')}
    {@const away = rule.options.find((o) => o.id === values[rule.setting] && onShelf(o))}
    <div class="rule rule-choice rule-pick-one" style="--rule-depth: {depth};">
      <span class="rule-body">
        <span class="rule-name">{rule.name}{@render pageRef(rule.page)}</span>
        <span class="rule-desc">Tick at most one{#if none?.description}; with none ticked, {lowerFirst(none.description)}{:else}.{/if}
          {#if away}In use: {away.name}, from {books.get(away.source).full_name}.{/if}</span>
      </span>
    </div>
    {#each rule.options.filter((o) => o.id !== 'none' && !onShelf(o)) as opt (opt.id)}
      {@render pickOneBox(rule, opt, depth + 1)}
    {/each}
  {:else if rule.kind === 'choice' && !rule.options.some((o) => o.description)}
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
      {#if bxRules}
        <!-- In the header, so it reads with the shelf closed; a click on it
             ticks the box and leaves the shelf open or shut. -->
        <label class="shelf-switch" data-rule="bx_rules_only"
               title="Play as in 1981 Basic/Expert: only B/X content, {bxLocked}, and only the optional rules the book marks for B/X play; every other optional rule is switched off.">
          <input type="checkbox" name="bx_rules_only" checked={bxOnly}
                 onchange={(e) => setBxOnly(e.currentTarget.checked)}>
          B/X Options Only
        </label>
      {/if}
      <span class="shelf-status">{coreStatus}</span>
    </summary>
    <div class="shelf-cols">
    {#if bxContent && !(bxRules && bxOnly)}
      <fieldset class="rule-group content-group" data-group="core_content">
        <legend>Content</legend>
        <label class="rule" data-rule="core_content">
          <input type="checkbox" name="core_content" value={bxContent.id}
                 checked={values.core_content === bxContent.id}
                 onchange={(e) => set('core_content', e.currentTarget.checked ? bxContent.id : 'all')}>
          <span class="rule-body">
            <span class="rule-name">{bxContent.name}{@render pageRef(bxContent.page)}</span>
            <span class="rule-desc">{bxContent.description}</span>
          </span>
        </label>
      </fieldset>
    {/if}
    {#each data.core_groups ?? [] as group (group.id)}
      {#if group.kind === 'choose_one' ? !fixed.includes(group) : shownRules(group).length}
        <fieldset class="rule-group" data-group={group.id}>
          <legend>{group.name}</legend>
          {#if group.kind === 'choose_one'}
            {@render choiceStack(group.setting, groupOptions(group))}
          {:else}
            {#each shownRules(group) as rule (rule.id)}
              {@render ruleRow(rule, 0, null, false)}
            {/each}
          {/if}
        </fieldset>
      {/if}
    {/each}
    </div>
  </details>
{/if}

{#each pickOneChoices as choice (choice.setting)}
  {#if !values[choice.setting] || values[choice.setting] === 'none'}
    <input type="hidden" name={choice.setting} value="none">
  {/if}
{/each}

{#each data.shelves ?? [] as shelf (shelf.id)}
  <details class="source-panel shelf" data-shelf={shelf.id} open={shelf.books.length > 0}>
    <summary class="source-panel-summary">
      <span class="shelf-name">{shelf.name}</span>
      <span class="shelf-status">{shelfStatus(shelf)}</span>
    </summary>
    {#if !shelf.books.length}
      <p class="shelf-empty">{shelf.empty}</p>
    {/if}
    <div class={[shelf.books.length > 1 && 'shelf-cols']}>
    {#each shelf.books as book (book.id)}
      {@const moved = shelfItems(book)}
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
        {#if book.rules.length || moved.options.length || moved.rules.length}
          <p class="book-rules-label">Optional rules</p>
          {#each moved.options as { choice, opt, rules } (opt.id)}
            {@const core = choice.options.filter((o) => o.id !== 'none' && !onShelf(o)).map((o) => o.name)}
            {@render pickOneBox(choice, opt, 0, `${choice.name}: ${opt.name}`,
                                core.length ? `Instead of the core rules' ${core.join(' or ')}.` : '')}
            {#each rules as rule (rule.id)}
              {@render ruleRow(rule, 1, choice.setting, false)}
            {/each}
          {/each}
          {#each moved.rules as rule (rule.id)}
            {@render ruleRow(rule, 0, null, false)}
          {/each}
          {#each book.rules as rule (rule.id)}
            {@render ruleRow(rule, 0, null, false)}
          {/each}
        {/if}
      </section>
    {/each}
    </div>
  </details>
{/each}
