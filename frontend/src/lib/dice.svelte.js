// 3D dice: replays the dice the server rolled for a request so they tumble
// across the screen and land on exactly those faces, before the page shows the
// result (see state.svelte.js → handle()).
//
// The server stays authoritative — it reports `[{sides, value}, …]` with the
// redirect (aose/engine/dice.py tray). The library (@3d-dice/dice-box-threejs,
// three.js + cannon-es) is loaded lazily, never during SSR, and any failure just
// skips the show: rollDice() always resolves.

const MODE_KEY = 'aose.dice';
const MODES = ['sound', 'silent', 'off'];
const ASSETS = '/static/dice/';
const FONT = '"IM Fell English"';
const LOAD_TIMEOUT_MS = 6000;   // a first roll waits this long for the library
const SETTLE_TIMEOUT_MS = 9000; // never hold a page hostage to the physics
const LINGER_MS = 1400;         // dice stay on the desk after they settle…
const FADE_MS = 450;            // …then fade away

const COLORSET = {
  name: 'aose-oxblood',
  foreground: '#0d0806',
  background: '#b3140f',
  outline: 'none',
  edge: '#960f0b',
  texture: 'none',
  material: 'none', // the library's matte "plastic" (phong) finish
};

// ── mode (dice + sound / dice silent / off), remembered per browser ─────────
function initialMode() {
  if (typeof window === 'undefined') return 'off';
  try {
    const saved = window.localStorage.getItem(MODE_KEY);
    if (MODES.includes(saved)) return saved;
  } catch { /* storage blocked */ }
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'off' : 'sound';
}

export const dice = $state({ mode: initialMode() });

export function cycleDiceMode() {
  dice.mode = MODES[(MODES.indexOf(dice.mode) + 1) % MODES.length];
  try { window.localStorage.setItem(MODE_KEY, dice.mode); } catch { /* ignore */ }
  if (box) box.sounds = dice.mode === 'sound';
  if (dice.mode !== 'off') warmUp();
}

// ── the box ─────────────────────────────────────────────────────────────────
let box = null;
let boxReady = null;
let tray = null;
let fadeTimer = null;

function makeTray() {
  const el = document.createElement('div');
  el.id = 'dice-tray';
  el.className = 'dice-tray';
  el.setAttribute('aria-hidden', 'true');
  document.body.appendChild(el);
  return el;
}

/**
 * The library sizes d4 labels with a fixed `ctx.font = "<n>pt <family>"` while
 * it paints the face texture (synchronously). Scale that one size up for d4
 * faces only, restoring the canvas font setter straight after.
 */
function enlargeD4Numerals(factory, factor) {
  const proto = CanvasRenderingContext2D.prototype;
  const font = Object.getOwnPropertyDescriptor(proto, 'font');
  const paint = factory.createTextMaterial;
  factory.createTextMaterial = function (die, ...rest) {
    if (die.shape !== 'd4' || !font?.set) return paint.call(this, die, ...rest);
    Object.defineProperty(proto, 'font', {
      ...font,
      set(value) {
        font.set.call(this, String(value).replace(/^([\d.]+)pt/, (_, n) => `${n * factor}pt`));
      },
    });
    try {
      return paint.call(this, die, ...rest);
    } finally {
      Object.defineProperty(proto, 'font', font);
    }
  };
}

