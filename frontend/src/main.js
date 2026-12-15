import { mount } from 'svelte';
import App from './App.svelte';
import './app.css';

const seed = document.getElementById('aose-initial');
const initial = seed ? JSON.parse(seed.textContent) : null;
const target = document.getElementById('app');
// Any server-rendered markup (test-mode SSR only) is replaced, not hydrated.
target.textContent = '';
mount(App, { target, props: { initial } });
