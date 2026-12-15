<script>
  // Read-only digest of a campaign's rules (ruleset_summary_view): one entry
  // per group, in the book's order, then Campaign restrictions. Collapsed by
  // default on the wizard's first step; open on the campaign rules page.
  let { summary = [], open = false } = $props();
</script>

<details class="campaign-rules" {open}>
  <summary>Campaign rules</summary>
  <dl>
    {#each summary as entry (entry.group)}
      <dt>{entry.group}</dt>
      <dd>
        {#each entry.items as item, i (i)}{#if i > 0}<span aria-hidden="true"> · </span>{/if}<span class="rules-summary-item">{item}</span>{/each}
      </dd>
    {/each}
  </dl>
</details>
