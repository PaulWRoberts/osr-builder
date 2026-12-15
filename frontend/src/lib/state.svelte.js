// App state + the whole request cycle. The server owns every rule; the client
// fetches page payloads and posts forms, never page reloads.
//
//   visit(url)            GET url as JSON → render that page (history push)
//   submit(form, button)  POST the form → server 303 → {redirect} → GET target
//
// There is no live push. A page shared with other people (a sheet, its party
// stash, a campaign page) catches up instead: after a refused action (409 —
// someone else changed it first) and when its tab comes back into view.
//
// Requests run one at a time through a queue so a quick second click always
// carries the revision produced by the first (hosted optimistic concurrency).
import { tick } from 'svelte';
import { closeOverlay, dropOrphanOverlay, kindOf, openOverlay, overlayOpening, resetOverlay } from './overlay.svelte.js';
import { rollDice } from './dice.svelte.js';

const SPA_HEADERS = { 'X-AOSE-SPA': '1', Accept: 'application/json' };

class AppState {
  page = $state(null);
  data = $state.raw({});
  session = $state.raw({});
  /** the game of the shown page's subject: terms, save names, coins (the payload's `game` block) */
  game = $state.raw({});
  versions = $state.raw({});
  /** current path + search the page was loaded from */
  url = $state('/');
  /** changes only when a different page is shown → remounts the page component */
  pageKey = $state('');
  /** bumps on every payload; pending picks (move/sell/qty) re-derive from it */
  dataVersion = $state(0);
  /** the shown page answered a POST (the address bar still has the form's URL) */
  fromPost = $state(false);
  busy = $state(false);
  toasts = $state([]);
  /** this tab's latest roll readouts, newest first (the dice box lists them) */
  recentRolls = $state([]);
}

export const app = new AppState();

/** The shown page's game's short brand ("OSE"), for the plaque and page titles. */
export const brand = () => app.game.short_name ?? '';

/** The site's title ("OSE Character Builder"; the public site's own title,
 * which may not name the game). */
export const siteTitle = () => app.game.title ?? `${brand()} Character Builder`;

/** The ids of the shown page's game's coins, in its order. */
export const coinIds = () => (app.game.currency ?? []).map((d) => d.id);

// ── toasts ──────────────────────────────────────────────────────────────────
// Errors and notices fade on their own; campaign events pile up until
// dismissed or the page is closed. A dice result ('dice') stays until
// dismissed too, but only the latest: a new one takes its place, so a run of
// rolls (the wizard's six scores) never stacks over the page's buttons.
let toastSeq = 0;
// On-sheet rolls ('roll') fade too: the dice box keeps the recent ones.
const FADE = { error: 9000, info: 4000, roll: 15000 };
const MAX_TOASTS = 50;
export function toast(text, kind = 'error') {
  const id = ++toastSeq;
  const kept = kind === 'dice' ? app.toasts.filter((t) => t.kind !== 'dice') : app.toasts;
  app.toasts = [...kept, { id, text, kind }].slice(-MAX_TOASTS);
  const ms = FADE[kind];
  if (ms) setTimeout(() => dismissToast(id), ms);
}
export function dismissToast(id) {
  app.toasts = app.toasts.filter((t) => t.id !== id);
}
export function dismissAllToasts() {
  app.toasts = [];
}

const MAX_RECENT = 12;
let rollSeq = 0;
/** Keep a roll readout for the dice box's "Recent" list. */
function noteRoll(text, kind) {
  app.recentRolls = [{ id: ++rollSeq, text, kind }, ...app.recentRolls].slice(0, MAX_RECENT);
}

// ── page state ──────────────────────────────────────────────────────────────
function pathOf(url) {
  return new URL(url, 'http://local').pathname;
}

let loadedAt = 0;

function apply(payload, url) {
  loadedAt = Date.now();
  app.page = payload.page;
  app.data = payload.data ?? {};
  app.session = payload.session ?? {};
  app.game = payload.game ?? {};
  app.versions = payload.versions ?? {};
  app.dataVersion += 1;
  const key = `${payload.page} ${pathOf(url)}`;
  if (key !== app.pageKey) app.pageKey = key;
}