async function loadBox() {
  const [{ default: DiceBox }] = await Promise.all([
    import('@3d-dice/dice-box-threejs'),
    document.fonts?.load(`48px ${FONT}`).catch(() => {}),
  ]);
  tray = makeTray();
  const b = new DiceBox('#dice-tray', {
    assetPath: ASSETS,
    sounds: true,            // load them once; muting just flips b.sounds
    volume: 60,
    theme_surface: 'taverntable', // wood-table surface sounds
    theme_customColorset: COLORSET,
    shadows: true,
    light_intensity: 1.15,
    gravity_multiplier: 400,
    baseScale: 90,
    strength: 1.4,
  });
  // A little sheen on the plastic, like the reference set.
  Object.assign(b.DiceFactory.material_options, { shininess: 18, specular: 0x3a3030 });
  // The library waits for each sound's `canplaythrough`, which iOS Safari
  // never fires for media it won't preload without a tap — so initialize()
  // would hang forever. Hand back the element straight away instead: it
  // buffers in the background and play() failures are already swallowed.
  b.loadAudio = (src) => {
    const audio = new Audio();
    audio.crossOrigin = 'anonymous';
    audio.preload = 'auto';
    audio.src = src;
    return Promise.resolve(audio);
  };
  // Library bug (0.0.12): the d4 face swap forgets to drop the die's stored
  // result, which every other shape does — so a forced d4 reports its
  // pre-swap value. Clearing it makes the d4 read back the face it shows.
  const swapD4 = b.swapDiceFace_D4;
  b.swapDiceFace_D4 = function (die, value) {
    swapD4.call(this, die, value);
    die.result = [];
  };
  await b.initialize();
  for (const type of ['d2', 'd3', 'd4', 'd6', 'd8', 'd10', 'd100', 'd12', 'd20']) {
    const def = b.DiceFactory.get(type);
    if (def) def.font = FONT;
  }
  // The d4's corner numerals are drawn tiny; a bigger die and bigger numerals
  // keep them legible.
  b.DiceFactory.get('d4').scale = 1.25;
  enlargeD4Numerals(b.DiceFactory, 1.7);
  b.sounds = dice.mode === 'sound';
  box = b;
  return b;
}

/** Start loading the library in the background so the first roll is instant. */
export function warmUp() {
  if (typeof window === 'undefined' || dice.mode === 'off') return null;
  if (!boxReady) {
    boxReady = loadBox().catch((err) => {
      console.warn('3D dice unavailable:', err);
      return null;
    });
  }
  return boxReady;
}

/**
 * The library's notation for a list of server dice, in order:
 *   [{sides:6,value:4},{sides:6,value:1}] → "2d6@4,1"
 * Mixed sets become "1d8+1d4@5,3". A d100 is the tens die plus a d10.
 */
export function notation(rolled) {
  const groups = [];
  const results = [];
  const push = (type, value) => {
    const last = groups[groups.length - 1];
    if (last && last.type === type) last.n += 1;
    else groups.push({ type, n: 1 });
    results.push(value);
  };
  for (const { sides, value } of rolled) {
    if (sides === 100) {
      const units = value % 10;
      const tens = (value - units) % 100;
      push('d100', tens === 0 ? 100 : tens); // "00" face
      push('d10', units === 0 ? 10 : units); // "0" face
    } else {
      push(`d${sides}`, value);
    }
  }
  if (!groups.length) return '';
  return `${groups.map((g) => `${g.n}${g.type}`).join('+')}@${results.join(',')}`;
}

function fadeOut(b) {
  clearTimeout(fadeTimer);
  fadeTimer = setTimeout(() => {
    tray.classList.remove('on');
    fadeTimer = setTimeout(() => b.clearDice(), FADE_MS);
  }, LINGER_MS);
}

/**
 * Throw `rolled` ([{sides, value}]) and resolve once the dice have settled
 * (or straight away when the dice are off / unavailable). Never rejects.
 */
export async function rollDice(rolled) {
  if (dice.mode === 'off' || !rolled?.length) return;
  const text = notation(rolled);
  if (!text) return;
  try {
    // Loading is bounded too: a box that never finishes loading must not
    // hold the page (it may still finish and serve later rolls).
    const b = await Promise.race([
      warmUp(),
      new Promise((resolve) => setTimeout(() => resolve(null), LOAD_TIMEOUT_MS)),
    ]);
    if (!b) return;
    clearTimeout(fadeTimer);
    tray.classList.add('on');
    await Promise.race([
      b.roll(text),
      new Promise((resolve) => setTimeout(resolve, SETTLE_TIMEOUT_MS)),
    ]);
    fadeOut(b);
  } catch (err) {
    console.warn('3D dice roll failed:', err);
    tray?.classList.remove('on');
  }
}
