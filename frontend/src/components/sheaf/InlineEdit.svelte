<script>
  // A value that edits in place: a quiet button showing the value (or `children`,
  // e.g. the drop-cap name) that swaps on click to a one-line form sized to the
  // field. Enter submits through the app's form interception (which also stamps
  // the hosted revision); Escape, or leaving it unchanged, puts the button back.
  import { app } from '../../lib/state.svelte.js';

  /** @type {{ action: string, name: string, value: string, label: string,
   *           extra?: Record<string, string>, children?: import('svelte').Snippet }} */
  let { action, name, value, label, extra = {}, children } = $props();

  // closes again on every new payload (a successful save); a refused save keeps the text
  let editing = $derived.by(() => { void app.dataVersion; return false; });
  let button = $state(null);

  function focusInput(el) {
    el.focus();
    el.select();
  }

  function cancel() {
    editing = false;
    queueMicrotask(() => button?.focus());
  }

  function onkeydown(event) {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    cancel();
  }

  function onblur(event) {
    if (event.relatedTarget && event.currentTarget.form?.contains(event.relatedTarget)) return;
    if (event.currentTarget.value === (value ?? '')) editing = false;
  }
</script>

{#if editing}
  <form method="post" {action} class="inline-edit">
    {#each Object.entries(extra) as [key, val] (key)}<input type="hidden" name={key} value={val}>{/each}
    <input type="text" {name} value={value ?? ''} size="30" maxlength="80" aria-label={label}
      autocomplete="off" spellcheck="false" {onkeydown} {onblur} {@attach focusInput}>
    <button type="submit" class="mini"><span class="gem"></span>Save</button>
  </form>
{:else}
  <button type="button" class="hot inline-edit" title="Edit {label}" bind:this={button}
    onclick={() => (editing = true)}>{#if children}{@render children()}{:else}{value || '—'}{/if}<svg
    class="ie-pen" viewBox="0 0 16 16" aria-hidden="true"><path d="M11.2 1.6l3.2 3.2-8.6 8.6-4 .8.8-4z M9.6 3.2l3.2 3.2"/></svg></button>
{/if}