/** Seed from the payload embedded in the shell (browser) or passed to SSR. */
export function init(initial) {
  resetOverlay();
  app.toasts = [];
  app.busy = false;
  const url = typeof window !== 'undefined'
    ? window.location.pathname + window.location.search
    : (initial?.url ?? '/');
  app.url = url;
  app.pageKey = '';
  if (initial) apply(initial, url);
}

export function currentPath() {
  return window.location.pathname + window.location.search;
}

// ── navigation helpers ──────────────────────────────────────────────────────
const NATIVE = [
  /^\/static\//, /^\/login(\/|$)/, /^\/logout$/, /^\/healthz$/,
  /\/export$/, /\/pdf$/, /\/print$/,
];

/** URLs the browser must load itself: downloads, print views, auth. */
export function isNative(url) {
  return NATIVE.some((re) => re.test(url.pathname)) || url.searchParams.get('print') === '1';
}

let chain = Promise.resolve();
function enqueue(task) {
  const run = chain.then(task, task);
  chain = run.catch(() => {});
  return run;
}

async function send(url, init) {
  app.busy = true;
  try {
    return await fetch(url, {
      credentials: 'same-origin',
      ...init,
      headers: { ...SPA_HEADERS, ...(init.headers || {}) },
    });
  } catch {
    toast('Network error — check the connection and try again.');
    return null;
  } finally {
    app.busy = false;
  }
}

function errorText(body, status) {
  const detail = body && body.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{loc, msg}, …]
    return detail.map((d) => `${(d.loc || []).slice(-1)[0] ?? 'field'}: ${d.msg}`).join('; ');
  }
  return `Request failed (${status}).`;
}

/**
 * history: 'push' | 'replace' | 'pop' (URL already changed by the browser)
 *          | 'none' (a POST answered with a page; keep the current URL)
 */
async function handle(res, ctx) {
  const type = res.headers.get('content-type') || '';
  if (type.includes('application/json')) {
    let body;
    try { body = await res.json(); } catch { body = null; }
    if (body && body.redirect) {
      // The server rolled dice for this action: throw them while the result
      // page loads, and show it only once they have settled.
      let settled = body.dice?.length ? rollDice(body.dice) : ctx.settled;
      // …and say in words what they came to, once they have landed.
      if (body.rolled) {
        settled = Promise.resolve(settled).then(() => {
          // the dice box lists its own rolls (`quiet`): no toast over it
          if (!ctx.quiet) toast(body.rolled, ctx.brief ? 'roll' : 'dice');
          noteRoll(body.rolled, 'dice');
        });
      }
      // …or say what happened instead (a roll for the referee's eyes only).
      if (body.notice) {
        if (!ctx.quiet) toast(body.notice, 'info');
        noteRoll(body.notice, 'notice');
      }
      return follow(body.redirect, { ...ctx, settled });
    }
    if (body && body.page) {
      if (ctx.settled) await ctx.settled;
      await commit(body, ctx);
      return true;
    }
    toast(errorText(body, res.status));
    return false;
  }
  if (type.includes('text/html') && res.ok) {
    // Not an app page (sign-in, a print view): let the browser take over.
    window.location.assign(res.url);
    return false;
  }
  toast(res.ok ? 'Unexpected response from the server.' : `Server error (${res.status}).`);
  return false;
}

async function follow(location, ctx) {
  const target = new URL(location, window.location.href);
  if (target.origin !== window.location.origin || isNative(target)) {
    window.location.assign(target.href);
    return false;
  }
  const path = target.pathname + target.search;
  const res = await send(path, { method: 'GET' });
  if (!res) return false;
  return handle(res, {
    ...ctx,
    url: path,
    history: path === currentPath() ? 'replace' : 'push',
    hash: target.hash ? decodeURIComponent(target.hash.slice(1)) : null,
  });
}

