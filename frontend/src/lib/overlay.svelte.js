// One overlay open at a time — drawer, modal, or popover — mirroring the old
// sheet_overlays.js contract (STYLE-GUIDE §5). Markup stays attribute-driven:
// any element with data-drawer / data-modal / data-pop opens the overlay with
// that id; [data-close], the scrim, and Esc dismiss it. The global listeners
// live in lib/events.js; panels render through components/Overlay.svelte.

class OverlayState {
  /** id of the open overlay, or null */
  id = $state(null);
  /** 'drawer' | 'modal' | 'pop' */
  kind = $state(null);
  /** trigger data (dataset + any attached payload) for templated panels */
  payload = $state.raw({});
}

export const overlay = new OverlayState();

let lastTrigger = null;
// Counts every opening. An action sent from an open overlay notes the count;
// when its answer lands, the overlay is put away only if that same opening is
// still up (not one the player opened, or reopened, while the answer was out).
let openings = 0;

/** The current opening: compare with a later call to see if it is still up. */
export function overlayOpening() {
  return overlay.id === null ? null : openings;
}
// A card that stays open across its own actions (a companion mini sheet,
// [data-keep-open]) can open another overlay from inside itself — an item on
// the mule. Still one surface at a time: the card is put away while the child
// is up, and laid back down when the child closes (×, Esc, scrim, or after
// the child's form succeeds). Leaving the page or the sheet drops it.
let parent = null;

/** Attach structured data to a trigger element: {@attach payload({...})}. */
export function payload(data) {
  return (node) => {
    node.__aosePayload = data;
  };
}

function collect(trigger) {
  if (!trigger) return {};
  return { ...trigger.dataset, ...(trigger.__aosePayload || {}) };
}

function place(panel, trigger) {
  const r = trigger.getBoundingClientRect();
  panel.style.visibility = 'hidden';
  panel.classList.add('on');
  const pw = panel.offsetWidth;
  const ph = panel.offsetHeight;
  panel.classList.remove('on');
  panel.style.visibility = '';
  let left = r.left;
  let top = r.bottom + 6;
  if (left + pw > innerWidth - 10) left = innerWidth - pw - 10;
  if (left < 10) left = 10;
  if (top + ph > innerHeight - 10) top = Math.max(10, r.top - ph - 6);
  panel.style.left = left + 'px';
  panel.style.top = top + 'px';
}

export function kindOf(el) {
  if (el.classList.contains('drawer')) return 'drawer';
  if (el.classList.contains('popover')) return 'pop';
  return 'modal';
}

export function openOverlay(id, kind, trigger = null) {
  const panel = document.getElementById(id);
  if (!panel) return;
  const host = trigger?.closest?.('.overlay') ?? null;
  if (!host) parent = null;
  else if (host.id === overlay.id && host.id !== id && host.hasAttribute('data-keep-open')) {
    parent = { id: host.id, kind: overlay.kind, trigger: lastTrigger };
  }
  overlay.id = null;
  lastTrigger = trigger;
  overlay.payload = collect(trigger);
  overlay.kind = kind;
  if (kind === 'pop' && trigger) place(panel, trigger);
  openings += 1;
  overlay.id = id;
  if (kind !== 'pop') {
    const field = panel.querySelector('input:not([type=hidden]),select,textarea,button:not(.x)');
    // late, so the panel has shown: but never pull focus back from a field the
    // player (or a quick test) already moved to, nor into a panel since closed
    const opening = openings;
    if (field) setTimeout(() => {
      if (opening !== openings || overlay.id !== id || panel.contains(document.activeElement)) return;
      try { field.focus({ preventScroll: true }); } catch { /* detached */ }
    }, 60);
  }
}

export function closeOverlay({ restoreFocus = true, back = true } = {}) {
  if (overlay.id === null) return;
  const closing = overlay.id;
  const ret = parent;
  parent = null;
  overlay.id = null;
  overlay.kind = null;
  if (back && ret && ret.id !== closing && document.getElementById(ret.id)) {
    openOverlay(ret.id, ret.kind, null);
    lastTrigger = ret.trigger;
    return;
  }
  if (restoreFocus && lastTrigger && lastTrigger.isConnected) {
    try { lastTrigger.focus({ preventScroll: true }); } catch { /* ignore */ }
  }
  lastTrigger = null;
}

/** After a data refresh: an overlay whose panel no longer exists is closed. */
export function dropOrphanOverlay() {
  if (overlay.id !== null && !document.getElementById(overlay.id)) {
    closeOverlay({ restoreFocus: false });
  }
}

export function resetOverlay() {
  parent = null;
  overlay.id = null;
  overlay.kind = null;
  overlay.payload = {};
  lastTrigger = null;
}
