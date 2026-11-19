// T-3897: the strategy register has no route of its own since T-3273 (GET /api/ideas/strategy-register answers 404: its
// rows arrive inside the Research families read). No source of the web app may name or fetch that address, so a 404 in
// the logs can only come from an old cached bundle, never from live code (a stale comment pointing at it hid that).
import fs from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';

const root = path.join(__dirname, '..');

function sources(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, {withFileTypes: true})) {
    if (entry.name === 'node_modules' || entry.name === '.next') continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...sources(full));
    else if (/\.(js|jsx|ts|tsx|mjs)$/.test(entry.name)) out.push(full);
  }
  return out;
}

describe('T-3897 no live web code calls the removed strategy-register route', () => {
  it('names no /api/ideas/strategy-register in app, lib, components or hooks', () => {
    const hits = ['app', 'lib', 'components', 'hooks'].flatMap(d => sources(path.join(root, d)))
      .filter(f => fs.readFileSync(f, 'utf8').includes('/api/ideas/strategy-register'))
      .map(f => path.relative(root, f));
    expect(hits).toEqual([]);
  });
});
