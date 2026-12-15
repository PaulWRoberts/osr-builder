<script>
  // The referee's dungeon turn clock: 10-minute turns, light sources burning
  // down, the rest the party owes, effect and spell timers, and wandering
  // monster checks. Every change posts the clock's revision, so a double
  // click moves it once.
  import Shell from './Shell.svelte';
  import Token from './Token.svelte';
  let { data } = $props();
  const campaign = $derived(data.campaign);
  const clock = $derived(data.clock);
  const csrf = $derived(data.csrf);
  const base = $derived(`/campaigns/${data.campaign.id}/clock`);
  const settings = $derived(clock.settings);

  const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
  const pct = (left, total) => Math.max(0, Math.min(100, Math.round((left / Math.max(1, total)) * 100)));
  let lightKind = $state('');
  const confirmReset = (event) => {
    if (!confirm('Reset the clock to turn 0? Lights and timers are cleared; settings stay.')) event.preventDefault();
  };
</script>

{#snippet hidden()}<Token {csrf} /><input type="hidden" name="revision" value={clock.revision}>{/snippet}

<Shell title="Turn clock — {campaign.name}">
  <header class="campaign-heading"><h1>Turn clock</h1>
    <p>{campaign.name} · Count dungeon turns, burn down torches and lanterns, keep the party's rest (1 turn in {settings.rest_every}) and spell or effect timers, and know when a wandering monster check is due. Only you see the clock.</p>
    <div class="campaign-actions"><a class="btn" href="/campaigns/{campaign.id}/encounters">Encounters</a><a class="btn" href="/campaigns/{campaign.id}">Back to roster</a></div></header>

  <section class="group" data-clock><div class="bar">Turn {clock.turn}<span class="meta">{clock.elapsed} elapsed</span></div><div class="gbody clock-body">
    <p class="clock-turn"><strong data-testid="clock-turn">Turn {clock.turn}</strong> <span class="campaign-meta">{clock.elapsed}</span></p>
    <div class="clock-actions">
      <form method="post" action="{base}/advance">{@render hidden()}<input type="hidden" name="turns" value="1"><button class="btn dark">+1 turn</button></form>
      <form method="post" action="{base}/advance">{@render hidden()}<input type="hidden" name="turns" value="1"><input type="hidden" name="rest" value="1"><button class="btn">Rest 1 turn</button></form>
      <form method="post" action="{base}/advance">{@render hidden()}<input type="hidden" name="turns" value="6"><button class="btn">+1 hour</button></form>
      <form method="post" action="{base}/advance" class="enc-inline">{@render hidden()}
        <label>Turns<input type="number" name="turns" min="1" max={clock.max_advance} value="1" aria-label="Turns to advance"></label>
        <label class="clock-check"><input type="checkbox" name="rest" value="1"> resting</label>
        <button class="btn">Advance</button></form>
    </div>

    <div class="clock-status">
      <div class="clock-rest" class:warn={clock.rest.overdue} data-testid="clock-rest">
        {#if clock.rest.overdue}<strong>Rest overdue</strong> ({plural(clock.since_rest, 'turn')} without rest): {clock.rest_penalty}.
        {:else if clock.rest.due}<strong>Rest due this turn</strong> ({plural(clock.since_rest, 'turn')} explored).
        {:else}Rest due in {plural(clock.rest.turns_to_rest, 'turn')} ({plural(clock.since_rest, 'turn')} explored).{/if}
      </div>
      <div class="clock-wandering" class:warn={clock.checks_due > 0} data-testid="clock-checks">
        {#if clock.checks_due > 0}
          <strong>{plural(clock.checks_due, 'wandering monster check')} due</strong> ({settings.check_chance}-in-{settings.check_die})
          <form method="post" action="{base}/check" class="enc-roll">{@render hidden()}<button class="btn dark">Roll check</button></form>
          <form method="post" action="{base}/skip" class="enc-roll">{@render hidden()}<button class="btn">Skip</button></form>
        {:else if settings.check_every > 0}
          Next wandering monster check in {plural(clock.turns_to_check, 'turn')}{#if settings.auto_check} (rolled automatically){/if}.
          <form method="post" action="{base}/check" class="enc-roll">{@render hidden()}<button class="btn">Roll a check now</button></form>
        {/if}
        {#if settings.wandering_table}<a class="btn" href="/campaigns/{campaign.id}/tables/{encodeURIComponent(settings.wandering_table)}">Wandering monster table</a>{/if}
      </div>
    </div>
  </div></section>

  <div class="campaign-columns">
    <section class="group" data-lights><div class="bar">Light sources<span class="meta">{clock.lights.filter((l) => l.lit).length} lit</span></div><div class="gbody">
      {#if clock.lights.length}<ul class="clock-list">{#each clock.lights as l (l.id)}
        <li data-light={l.name} class:out={!l.lit}>
          <span class="clock-item"><strong>{l.name}</strong> <span class="campaign-meta">{#if l.left <= 0}burnt out{:else}{plural(l.left, 'turn')} left{#if !l.lit} · doused{/if}{/if}</span>
            <span class="enc-hpbar" aria-hidden="true"><span style="width:{pct(l.left, l.turns)}%"></span></span></span>
          <form method="post" action="{base}/lights/{l.id}" class="enc-inline">{@render hidden()}
            {#if l.left <= 0 || l.left < l.turns}<button class="btn" name="action" value="relight" aria-label="Renew {l.name}">Renew</button>{/if}
            {#if l.lit}<button class="btn" name="action" value="douse" aria-label="Douse {l.name}">Douse</button>
            {:else if l.left > 0}<button class="btn" name="action" value="light" aria-label="Light {l.name}">Light</button>{/if}
            <button class="btn danger" name="action" value="remove" aria-label="Remove {l.name}">Remove</button>
          </form></li>{/each}</ul>
      {:else}<p class="campaign-meta">Nothing lit.</p>{/if}
      <form method="post" action="{base}/lights" class="campaign-form">{@render hidden()}
        <div class="enc-inline">
          <label>Light<select name="kind" bind:value={lightKind} aria-label="Light source">
            {#each clock.light_kinds as k (k.id)}<option value={k.id}>{k.name} ({k.turns} turns)</option>{/each}
            <option value="">Other…</option></select></label>
          {#if !lightKind}<label>Name<input name="name" maxlength="80" required placeholder="Candle" aria-label="Light name"></label>
            <label>Turns<input type="number" name="turns" min="1" max="1000" required aria-label="Turns it burns"></label>{/if}
          <label>Number<input type="number" name="count" min="1" max="10" value="1" aria-label="Number to light"></label>
          <button class="btn dark">Light</button>
        </div>
      </form>
    </div></section>

    <section class="group" data-timers><div class="bar">Spells and effects<span class="meta">{clock.timers.length}</span></div><div class="gbody">
      {#if clock.timers.length}<ul class="clock-list">{#each clock.timers as t (t.id)}
        <li data-timer={t.name}><span class="clock-item"><strong>{t.name}</strong> <span class="campaign-meta">{plural(t.left, 'turn')} left{#if t.kind === 'spell'} · spell{/if}{#if t.source} · {t.source}{/if}</span>
          <span class="enc-hpbar" aria-hidden="true"><span style="width:{pct(t.left, t.turns)}%"></span></span></span>
          <form method="post" action="{base}/timers/{t.id}/remove">{@render hidden()}<button class="btn" aria-label="End {t.name}">End</button></form></li>{/each}</ul>
      {:else}<p class="campaign-meta">No timers running.</p>{/if}
      <form method="post" action="{base}/timers" class="campaign-form">{@render hidden()}
        <div class="enc-inline">
          <label>Name<input name="name" maxlength="80" required placeholder="Light (spell)" aria-label="Timer name"></label>
          <label>Turns<input name="turns" maxlength="20" required size="6" placeholder="12 or 1d6" aria-label="Timer turns"></label>
          <label>Kind<select name="kind" aria-label="Timer kind"><option value="effect">Effect</option><option value="spell">Spell</option></select></label>
          <label>Source<input name="source" maxlength="80" placeholder="Who cast it" aria-label="Timer source"></label>
          <button class="btn dark">Start timer</button>
        </div>
      </form>
    </div></section>
  </div>

  <section class="group" data-log><div class="bar">Log<span class="meta">newest first</span></div><div class="gbody">
    {#if clock.log.length}<ol class="enc-log">{#each clock.log as line, i (i)}<li>{line.text}</li>{/each}</ol>
    {:else}<p class="campaign-meta">Turns, lights, rests and checks appear here.</p>{/if}
  </div></section>

  <section class="group" data-settings><div class="bar">Settings</div><div class="gbody">
    <form method="post" action="{base}/settings" class="campaign-form">{@render hidden()}
      <div class="enc-inline">
        <label>Rest 1 turn in<input type="number" name="rest_every" min="2" max="24" value={settings.rest_every} aria-label="Rest 1 turn in"></label>
        <label>Check every (turns)<input type="number" name="check_every" min="1" max="24" value={settings.check_every} aria-label="Check every"></label>
        <label>Encounter on (in 6)<input type="number" name="check_chance" min="0" max="6" value={settings.check_chance} aria-label="Encounter chance in 6"></label>
        <label>Wandering monster table<input name="wandering_table" maxlength="120" value={settings.wandering_table} placeholder="Table id (optional)" aria-label="Wandering monster table"></label>
      </div>
      <label class="clock-check"><input type="checkbox" name="auto_check" value="1" checked={settings.auto_check}> Roll checks automatically as turns pass (an encounter stops the clock)</label>
      <button class="btn">Save settings</button>
    </form>
    <form method="post" action="{base}/reset" onsubmit={confirmReset} class="campaign-actions">{@render hidden()}<button class="btn danger">Reset clock</button></form>
  </div></section>
</Shell>