async function commit(body, ctx) {
  const before = app.pageKey;
  if (ctx.history === 'push' && ctx.url !== currentPath()) window.history.pushState({}, '', ctx.url);
  // same address: keep the entry's state (a retainer view lives in it)
  else if (ctx.history === 'replace') {
    window.history.replaceState(ctx.url === currentPath() ? (window.history.state ?? {}) : {}, '', ctx.url);
  }
  if (ctx.history !== 'none') app.url = ctx.url;
  app.fromPost = ctx.history === 'none';
  apply(body, ctx.history === 'none' ? (body.url ?? app.url) : app.url);
  const changedPage = app.pageKey !== before;
  if (changedPage) {
    closeOverlay({ restoreFocus: false, back: false });
    window.scrollTo(0, 0);
  }
  await tick();
  if (ctx.hash) {
    // e.g. POST …/level-up/fighter/roll → #modal-levelup-fighter stays open
    const panel = document.getElementById(ctx.hash);
    if (panel && panel.classList.contains('overlay')) openOverlay(ctx.hash, kindOf(panel));
  } else if (ctx.submitted && !ctx.submitted.inDrawer
             && ctx.submitted.opening !== null && overlayOpening() === ctx.submitted.opening) {
    // A finished action closes its modal/popover, as the old reload did;
    // drawers (bulk management) stay open at the same tab and scroll. Only the
    // overlay it was sent from, and only while that opening is still up: one
    // the player opened while the answer was on its way stays open.
    closeOverlay({ restoreFocus: false });
  }
  dropOrphanOverlay();
}

// ── public API ──────────────────────────────────────────────────────────────
export function visit(url, { history = 'push' } = {}) {
  return enqueue(async () => {
    const res = await send(url, { method: 'GET' });
    if (!res) return false;
    return handle(res, { url, history });
  });
}

export function refresh() {
  return visit(currentPath(), { history: 'replace' });
}

// ── catching up with other people's changes ─────────────────────────────────
/** Pages showing state other people change too (an encounter: a PC's initiative rolled on their sheet). */
const SHARED_PAGES = /^(sheet|campaigns\/(roster|character|activity|rolls|encounter))$/;
/** A page loaded this recently is fresh enough on return. */
const FRESH_MS = 10_000;

/**
 * Quietly re-read the page on screen: no toast, no history entry, overlays
 * stay open (one whose thing is gone closes). Not queued — callers run it
 * inside the queue. Gives up silently on anything but the same page (a
 * redirect, a sign-in): the next real action will meet that itself.
 */
async function reread() {
  if (app.fromPost) return false;   // the shown page answered a POST: no URL to re-read
  const url = currentPath();
  let res;
  try {
    res = await fetch(url, { credentials: 'same-origin', headers: SPA_HEADERS });
  } catch {
    return false;
  }
  if (!res.ok || !(res.headers.get('content-type') || '').includes('application/json')) return false;
  let body;
  try { body = await res.json(); } catch { return false; }
  if (!body?.page || body.page !== app.page) return false;
  await commit(body, { url, history: 'replace' });
  return true;
}

function typing() {
  const el = document.activeElement;
  if (!el || el === document.body) return false;
  if (el.isContentEditable || el.tagName === 'TEXTAREA') return true;
  return el.tagName === 'INPUT'
    && !['button', 'submit', 'reset', 'checkbox', 'radio', 'hidden', 'file'].includes(el.type);
}

// ── live refresh (lib/live.svelte.js) ──────────────────────────────────────
let stale = false;
let rereadQueued = false;
/** Something this page shows changed elsewhere: quietly re-read it, now or —
 *  if the user is mid-entry — as soon as they leave the field. A burst of
 *  events waiting behind one request becomes one re-read. */
export function refreshQuietly() {
  if (!SHARED_PAGES.test(app.page ?? '')) return;
  if (typing()) { stale = true; return; }
  stale = false;
  if (rereadQueued) return;
  rereadQueued = true;
  enqueue(() => { rereadQueued = false; return reread(); });
}
function onFieldLeft() {
  if (stale) setTimeout(() => { if (stale && !typing()) refreshQuietly(); }, 0);
}

let catchingUp = false;
/** The tab is back in view: re-read a shared page unless it is fresh or the
 *  user is mid-entry (a re-read would reset what they are typing). */
function onReturn() {
  if (document.visibilityState !== 'visible' || catchingUp) return;
  if (!SHARED_PAGES.test(app.page ?? '') || (!stale && Date.now() - loadedAt < FRESH_MS) || typing()) return;
  stale = false;
  catchingUp = true;
  enqueue(reread).finally(() => { catchingUp = false; });
}

