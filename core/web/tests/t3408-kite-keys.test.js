// T-3408 (owner 12 Nov 2026, two Kite keys): System › Kite API use shows one line per key, its own budget: requests in
// the last minute per class against Kite's limit per minute, reads moved to the other key and 429 answers (fixture values;
// limits from https://kite.trade/docs/connect/v3/exceptions/, read 12 Nov 2026). Old behaviour: the primary key's three
// family rows only, so the main book's key (where most reads go) was never seen.
import { describe, expect, it } from 'vitest';
import { kiteUsageRows } from '../components/system/kite-usage.js';
import { kiteUseFigure } from '../components/system/kite-accounts-model.js';

const fam = (requests, limit, pct, status = 'OK') => ({ requests_last_minute: requests, limit_per_minute: limit, percent_of_limit: pct,
  busiest_percent_last_hour: pct, requests_last_hour: requests, longest_wait_s: 0, status });
const key = (account, label, role, families, extra = {}) => ({ account, label, role, status: 'OK', families,
  moved_away_last_hour: 0, http_429_last_hour: 0, ...extra });
const USAGE = { status: 'NEAR_LIMIT', families: {}, keys: [
  key('primary', 'Account A', 'tracked', { quote: fam(3, 60, 5), historical: fam(150, 180, 83.3, 'NEAR_LIMIT'), other: fam(4, 600, 0.7) },
    { status: 'NEAR_LIMIT', moved_away_last_hour: 2 }),
  key('second', 'Account B (main)', 'book', { quote: fam(40, 60, 66.7), historical: fam(20, 180, 11.1), other: fam(9, 600, 1.5) },
    { http_429_last_hour: 1 }),
] };

describe('Kite API use per key', () => {
  it('one line per key with each class against its limit per minute, moved reads and 429s', () => {
    const rows = kiteUsageRows(USAGE);
    expect(rows.map(r => r.name)).toEqual(['Account A', 'Account B (main)']);
    expect(rows[0].text).toBe('Quotes 3/60 · History 150/180 · Other 4/600 a min · 2 moved');
    expect(rows[0].tone).toBe('action');
    expect(rows[1].text).toBe('Quotes 40/60 · History 20/180 · Other 9/600 a min · 1 refused (429)');
    expect(rows[1].tone).toBe('action');                                  // a 429 is never shown as fine
    expect(rows[1].title).toContain('main book');
    expect(rows[1].title).toContain('1 answered 429');
  });

  it('T-3857: a key that took reads over after the other key answered 429 says so, and its title names the spread', () => {
    const out = { ...USAGE, keys: [{ ...USAGE.keys[0], spread_reads: 12, took_over_429: 2 }, { ...USAGE.keys[1], spread_reads: 9 }] };
    const rows = kiteUsageRows(out);
    expect(rows[0].text).toBe('Quotes 3/60 · History 150/180 · Other 4/600 a min · 2 moved · took 2 over after a 429');
    expect(rows[0].title).toContain('12 quote and candle reads placed here because this key had the most free budget, 2 taken over');
    expect(rows[1].text).not.toContain('took');                           // nothing taken over: the line is unchanged
    expect(rows[1].title).toContain('9 quote and candle reads placed here');
  });

  it('a key not logged in says so; one key keeps the three family rows', () => {
    const out = { ...USAGE, keys: [USAGE.keys[0], { ...USAGE.keys[1], logged_in: false }] };
    expect(kiteUsageRows(out)[1]).toMatchObject({ text: 'not logged in', tone: 'action' });
    expect(kiteUsageRows({ status: 'OK', families: {}, keys: [USAGE.keys[0]] }).map(r => r.name))
      .toEqual(['Quotes', 'Candle history', 'Other calls']);
  });

  it('the KPI names the key and class nearest its limit', () => {
    expect(kiteUseFigure(USAGE)).toMatchObject({ value: '150 of 180/min', family: 'Account A · Candle history', percent: 83.3 });
  });
});
