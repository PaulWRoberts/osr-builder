// Server-render entry, used only by the Python test suite (aose/web/ssr.py).
import { render } from 'svelte/server';
import App from './App.svelte';

export function renderPage(payload) {
  return render(App, { props: { initial: payload } });
}