/** Installed once by App.svelte (via installGlobalHandlers). */
export function installCatchUp() {
  document.addEventListener('visibilitychange', onReturn);
  window.addEventListener('focus', onReturn);
  document.addEventListener('focusout', onFieldLeft);
  return () => {
    document.removeEventListener('visibilitychange', onReturn);
    window.removeEventListener('focus', onReturn);
    document.removeEventListener('focusout', onFieldLeft);
  };
}

function stampVersion(formData, action) {
  const path = new URL(action, window.location.href).pathname;
  const match = path.match(/^\/character\/([^/]+)(?:\/|$)/);
  if (!match || formData.has('revision')) return;
  const version = app.versions[decodeURIComponent(match[1])];
  if (!version) return;
  formData.set('revision', String(version.revision));
  formData.set('character_identity', version.identity);
}

/**
 * Remember a page's in-progress selections (JSON POST → 204) without leaving
 * or re-rendering it. Queued with every other request, so a roll pressed
 * right after a pick sees the pick saved first.
 */
export function savePicks(url, picks) {
  return enqueue(async () => {
    let res;
    try {
      res = await fetch(url, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { ...SPA_HEADERS, 'Content-Type': 'application/json' },
        body: JSON.stringify(picks),
      });
    } catch {
      toast('Network error — your last choice was not saved.');
      return false;
    }
    if (res.ok) return true;
    let body = null;
    try { body = await res.json(); } catch { /* not JSON */ }
    toast(errorText(body, res.status));
    return false;
  });
}

/** …/roll, …/roll-gold, …/skill-roll: actions whose answer is thrown as dice. */
export function isRollAction(action) {
  const last = new URL(action, 'http://local').pathname.split('/').filter(Boolean).pop() || '';
  return /(^|-)roll(-|$)/.test(last);
}

/**
 * A pressed roll button leaves the page until its result is shown, so it can't
 * look pressable (or be pressed again) while the dice tumble. It keeps its
 * space — nothing jumps — and comes back if the result page still has it.
 */
function putAway(button) {
  if (!button) return null;
  const { visibility } = button.style;
  const { disabled } = button;
  button.style.visibility = 'hidden';
  button.disabled = true;
  return () => {
    button.style.visibility = visibility;
    button.disabled = disabled;
  };
}

export function submit(form, submitter = null) {
  const method = (submitter?.getAttribute('formmethod') || form.getAttribute('method') || 'get').toLowerCase();
  const action = submitter?.getAttribute('formaction') || form.getAttribute('action') || currentPath();
  const formData = submitter ? new FormData(form, submitter) : new FormData(form);
  if (method !== 'post') {
    const query = new URLSearchParams(formData).toString();
    return visit(action.split('?')[0] + (query ? `?${query}` : ''));
  }
  // drawers and keep-open cards (companion mini sheets) stay open across their own actions
  const inDrawer = !!form.closest('.overlay.drawer, .overlay[data-keep-open]');
  const restore = isRollAction(action) ? putAway(submitter) : null;
  return postForm(action, formData, { inDrawer, after: (ok) => {
    if (ok && form.isConnected && form.hasAttribute('data-reset')) form.reset();
    // a refused change goes back to what the server still holds
    if (!ok && form.isConnected && form.hasAttribute('data-reset-refused')) form.reset();
  } }).finally(() => restore?.());
}

/**
 * POST ``formData`` to ``action`` through the request queue: stamp the hosted
 * revision, show the answer, and re-read the page after a 409. ``inDrawer``
 * keeps the open drawer/card open (a purchase leaves the shop where it was).
 * ``after(ok)`` runs once the page has been shown.
 */
export function postForm(action, formData, { inDrawer = false, after = null, brief = false, quiet = false } = {}) {
  // noted now, not when the queue gets to it: the overlay this was sent from
  const opening = overlayOpening();
  return enqueue(async () => {
    stampVersion(formData, action);
    const res = await send(action, { method: 'POST', body: formData });
    if (!res) return false;
    const ok = await handle(res, { url: currentPath(), history: 'none', brief, quiet, submitted: { inDrawer, opening } });
    after?.(ok);
    // Refused because someone else changed it first: the message is up;
    // now show what is really there (and the revision to act on next).
    if (!ok && res.status === 409) await reread();
    return ok;
  });
}
