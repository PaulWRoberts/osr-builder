<script>
  // Ability trade-down (was adjust.html + its balance script): every 2 points
  // lowered buy 1 raised. The budget is spent across raises in order; a raise
  // that outran it is clamped; Next waits until the books balance.
  import { app } from '../../lib/state.svelte.js';
  let { data } = $props();
  const prime = $derived((app.game.terms?.prime_requisite ?? '').toLowerCase());
  const rows = $derived(data.adjust_rows);

  const initialLowers = (rs) => Object.fromEntries(rs.filter((r) => r.lowerable).map((r) => [r.name, r.lower_val ?? 0]));
  const initialRaises = (rs) => Object.fromEntries(rs.filter((r) => r.raisable).map((r) => [r.name, r.raise_val ?? 0]));
  // Both reset from the server's rows on refresh; edits reassign them together.
  let lowers = $derived(initialLowers(rows));
  let raises = $derived(clampRaises(initialRaises(rows), initialLowers(rows)));

  function total(map) { return Object.values(map).reduce((a, v) => a + (Number(v) || 0), 0); }
  function clampRaises(rs, ls) {
    let left = total(ls) / 2;
    const out = {};
    for (const r of rows.filter((x) => x.raisable)) {
      const v = Math.min(Number(rs[r.name]) || 0, left);
      out[r.name] = v;
      left -= v;
    }
    return out;
  }

  const freed = $derived(total(lowers));
  const spent = $derived(total(raises));
  const left = $derived(freed / 2 - spent);
  const limitOf = (name) => (raises[name] || 0) + left;

  function setLower(name, value) {
    lowers = { ...lowers, [name]: parseInt(value, 10) || 0 };
    raises = clampRaises(raises, lowers);
  }
  function setRaise(name, value) {
    raises = clampRaises({ ...raises, [name]: parseInt(value, 10) || 0 }, lowers);
  }
  const tally = $derived(freed === 0
    ? 'No adjustments — leave as is, or trade points to raise a prime.'
    : left === 0 ? `Balanced: ${freed} points freed buy ${spent} raised.` : `Points to spend: ${left}`);
</script>

<h2>Ability Score Adjustments</h2>
<p class="muted">
  Optionally trade points down to raise a {prime}. Every <strong>2
  points lowered</strong> buys <strong>1 point raised</strong> &mdash; no waste.
  Only prime requisites may be raised (max {data.raise_cap}); only {data.lowerable.join('/')} that aren&rsquo;t a
  prime (or class-restricted) may be lowered. Leave everything at 0 to skip.
</p>

<form method="post" action="/wizard/{data.draft_id}/adjust" class="step-form">
  <table class="abilities-roll">
    <thead>
      <tr><th>Ability</th><th>Score</th><th>Raise</th><th>Lower</th></tr>
    </thead>
    <tbody>
      {#each rows as row (row.name)}
        <tr>
          <td>{row.name}</td>
          <td class="num">{row.score}</td>
          <td class="num">
            {#if row.raisable}
              {@const limit = limitOf(row.name)}
              <select name="raise_{row.name}" class="adjust-raise" value={String(raises[row.name] ?? 0)}
                      disabled={limit === 0} onchange={(e) => setRaise(row.name, e.currentTarget.value)}>
                {#each row.raise_options as opt (opt.amount)}
                  <option value={String(opt.amount)} hidden={opt.amount > limit} disabled={opt.amount > limit}>
                    {opt.final}{#if opt.amount === 0} (no change){/if}
                  </option>
                {/each}
              </select>
            {:else}&mdash;{/if}
          </td>
          <td class="num">
            {#if row.lowerable}
              <select name="lower_{row.name}" class="adjust-lower" value={String(lowers[row.name] ?? 0)}
                      onchange={(e) => setLower(row.name, e.currentTarget.value)}>
                {#each row.lower_options as opt (opt.amount)}
                  <option value={String(opt.amount)}>
                    {opt.final}{#if opt.amount === 0} (no change){/if}
                  </option>
                {/each}
              </select>
            {:else}&mdash;{/if}
          </td>
        </tr>
      {/each}
    </tbody>
  </table>
  <p id="adjust-balance" class="muted" aria-live="polite">{tally}</p>
  <button type="submit" id="adjust-next" class="primary" disabled={left !== 0}>Next: HP &amp; Skills &rarr;</button>
</form>
