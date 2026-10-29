// T-2163 (29 Oct layout follow-ups). Behaviour on mocked inputs; layout numbers come from the one layout config
// (lib/ui-layout.js, generated from mia/config/ui/layout.json), never literals of the test's own.
import {readdirSync, readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '../lib/ui-layout.js';
import {breakpointFor, phoneMediaQuery} from '../lib/ui-core/breakpoint.js';
import {touchPhone} from '../components/alerts-global/useGlobalAlerts.js';
import {healthPlaced} from '../components/system/system-screens.js';

const web = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const cssFiles = dir => readdirSync(dir, {withFileTypes: true}).flatMap(e => {
  const full = path.join(dir, e.name);
  if (e.isDirectory()) return e.name === 'node_modules' || e.name.startsWith('.') ? [] : cssFiles(full);
  return e.name.endsWith('.css') ? [full] : [];
});

// a tiny matchMedia for the phone query's two parts: (max-width) alone, or max-width + max-height + landscape
function mediaAt(width, height, coarse) {
  const fits = q => q.split(',').some(part => {
    const max = (k) => { const m = part.match(new RegExp(`\\(max-${k}: (\\d+)px\\)`)); return m ? Number(m[1]) : Infinity; };
    return width <= max('width') && height <= max('height') && (!/landscape/.test(part) || width > height);
  });
  return {matchMedia: q => ({matches: q === '(pointer: coarse)' ? coarse : fits(q)})};
}

describe('T-2163 one phone rule: portrait or a phone held sideways', () => {
  const p = LAYOUT.bp.phone;
  const sideways = [p.landscapeMaxWidth - 1, p.landscapeMaxHeight - 1];
  it('the media query says what breakpointFor says', () => {
    for (const [w, h] of [[p.maxWidth, 800], sideways, [p.landscapeMaxWidth + 1, p.landscapeMaxHeight - 1], [1366, 768]]) {
      expect(mediaAt(w, h, true).matchMedia(phoneMediaQuery(LAYOUT)).matches, `${w}x${h}`).toBe(breakpointFor(w, LAYOUT, h) === 'phone');
    }
  });
  it('a touch phone held sideways is a phone for the alert sounds too (old: portrait width only)', () => {
    expect(touchPhone(mediaAt(...sideways, true))).toBe(true);
    expect(touchPhone(mediaAt(p.maxWidth, 800, true))).toBe(true);
    expect(touchPhone(mediaAt(...sideways, false))).toBe(false);   // a mouse screen is never the phone companion
    expect(touchPhone(mediaAt(1366, 768, true))).toBe(false);
    expect(touchPhone({matchMedia: () => { throw new Error('no matchMedia'); }})).toBe(false);
  });
  it('every CSS block for the phone width uses the whole phone rule (old: Shell, Dashboard heatmap, page scroll were portrait only)', () => {
    const portrait = `(max-width: ${p.maxWidth}px)`;
    const wrong = [];
    for (const file of [...cssFiles(path.join(web, 'app')), ...cssFiles(path.join(web, 'components')), ...cssFiles(path.join(web, 'lib'))]) {
      for (const [, query] of readFileSync(file, 'utf8').matchAll(/@media\s*([^{]+)\{/g)) {
        const q = query.trim().replace(/\s+/g, ' ');
        if (q.includes(portrait) && q !== phoneMediaQuery(LAYOUT)) wrong.push(`${path.relative(web, file)}: ${q}`);
      }
    }
    expect(wrong).toEqual([]);
  });
});

describe('T-2163 System Health places its cards once every read that ranks or sizes a card has answered', () => {
  const done = {isFetched: true, status: 'success'};
  const failed = {isFetched: true, status: 'error'};
  const waiting = {isFetched: false, status: 'pending'};
  const reads = {board: done, kite: done, batch: done, collection: done};
  it('waits for the nightly jobs and the data collection (old: placed on the board and Kite alone, then the cards re-ranked)', () => {
    expect(healthPlaced({...reads, batch: waiting})).toBe(false);
    expect(healthPlaced({...reads, collection: waiting})).toBe(false);
    expect(healthPlaced({...reads, board: waiting})).toBe(false);
    expect(healthPlaced({...reads, kite: waiting})).toBe(false);
    expect(healthPlaced(reads)).toBe(true);
  });
  it('a failed read counts as answered, and a retried failed read never unplaces the grid', () => {
    expect(healthPlaced({...reads, batch: failed, collection: failed})).toBe(true);
    expect(healthPlaced({...reads, batch: {isFetched: true, status: 'pending'}})).toBe(true);
  });
  it('the development PC never waits for Kite (it never reads it)', () => {
    expect(healthPlaced({...reads, kite: waiting, dev: true})).toBe(true);
  });
});
