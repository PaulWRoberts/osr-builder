// Document-level listeners, installed once by App.svelte on mount:
//   • overlay triggers / dismissers (data-drawer, data-modal, data-pop, data-close, Esc)
//   • same-origin link clicks → client-side navigation
//   • every <form> submit → fetch (components may preventDefault first to veto,
//     e.g. a confirm() or a client-side check)
//   • Back/Forward → re-fetch the page for that URL
//   • tab back in view → catch up a shared page (state.svelte.js installCatchUp)
//   • in a campaign → the live event stream (live.svelte.js installLive)
import { closeOverlay, openOverlay, overlay } from './overlay.svelte.js';
import { installCatchUp, isNative, submit, visit } from './state.svelte.js';
import { installLive } from './live.svelte.js';

function onClick(event) {
  if (event.defaultPrevented) return;
  const target = event.target instanceof Element ? event.target : null;
  if (!target) return;

  const trigger = target.closest('[data-drawer],[data-modal],[data-pop]');
  if (trigger) {
    event.preventDefault();
    if (trigger.dataset.drawer) return openOverlay(trigger.dataset.drawer, 'drawer', trigger);
    if (trigger.dataset.modal) return openOverlay(trigger.dataset.modal, 'modal', trigger);
    return openOverlay(trigger.dataset.pop, 'pop', trigger);
  }
  if (target.closest('[data-close]')) closeOverlay();

  if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const link = target.closest('a[href]');
  if (!link || link.target || link.hasAttribute('download') || 'native' in link.dataset) return;
  const url = new URL(link.href, window.location.href);
  if (url.origin !== window.location.origin || isNative(url)) return;
  if (url.pathname === window.location.pathname && url.search === window.location.search && url.hash) return;
  event.preventDefault();
  visit(url.pathname + url.search);
}

function onSubmit(event) {
  if (event.defaultPrevented) return;
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || 'native' in form.dataset) return;
  const action = new URL(event.submitter?.getAttribute('formaction') || form.getAttribute('action') || '',
    window.location.href);
  if (action.origin !== window.location.origin) return;
  event.preventDefault();
  submit(form, event.submitter || null);
}

const FOCUSABLE = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[tabindex]:not([tabindex="-1"])';

// An open modal or drawer keeps Tab inside itself: the page behind is under the
// scrim, so focus there would be invisible. (Closed panels are inert, so Tab
// never lands in one; popovers stay non-modal.)
function keepTabInside(event) {
  if (overlay.id === null || overlay.kind === 'pop') return;
  const panel = document.getElementById(overlay.id);
  if (!panel) return;
  const stops = [...panel.querySelectorAll(FOCUSABLE)]
    .filter((el) => !el.disabled && el.getClientRects().length && !el.closest('[inert]'));
  if (!stops.length) return;
  const first = stops[0];
  const last = stops[stops.length - 1];
  const here = document.activeElement;
  const inside = panel.contains(here);
  if (event.shiftKey ? (!inside || here === first) : (!inside || here === last)) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
  }
}

function onKey(event) {
  if (event.key === 'Escape') closeOverlay();
  else if (event.key === 'Tab') keepTabInside(event);
}

function onPop() {
  visit(window.location.pathname + window.location.search, { history: 'pop' });
}

export function installGlobalHandlers() {
  document.addEventListener('click', onClick);
  document.addEventListener('submit', onSubmit);
  document.addEventListener('keydown', onKey);
  window.addEventListener('popstate', onPop);
  const uninstallCatchUp = installCatchUp();
  const uninstallLive = installLive();
  return () => {
    uninstallLive();
    uninstallCatchUp();
    document.removeEventListener('click', onClick);
    document.removeEventListener('submit', onSubmit);
    document.removeEventListener('keydown', onKey);
    window.removeEventListener('popstate', onPop);
  };
}
