<script>
  // First sign-in (hosted): the one-time, permanent username. A card on the
  // desk like sign-in itself; the server owns validation and uniqueness.
  import { seedFrom, tornPolygon } from '../lib/sheaf.js';
  import { siteTitle } from '../lib/state.svelte.js';
  let { data } = $props();
  // aose.web.auth.usernames.USERNAME_RE; the hyphen is escaped because browsers
  // compile `pattern` with the v flag, where a bare '-' in a class is invalid.
  const USERNAME_PATTERN = String.raw`[A-Za-z0-9_\-]{3,24}`;
</script>

<svelte:head><title>Choose your username — {siteTitle()}</title></svelte:head>

<div class="leafpage lost-page welcome-page">
  <div class="lost-wrap">
    <section class="parch lost" style="clip-path:{tornPolygon(seedFrom('welcome'), { depth: 6 })}">
      <h1>Choose your username</h1>
      <p>This is how you appear to other players. It can't be changed later.</p>
      <form method="post" action="/welcome" class="welcome-form">
        <input type="hidden" name="next" value={data.next ?? '/'}>
        <label class="welcome-field">
          <span class="k">Username</span>
          <input name="username" value={data.username ?? ''} required minlength="3" maxlength="24"
                 pattern={USERNAME_PATTERN} autocomplete="username" autocapitalize="off"
                 spellcheck="false" aria-describedby="welcome-hint" aria-invalid={data.error ? 'true' : null}>
        </label>
        <p id="welcome-hint" class="welcome-hint">3–24 letters, numbers, _ or -.</p>
        {#if data.error}<p class="auth-error" role="alert">{data.error}</p>{/if}
        <button class="gbtn" type="submit"><span class="gem"></span>Save username</button>
      </form>
    </section>
  </div>
</div>
