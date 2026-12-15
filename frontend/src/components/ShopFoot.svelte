<script>
  // The shop's footer, pinned below the list in every host that spends
  // coins (the sheet's Market & Workshop, the wizard's Equipment step): the
  // purse, what this visit spent, the load, the receipt toggle and the way
  // out. The receipt opens above the bar, inside the same surface (one
  // surface at a time): one line per purchase, each with a Return at full
  // price (posts `line_id` to `returnUrl`). Esc closes the receipt first.
  import { money } from '../lib/format.js';
  import { purseText, receiptName } from '../lib/shop.js';

  let {
    purseLabel = 'Purse', purse = [], gold = 0, spent = 0, load = null,
    receipt = [], returnUrl = '', receiptTitle = 'This visit', emptyText = '',
    status = '', exit = null,
  } = $props();

  let open = $state(false);
  const rid = 'shop-receipt';
  const count = $derived(receipt.length);
  function onKey(event) {
    if (event.key === 'Escape' && open) {
      event.stopPropagation();
      open = false;
    }
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="shop-foot" data-testid="shop-foot" onkeydown={onKey}>
  {#if open}
    <section class="shop-receipt" id={rid} aria-label="Receipt">
      <h4>{receiptTitle}</h4>
      {#if count}
        <ul class="receipt-lines">
          {#each receipt as line (line.id)}
            <li data-testid="receipt-line">
              <span class="receipt-name">{receiptName(line)}{#if line.wait}<span class="receipt-wait">{line.wait}</span>{/if}</span>
              <span class="receipt-cost num">{money(line.paid_cp / 100)} gp</span>
              <form method="post" action={returnUrl}>
                <input type="hidden" name="line_id" value={line.id}>
                <button type="submit" class="mini"
                        aria-label="Return {receiptName(line)} for {money(line.paid_cp / 100)} gp"><span class="gem"></span>Return</button>
              </form>
            </li>
          {/each}
        </ul>
      {:else}
        <p class="hint">{emptyText || 'Nothing bought yet. Whatever you buy can go back for its full price until you are done.'}</p>
      {/if}
    </section>
  {/if}
  <div class="shop-foot-bar">
    <span class="shop-money">
      <span class="shop-purse" data-testid="shop-purse"><span class="k">{purseLabel}</span>
        <b class="num wide">{purseText(purse)}</b><b class="num narrow">{money(gold)} gp</b></span>
      {#if spent}<span class="shop-spent" data-testid="shop-spent">spent <span class="num">{money(spent)}</span> gp</span>{/if}
      {#if load}<span class="shop-load" data-testid="shop-load">{load}</span>{/if}
    </span>
    <button type="button" class="mini receipt-toggle" aria-expanded={open ? 'true' : 'false'} aria-controls={rid}
            onclick={() => { open = !open; }}><span class="gem"></span>{open ? 'Hide receipt' : 'Receipt'}{#if count}{' '}<span class="num">({count})</span>{/if}</button>
    {@render exit?.()}
  </div>
  <p class="shop-status" role="status" aria-live="polite">{status}</p>
</div>
