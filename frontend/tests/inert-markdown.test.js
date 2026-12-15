// A player's own spell text reaches md() already made inert by the server
// (aose/engine/custom_spells.py markdown_inert: HTML-escaped, then every
// Markdown metacharacter backslash-escaped). These are its exact outputs for
// hostile input; md() must render each as text, with no live markup.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { md } from '../src/lib/format.js';

const INERT = {
  '<img src=x onerror=alert(1)>': '&lt;img src=x onerror=alert\\(1\\)&gt;',
  '[x](javascript:alert(1))': '\\[x\\]\\(javascript\\:alert\\(1\\)\\)',
  '![a](javascript:alert(1))': '\\!\\[a\\]\\(javascript\\:alert\\(1\\)\\)',
  '<javascript:alert(1)>': '&lt;javascript\\:alert\\(1\\)&gt;',
  '<script>alert(1)</script>': '&lt;script&gt;alert\\(1\\)&lt;/script&gt;',
  '[r]: javascript:alert(1)\n\n[r]': '\\[r\\]\\: javascript\\:alert\\(1\\)\n\n\\[r\\]',
  '**bold** _em_ `code`': '\\*\\*bold\\*\\* \\_em\\_ \\`code\\`',
};

for (const [raw, inert] of Object.entries(INERT)) {
  test(`md() shows inert player text as text: ${JSON.stringify(raw)}`, () => {
    const html = md(inert);
    assert.doesNotMatch(html, /<(a|img|script|strong|em|code)\b/);
    assert.doesNotMatch(html, /href=|src=["']/);
    // The words survive as text (entities decode to the original characters).
    const text = html.replace(/<\/?p>/g, '').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
      .replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#39;/g, "'").trim();
    assert.equal(text.replace(/\s+/g, ' '), raw.replace(/\s+/g, ' '));
  });
}

// Ordinary prose (I3): quotes are left raw (HTML text needs no quote
// escaping), so an apostrophe never becomes an entity a backslash can break.
const PLAIN = {
  "The caster's hand glows for 60' around.": "The caster's hand glows for 60' around\\.",
  'A "warm" ward & more': 'A "warm" ward &amp; more',
  'Heading\n===': 'Heading\n\\=\\=\\=',
};

for (const [raw, inert] of Object.entries(PLAIN)) {
  test(`md() shows ordinary inert prose as written: ${JSON.stringify(raw)}`, () => {
    const html = md(inert);
    assert.doesNotMatch(html, /&amp;#|&#x27;|<h\d/);
    const text = html.replace(/<\/?p>/g, '').replace(/&amp;/g, '&').replace(/&quot;/g, '"')
      .replace(/&#39;/g, "'").trim();
    assert.equal(text.replace(/\s+/g, ' '), raw.replace(/\s+/g, ' '));
  });
}
