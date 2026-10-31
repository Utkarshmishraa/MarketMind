import fs from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import fmtCore from '../lib/desk-logic/fmt-core.js';

// T-2376 (T-2353 / T-1529): one per-lot money rule; the Desk (desk-model, desk-format) and Trades (personal/model, plain)
// read fmt-core.js's moneyFromEntry, no copies of the formula
const {moneyFromEntry} = fmtCore;
const read = f => fs.readFileSync(path.resolve(__dirname, '..', f), 'utf8');
describe('T-2376 one money-from-entry rule', () => {
  it('measures a level from the entry per lot, signed by side, null when unknown', () => {
    expect(moneyFromEntry(110, 100, 65)).toBe(650);
    expect(moneyFromEntry(90, 100, 65)).toBe(-650);
    expect(moneyFromEntry(90, 100, 50, -1)).toBe(500);          // a short gains when price falls
    expect(moneyFromEntry('110.5', '100', '2')).toBe(21);         // numeric strings, as the Tracker sends some fields
    expect(moneyFromEntry(110, null, 65)).toBeNull();
    expect(moneyFromEntry(110, 100, '')).toBeNull();
  });
  it('no file keeps its own copy of the formula', () => {
    for (const f of ['lib/desk-logic/desk-model.js', 'lib/desk-logic/desk-format.js', 'components/personal/model.js', 'components/personal/plain.js']) {
      const src = read(f);
      expect(src, f).not.toMatch(/export function moneyFromEntry|\(v - entry\) \* lot|points \* lotSize/);
      expect(src, f).toMatch(/moneyFromEntry/);
    }
  });
});
