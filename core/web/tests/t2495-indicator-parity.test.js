// T-2495: the web chart's indicator copy (components/chart/indicators.js) against the ONE server implementation
// (core/market_contracts/indicators.py). The fixture holds the server's values on fixed SIMULATED candles; the Python
// test orchestrator/tests/test_t2495_indicator_references.py proves the fixture IS the server module (and checks that
// module against textbook references). Supertrend and VWAP have their own parity files (T-954, T-962).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { computeIndicators, rsi, adx } from '@/components/chart/indicators';

const CASES = JSON.parse(fs.readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)),
  '../../tests/fixtures/indicator_parity.json'), 'utf8')).cases;

const close = (a, e, label) => {
  if (e === null) { expect(a, label).toBeNull(); return; }
  expect(a, label).not.toBeNull();
  expect(Math.abs(a - e), label).toBeLessThanOrEqual(1e-7 * Math.max(1, Math.abs(e)));
};

describe('T-2495 web chart indicators = the server module', () => {
  it('reproduces every server series on every fixture case (EMA, RSI, ATR, ADX, Bollinger, volume SMA, VWAP)', () => {
    expect(CASES.length).toBeGreaterThanOrEqual(3);
    for (const c of CASES) {
      const candles = c.time.map((t, i) => ({ time: t, open: c.close[i], high: c.high[i], low: c.low[i], close: c.close[i], volume: c.volume[i] }));
      const ind = computeIndicators(candles, { index: false, intraday: true });
      for (const [key, expected] of Object.entries(c.expected)) {
        const got = { bb_mid: ind.bb_mid, bb_upper: ind.bb_upper, bb_lower: ind.bb_lower }[key] || ind[key];
        expect(got, `${c.name} ${key}`).toHaveLength(expected.length);
        expected.forEach((e, i) => close(got[i], e, `${c.name} ${key} [${i}]`));
      }
    }
  });

  it('RSI is 100 on a flat window (average loss 0), as the server: never a missing value', () => {
    expect(rsi(Array(20).fill(100), 14).slice(14)).toEqual(Array(6).fill(100));
  });

  it('ADX(14) exists on the last bar of exactly 28 bars (TA-Lib lookback 2n-1), as the server', () => {
    const c = CASES.find(x => x.name === 'adx_exactly_2n');
    const out = adx(c.high, c.low, c.close, 14);
    expect(out[26]).toBeNull();
    close(out[27], c.expected.adx14[27], 'adx[27]');
  });
});
