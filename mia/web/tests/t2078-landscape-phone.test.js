// T-2078 (live 26 Oct / 29 Oct: phones held sideways, 781 x 304, 806 x 331 and 800 x 384, kept desktop columns, the
// 280 px rail and a desktop-fraction drawer). One window size class decides the phone (lib/ui-core/breakpoint.js
// breakpointFor / phoneMediaQuery from layout.json bp.phone); these checks find the places that bypassed it. Layout
// numbers come from the one layout config, never literals of the test's own.
import {readdirSync, readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '../lib/ui-layout.js';
import {breakpointFor, phoneMediaQuery} from '../lib/ui-core/breakpoint.js';
import {pageDrawerWidths} from '../components/shell/Shell.jsx';

const web = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const cssFiles = dir => readdirSync(dir, {withFileTypes: true}).flatMap(e => {
  const full = path.join(dir, e.name);
  if (e.isDirectory()) return e.name === 'node_modules' || e.name.startsWith('.') ? [] : cssFiles(full);
  return e.name.endsWith('.css') ? [full] : [];
});
const norm = q => q.trim().replace(/\s+/g, ' ').replace(/\s*:\s*/g, ': ').replace(/\(\s+/g, '(').replace(/\s+\)/g, ')');

// the screens the ticket measured on the two tester phones, held sideways
const SIDEWAYS = [[781, 304], [806, 331], [800, 384]];

describe('T-2078 a phone held sideways is a phone everywhere', () => {
  it('the measured sideways phones are phones; a short desktop window is not', () => {
    for (const [w, h] of SIDEWAYS) expect(breakpointFor(w, LAYOUT, h), `${w}x${h}`).toBe('phone');
    expect(breakpointFor(1366, LAYOUT, 420)).not.toBe('phone');
  });

  it('the shell drawer is full width on a sideways phone (old: width-only test gave it the desktop fraction)', () => {
    for (const [w, h] of SIDEWAYS) {
      const page = w - 16;
      expect(pageDrawerWidths(page, {width: w, height: h}), `${w}x${h}`).toEqual({drawerWidth: page, drawerWideWidth: page});
    }
    const page = 1000;
    expect(pageDrawerWidths(page, {width: 1366, height: 768}))
      .toEqual({drawerWidth: page * LAYOUT.drawerPct / 100, drawerWideWidth: page * LAYOUT.drawerWidePct / 100});
  });

  it('no CSS block switches to the phone look on width alone (old: page columns, fact rows, Development board, Holdings,'
    + ' Trades reconcile and Accounts used max-width 599/600 only)', () => {
    const phone = phoneMediaQuery(LAYOUT);
    const wrong = [];
    for (const file of [...cssFiles(path.join(web, 'app')), ...cssFiles(path.join(web, 'components')), ...cssFiles(path.join(web, 'lib'))]) {
      for (const [, query] of readFileSync(file, 'utf8').matchAll(/@media\s*([^{]+)\{/g)) {
        const q = norm(query);
        if (q === phone) continue;
        const widths = [...q.matchAll(/\(max-width: (\d+)px\)/g)].map(m => Number(m[1]));
        // the phone width written by hand (599 / 600); a narrower rule (380 px) only refines a portrait phone
        if (widths.some(px => px === LAYOUT.bp.phone.maxWidth || px === LAYOUT.bp.phone.maxWidth + 1)) wrong.push(`${path.relative(web, file)}: ${q}`);
      }
    }
    expect(wrong).toEqual([]);
  });
});
