<script>
  // Rules of the Table: the rules-preset builder. The list shows the built-in
  // presets (read-only; copy one to make it yours) and the user's own presets
  // (edit, delete). Any one of them is the default: new characters start with
  // it and open on rolling abilities. `?new=1` / `?edit=<id>` open the editor:
  // a name plus the shared RulesetFields.
  // Signed in, every form carries the session's CSRF token (`data.csrf`).
  import Overlay from '../components/Overlay.svelte';
  import { siteTitle } from '../lib/state.svelte.js';
  import RulesetFields from '../components/RulesetFields.svelte';
  import Ribbon from '../components/sheaf/Ribbon.svelte';
  let { data } = $props();
  const editor = $derived(data.editor);
</script>

<svelte:head><title>Settings - {siteTitle()}</title></svelte:head>

{#snippet defaultControl(p)}
  {#if p.default}
    <span class="preset-default" title="New characters start with this preset">
      <span class="seal" aria-hidden="true"></span>Default
    </span>
  {:else}
    <form method="post" action={p.urls.default}>
      {#if data.csrf}<input type="hidden" name="csrf" value={data.csrf}>{/if}
      <button type="submit" class="mini" aria-label="Make {p.name} the default preset"><span class="gem"></span>Make default</button>
    </form>
  {/if}
{/snippet}

<section class="leafpage rules-page">
  <div class="strip">
    <h1>Rules of the Table</h1>
    <span class="of">Rules Presets</span>
    <span class="r"><a href={data.back_url} class="mini"><span class="gem"></span>Back</a></span>
  </div>

  {#if data.saved}
    <p class="flash-slip flash flash-success">Preset saved.</p>
  {:else if data.deleted}
    <p class="flash-slip flash flash-success">Preset deleted.</p>
  {:else if data.defaulted}
    <p class="flash-slip flash flash-success">Default preset set. New characters start with it.</p>
  {/if}

  {#if editor}
    <form method="post" action={editor.action} class="settings-form preset-editor">
      {#if data.csrf}<input type="hidden" name="csrf" value={data.csrf}>{/if}
      <h2 class="preset-editor-title">{editor.id ? 'Edit preset' : 'New preset'}</h2>
      <label class="preset-name">
        <span class="k">Preset name</span>
        <input type="text" name="name" value={editor.name} maxlength="60" required
               placeholder="My table's rules" autocomplete="off">
      </label>
      <RulesetFields {data} />
      <div class="form-actions">
        <button type="submit" class="gbtn"><span class="gem"></span>Save preset</button>
        <a href={editor.cancel} class="mini"><span class="gem"></span>Cancel</a>
      </div>
    </form>
  {:else}
    <p class="muted settings-intro">
      A preset is a whole set of table rules and the books in play. New
      characters start with your <b>default</b> preset and go straight to rolling
      abilities; the character's Rules tab can switch to another. Campaign
      characters use their GM's rules instead. Editing a preset never alters
      existing characters.
    </p>

    {#if data.games}
      <nav class="game-switch" aria-label="Game">
        <span class="k">Game:</span>
        {#each data.games as g (g.id)}
          <a class={['mini', g.id === data.game_id && 'on']} href={g.settings_url}
             aria-current={g.id === data.game_id ? 'true' : undefined}><span class="gem"></span>{g.name}</a>
        {/each}
      </nav>
    {/if}

    <Ribbon text="Built-in" />
    <ul class="preset-list" data-presets="builtin">
      {#each data.builtin as p (p.id)}
        <li class={['preset-row', p.default && 'is-default']} data-preset={p.id}>
          <span class="preset-text">
            <span class="preset-title">{p.name}</span>
            <span class="preset-summary">{p.summary}</span>
          </span>
          <span class="preset-actions">
            {@render defaultControl(p)}
            <form method="post" action={p.urls.copy}>
              {#if data.csrf}<input type="hidden" name="csrf" value={data.csrf}>{/if}
              <button type="submit" class="mini"><span class="gem"></span>Copy to my presets</button>
            </form>
          </span>
        </li>
      {/each}
    </ul>

    <Ribbon text="My presets" />
    {#if data.mine.length}
      <ul class="preset-list" data-presets="mine">
        {#each data.mine as p (p.id)}
          <li class={['preset-row', p.default && 'is-default']} data-preset={p.id}>
            <span class="preset-text">
              <span class="preset-title">{p.name}</span>
              <span class="preset-summary">{p.summary}</span>
            </span>
            <span class="preset-actions">
              {@render defaultControl(p)}
              <a href={p.urls.edit} class="mini"><span class="gem"></span>Edit</a>
              <button type="button" class="mini danger" data-modal="modal-delete-preset-{p.id}"><span class="gem"></span>Delete</button>
            </span>
          </li>
        {/each}
      </ul>
    {:else}
      <p class="muted preset-empty">None yet. Copy a built-in preset or start a new one.</p>
    {/if}
    <div class="form-actions">
      <a href={data.new_url} class="gbtn"><span class="gem"></span>New preset</a>
    </div>
  {/if}
</section>

{#if !editor}
  {#each data.mine as p (p.id)}
    <Overlay id="modal-delete-preset-{p.id}" label="Delete preset">
      <div class="ov-head"><h3>Delete This Preset?</h3><button class="x" data-close>×</button></div>
      <div class="ov-body">
        <p>Delete <b>{p.name}</b> for good? Characters already made with it keep their rules. This cannot be undone.</p>
        <form method="post" action={p.urls.delete} class="inline-form">
          {#if data.csrf}<input type="hidden" name="csrf" value={data.csrf}>{/if}
          <button type="button" class="gbtn" data-close><span class="gem"></span>Keep it</button>
          <button type="submit" class="gbtn danger"><span class="gem"></span>Delete preset</button>
        </form>
      </div>
    </Overlay>
  {/each}
{/if}
