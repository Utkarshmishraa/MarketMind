// T-1143: the System card's rows from the shared limiter counts (fixture values; limits from kite.trade, read 20 Oct 2026).
import { describe, expect, it } from 'vitest';
import { kiteUsageRows, kiteUsageSummary } from '../components/system-v2/kite-usage.js';

const fam = (status, pct, peak, extra = {}) => ({ status, limit_per_second: 1, target_per_second: 0.8,
  last_minute: { requests: Math.round(pct * 0.6), per_second: pct / 100, percent_of_limit: pct, longest_wait_s: 0, ...extra },
  busiest_minute_last_hour: { requests: Math.round(peak * 0.6), per_second: peak / 100, percent_of_limit: peak } });
const USAGE = { status: 'NEAR_LIMIT', families: { quote: fam('NEAR_LIMIT', 85, 90, { longest_wait_s: 4 }), historical: fam('OK', 10, 40), other: fam('OK', 2, 5) } };

describe('Kite API use card', () => {
  it('three fixed rows, each against its documented limit, with the wait in the tooltip', () => {
    const rows = kiteUsageRows(USAGE);
    expect(rows.map(r => r.name)).toEqual(['Quotes', 'Candle history', 'Other calls']);
    expect(rows[0]).toMatchObject({ tone: 'action', text: '85% now · peak 90%' });
    expect(rows[0].title).toContain('waited up to 4 s');
    expect(rows[0].title).toContain('of 1/s');
    expect(rows[1].tone).toBe('ok');
  });
  it('before the read the rows hold their place; a missing family is never shown as fine', () => {
    expect(kiteUsageRows(null).map(r => r.text)).toEqual(['…', '…', '…']);
    expect(kiteUsageRows({ status: 'OK', families: {} })[0]).toMatchObject({ text: 'not reported', tone: 'action' });
  });
  it('the summary line names the state plainly', () => {
    expect(kiteUsageSummary(USAGE).tone).toBe('action');
    expect(kiteUsageSummary({ status: 'AT_LIMIT' }).text).toMatch(/429/);
    expect(kiteUsageSummary({ status: 'OK' }).tone).toBe('ok');
    expect(kiteUsageSummary(null, 'Operations summary unavailable').text).toContain('unavailable');
    expect(kiteUsageSummary({ status: 'UNREADABLE', reason: 'OSError' }).text).toContain('unreadable');
  });
});
