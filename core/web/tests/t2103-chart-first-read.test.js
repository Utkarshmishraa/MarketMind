// T-2103 / T-1986 (perf probe 31 Oct, /chart: the 1D read answered at 181 ms, then the 7-day older page, and only then
// was anything drawn): the chart's first candle read is drawn on its own and the older page is merged in after it.
// Old code: LiveChart awaited both reads before setPayload, and readFirstThenOlder did not exist. SIMULATED candles.
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {describe, expect, it} from 'vitest';
import {readFirstThenOlder} from '../lib/chart-history.js';

const bar = (t) => ({time: t, open: 1, high: 2, low: 0.5, close: 1.5, volume: 0});
const TODAY = {symbol: 'NIFTY', candles: [bar(1000), bar(1900)]};
const OLDER = {candles: [bar(100), bar(1000)]};

function deferred() { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; }); return {promise, resolve, reject}; }

describe('T-2103 the first candle read is drawn before the older page', () => {
  it('draws the selected range at once, then the merged history', async () => {
    const older = deferred(), shown = [];
    const asked = [];
    const run = readFirstThenOlder({
      first: {range: '1D'}, olderFor: (body) => ({range: 'MAX', before: body.candles[0].time}),
      read: (q) => { asked.push(q.range); return q.range === '1D' ? Promise.resolve(TODAY) : older.promise; },
      show: (body, {first}) => shown.push({first, times: body.candles.map((c) => c.time)}),
    });
    await new Promise((r) => setTimeout(r, 0));
    expect(asked).toEqual(['1D', 'MAX']);
    expect(shown).toEqual([{first: true, times: [1000, 1900]}]);   // drawn while the older page is still in flight
    older.resolve(OLDER);
    expect((await run).candles.map((c) => c.time)).toEqual([100, 1000, 1900]);
    expect(shown[1]).toEqual({first: false, times: [100, 1000, 1900]});
  });

  it('keeps the first answer when the older page fails or is empty, and stops when aborted', async () => {
    const shown = [];
    const failing = await readFirstThenOlder({first: {}, olderFor: () => ({}), show: (b) => shown.push(b),
      read: (q) => (q.before === undefined && !shown.length ? Promise.resolve(TODAY) : Promise.reject(new Error('HTTP 503')))});
    expect(failing).toBe(TODAY);
    expect(shown).toEqual([TODAY]);
    const empty = await readFirstThenOlder({first: {a: 1}, olderFor: () => ({b: 1}), show: () => {},
      read: (q) => Promise.resolve(q.a ? TODAY : {candles: []})});
    expect(empty).toBe(TODAY);
    const none = [];
    expect(await readFirstThenOlder({first: {}, olderFor: () => null, read: async () => TODAY, show: (b) => none.push(b), aborted: () => true})).toBeNull();
    expect(none).toEqual([]);
  });

  it('the Charts page reads its candles through it', () => {
    const src = readFileSync(join(__dirname, '..', 'components', 'chart', 'LiveChart.jsx'), 'utf8');
    expect(src).toContain('await readFirstThenOlder({');
  });
});
