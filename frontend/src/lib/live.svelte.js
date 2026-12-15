// Live campaign events (aose/web/live.py): while the signed-in user is in an
// active campaign (`session.live` on every page payload) this tab keeps one
// EventSource open on /campaigns/events.
//
// Each event is written for this user on the server: { kind, text, campaign,
// characters, mine }. Someone else's doing shows as a toast that stays until
// dismissed (nothing is stored — a closed tab misses it). Whatever it touched,
// a page showing it quietly re-reads — that is how inventories and the party
// stash stay current. `mine` is the user's own action echoed to their other
// tabs: no toast, just the refresh.
import { app, refreshQuietly, toast } from './state.svelte.js';

const URL = '/campaigns/events';
let source = null;
let broken = false;

function pageCharacters() {
  const ids = new Set(Object.keys(app.versions ?? {}));
  const match = window.location.pathname.match(/^\/character\/([^/]+)/);
  if (match) ids.add(decodeURIComponent(match[1]));
  return ids;
}

function pageCampaign() {
  const match = window.location.pathname.match(/^\/campaigns\/([^/]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

/** Does the page on screen show something this event changed? */
export function affects(event) {
  if (app.page === 'sheet') {
    const mine = pageCharacters();
    if ((event.characters ?? []).some((id) => mine.has(id))) return true;
    return event.kind === 'stash' && event.campaign != null
      && app.data?.party_stash?.campaign_id === event.campaign;
  }
  if ((app.page ?? '').startsWith('campaigns/')) {
    return event.campaign != null && pageCampaign() === event.campaign;
  }
  return false;
}

function onMessage(message) {
  let event;
  try { event = JSON.parse(message.data); } catch { return; }
  // a roll someone shared reads like a dice readout; anything else is a campaign event
  if (!event.mine && event.text) toast(event.text, event.kind === 'roll' ? 'roll' : 'event');
  if (affects(event)) refreshQuietly();
}

function open() {
  source = new EventSource(URL);
  source.onmessage = onMessage;
  source.onopen = () => {
    // Back after a drop: whatever happened meanwhile went unheard.
    if (broken) refreshQuietly();
    broken = false;
  };
  source.onerror = () => {
    broken = true;
    // CLOSED: the server said 204 (no active campaign) or refused; the next
    // page payload decides whether to try again.
    if (source && source.readyState === EventSource.CLOSED) source = null;
  };
}

function close() {
  if (source) source.close();
  source = null;
  broken = false;
}

/** Open or close the stream to match `session.live`. */
export function syncLive(on) {
  if (typeof window === 'undefined' || typeof EventSource === 'undefined') return;
  if (on && !source) open();
  else if (!on && source) close();
}

/** Installed once by installGlobalHandlers: follows session.live. */
export function installLive() {
  const stop = $effect.root(() => {
    $effect(() => syncLive(Boolean(app.session?.live)));
  });
  // Leaving for the back/forward cache: hang up, and pick up on the way back.
  const back = (event) => { if (event.persisted) syncLive(Boolean(app.session?.live)); };
  window.addEventListener('pagehide', close);
  window.addEventListener('pageshow', back);
  return () => {
    stop();
    window.removeEventListener('pagehide', close);
    window.removeEventListener('pageshow', back);
    close();
  };
}
