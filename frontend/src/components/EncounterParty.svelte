<script>
  // The party in an encounter (referee only): campaign characters, their
  // retainers and animals. Their hit points are the sheet's own: a change
  // here lands on the character with the referee's HP receipt, and the
  // player is told. Saves and attacks are the sheet's, every modifier
  // counted (an animal's from its stat block); rolls are made by the server.
  // Hit points change through one quick field ("-6" damage, "+3" heal,
  // "=10" set, a bare number damage), parsed by the server. In Run mode
  // (`picker` false) the picker is left to Prep.
  import Token from '../pages/campaigns/Token.svelte';
  import { hpPercent, hpState } from '../lib/encounter.js';
  let { encounter, base, csrf, ascending, targetAc, visibility, saves = [], picker = true } = $props();
  const short = $derived(Object.fromEntries(saves.map((s) => [s.key, s.short])));
  const party = $derived(encounter.party ?? []);
  const options = $derived(encounter.party_options ?? []);
  const inParty = $derived(new Set(party.map((p) => [p.kind, p.assignment_id, p.ref].filter(Boolean).join(':'))));
  const acText = (p) => (ascending ? `${p.aac}` : `${p.ac} [${p.aac}]`);
  const signed = (n) => (n >= 0 ? `+${n}` : `${n}`);
  const KIND = { character: 'Character', retainer: 'Retainer', animal: 'Animal' };
  const toHit = (p, a) => (ascending ? `Attack ${signed(a.bonus)}` : `THAC0 ${a.thac0}`);
</script>

{#snippet roll(p, label, fields, aria)}
  <form method="post" action="{base}/party/{p.pid}/roll" class="enc-roll"><Token {csrf} />
    {#each Object.entries(fields) as [k, v] (k)}<input type="hidden" name={k} value={v}>{/each}
    {#if fields.kind === 'attack'}<input type="hidden" name="target_ac" value={targetAc}>{/if}
    <input type="hidden" name="visibility" value={visibility}>
    <button class="btn" aria-label={aria}>{label}</button>
  </form>
{/snippet}

<section class="group" data-party><div class="bar">Party<span class="meta">{party.length} in the encounter</span></div><div class="gbody">
  {#if !picker}
  {:else if options.length}
    <form method="post" action="{base}/party" class="campaign-form" data-reset data-party-add><Token {csrf} />
      <div class="enc-picks">
        {#each options as o (o.key)}
          <fieldset class="enc-pick"><legend>{o.name}</legend>
            {#each [{ ...o, label: o.name }, ...o.retainers.map((r) => ({ ...r, label: `${r.name} (retainer)` })), ...o.animals.map((a) => ({ ...a, label: `${a.name} (${a.bonded ? 'companion' : 'animal'})` }))] as m (m.key)}
              <label class="campaign-check"><input type="checkbox" name="member" value={m.key} disabled={inParty.has(m.key)}>{' '}{m.label}{#if inParty.has(m.key)}{' · in'}{:else if m.down}{' · down'}{/if}</label>
            {/each}
          </fieldset>
        {/each}
      </div>
      <div class="campaign-actions"><button class="btn">Bring in chosen</button><button class="btn dark" name="whole" value="1">Bring in the whole party</button></div>
      <p class="campaign-meta">The whole party is every character, retainer and bonded companion still standing; other animals join one at a time.</p>
    </form>
  {:else}<p class="campaign-meta">No characters are in this campaign yet.</p>{/if}

  {#if party.length}
  <div class="enc-grid">
    {#each party as p (p.pid)}
      {@const state = p.gone ? 'calm' : hpState(p.hp, p.hp_max)}
      <article class="enc-monster hp-{state}" class:down={p.down} data-party-member={p.pid} aria-label={p.name}>
        <header>
          <h3>{p.name}{#if p.gone}{' '}<span class="enc-down">left the campaign</span>{:else if p.down}{' '}<span class="enc-down">{p.death_state}</span>{/if}</h3>
          <span class="campaign-meta">{KIND[p.kind]}{#if p.owner} of {p.owner}{/if}{#if !p.gone} · AC {acText(p)}{#if p.thac0 !== undefined}{' · '}{#if ascending}Attack {signed(19 - p.thac0)}{:else}THAC0 {p.thac0}{/if}{/if}{#if p.loyalty !== undefined} · Loyalty {p.loyalty}{/if}{#if p.morale !== undefined} · ML {p.morale}{/if}{/if}</span>
        </header>
        {#if !p.gone}
          <div class="enc-hp">
            <span class="enc-hpnum"><span class="campaign-hp" data-hp>{p.hp}</span><span class="campaign-meta">{' '}/ {p.hp_max} hp</span></span>
            <form method="post" action="{base}/party/{p.pid}/hp" class="enc-quickhp" data-reset><Token {csrf} /><input type="hidden" name="operation_id" value={p.operation_id}>
              <input type="text" name="change" required maxlength="12" autocomplete="off" aria-label="{p.name} hit points change" placeholder="-6, +3, =10">
              <button class="btn" aria-label="Apply hit points to {p.name}">Apply</button>
            </form>
            <span class="enc-hpbar hp-{state}" aria-hidden="true"><span style="width:{hpPercent(p.hp, p.hp_max)}%"></span></span>
          </div>
          {#if p.attacks.length}
            <div class="enc-attacks">
              {#each p.attacks as a (a.key)}
                <div class="enc-attack"><span>{a.count > 1 ? `${a.count} × ` : ''}{a.name} ({a.damage}) · {toHit(p, a)}</span>
                  {@render roll(p, 'Hit', { kind: 'attack', key: a.key, weapon: a.weapon ?? '' }, `${p.name} ${a.name} attack roll`)}
                  {@render roll(p, 'Dmg', { kind: 'damage', key: a.key, weapon: a.weapon ?? '' }, `${p.name} ${a.name} damage roll`)}
                </div>
              {/each}
            </div>
          {/if}
          <div class="enc-saves">
            {#each p.saves as s (s.key)}{@render roll(p, `${short[s.key] ?? s.label} ${s.value}`, { kind: 'save', key: s.key }, `${p.name} save versus ${s.label}`)}{/each}
          </div>
        {/if}
        <form method="post" action="{base}/party/{p.pid}/remove" class="enc-remove"><Token {csrf} /><button class="btn danger" aria-label="Remove {p.name} from the encounter">Remove</button></form>
      </article>
    {/each}
  </div>
  {/if}
</div></section>
