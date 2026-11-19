// @vitest-environment node
// T-3999 (live 17 Nov 2026, Option chain 11:33 IST): a chain the service judged not live showed the age of its build
// stamp ('4 min') while the served read's own reason was 'oldest ATM +-2 quote is 1353 s old'. Root cause (web part):
// the page aged the read from its timestamp and ignored the read's `freshness` block. Fails on the old code: the age
// was the stamp's and the detail a fixed sentence. Fixed clock, the service's own shape (market-data label_chain).
// (Left for market-data: the positions and confluence reads carry no freshness block, and a served-stale read with no
// reason.)
import {describe, expect, it} from 'vitest';
import {dataState, staleQuotes} from '../components/market-insight/lib/labels.js';
import {freshChip} from '../components/market-insight/model.js';

const NOW = Date.parse('2026-11-17T11:33:30+05:30');
const OPEN = {is_market_open: true};
const freshness = over => ({band_steps: 2, band_rows: 5, band_age_seconds: 1353, max_age_seconds: 120, judged_at: '2026-11-17T11:33:30+05:30',
  reason: 'oldest ATM +-2 quote is 1353 s old (limit 120 s)', ...over});
const chain = over => ({symbol: 'NIFTYFPI150', source: 'KITE_STALE', timestamp: '2026-11-17T11:29:30+05:30', freshness: freshness(), ...over});

describe('T-3999 a chain that is not live says the age of the quote that made it so', () => {
  it('the age is the oldest quote near the price, not the build stamp', () => {
    const st = dataState({data: chain(), session: OPEN, now: NOW, staleAfter: 120});
    expect(st).toMatchObject({kind: 'STALE', label: 'Not live', age: 1353});
    expect(st.detail).toBe('Not live: the oldest quote within 2 strikes of the price is 22 min old (limit 2 min)');
    expect(freshChip(st, chain(), {staleAfter: 120}).text).toMatch(/NOT LIVE 22 min$/);
    expect(freshChip(st, chain(), {staleAfter: 120}).text).not.toMatch(/4 min/);
  });

  it('the quote keeps ageing after the service judged it', () => {
    expect(staleQuotes(freshness(), NOW + 60_000).age).toBe(1413);
  });

  it('a failed refresh and a quote with no time from Kite are said in words, with no service code', () => {
    const failed = staleQuotes(freshness({band_age_seconds: 40, reason: 'served while its rebuild failed: Kite did not answer'}), NOW);
    expect(failed).toEqual({age: 40, detail: 'Not live: its last refresh failed (Kite did not answer)'});
    const noTime = staleQuotes(freshness({band_age_seconds: null, reason: 'an ATM +-2 leg has no Kite quote timestamp'}), NOW);
    expect(noTime).toEqual({age: null, detail: 'Not live: a quote within 2 strikes of the price has no time from Kite'});
    for (const f of [failed, noTime, staleQuotes(freshness(), NOW)]) expect(f.detail).not.toMatch(/ATM \+-|\d{3,} s\b/);
  });

  it('a read with no freshness block keeps the stamp age and the old words', () => {
    const st = dataState({data: chain({freshness: undefined}), session: OPEN, now: NOW, staleAfter: 120});
    expect(st).toMatchObject({kind: 'STALE', label: 'Not live', detail: 'Not live: last quote is old', age: 240});
    expect(staleQuotes(null, NOW)).toBeNull();
    expect(staleQuotes({band_age_seconds: 30, max_age_seconds: 120, reason: null}, NOW)).toBeNull();   // inside its limit: nothing to say
  });
});
