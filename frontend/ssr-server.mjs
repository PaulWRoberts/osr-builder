// Line-delimited JSON render server for aose/web/ssr.py (tests only).
// stdin: one page payload per line.  stdout: {"head","body"} or {"error"} per line.
import { createInterface } from 'node:readline';
import { renderPage } from './dist-ssr/ssr.js';

const rl = createInterface({ input: process.stdin, crlfDelay: Infinity });
rl.on('line', (line) => {
  let out;
  try {
    const { head, body } = renderPage(JSON.parse(line));
    out = { head, body };
  } catch (err) {
    out = { error: String((err && err.stack) || err) };
  }
  process.stdout.write(JSON.stringify(out) + '\n');
});
