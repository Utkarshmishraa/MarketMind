import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';
import {existsSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';

// T-1281: every Desk Review view has exactly one home, and a moved view's destination page exists before the Desk copy may
// be removed. Old behaviour: no HOMES table, so a view could be deleted from the Desk with nowhere left that shows it.
const require = createRequire(import.meta.url);
const {SECTIONS, HOMES} = require('../lib/desk-logic/desk-review.js');
const APP = join(dirname(fileURLToPath(import.meta.url)), '..', 'app');

describe('Desk Review homes (T-1281)', () => {
  it('names one home for every Review view and nothing else', () => {
    expect(Object.keys(HOMES).sort()).toEqual(SECTIONS.map(s => s.id).sort());
  });

  it('keeps Today (summary + outcomes), Why no alert and Alert history on the Desk', () => {
    expect(Object.keys(HOMES).filter(id => HOMES[id] === 'KEEP').sort()).toEqual(['alerts', 'outcomes', 'quiet', 'summary']);
  });

  it('every moved view points at a web page that exists', () => {
    const moved = Object.values(HOMES).filter(h => h.startsWith('/'));
    expect(moved.length).toBeGreaterThan(0);
    for (const route of moved) expect(existsSync(join(APP, route.slice(1).split('?')[0], 'page.jsx')), route).toBe(true);
  });

  it('routes the day comparison to Trades performance', () => {
    expect(HOMES.dayreview).toBe('/personal-trades');
  });

  it('routes alert flaws and tuning candidates to Backtest research', () => {
    expect(HOMES.flaws).toBe('/backtesting?tab=alert-review');
    expect(HOMES.candidates).toBe('/backtesting?tab=alert-review');
  });

  it('uses only the known home kinds', () => {
    for (const h of Object.values(HOMES)) expect(['KEEP', 'DELETE', 'OPEN'].includes(h) || h.startsWith('/')).toBe(true);
  });
});
