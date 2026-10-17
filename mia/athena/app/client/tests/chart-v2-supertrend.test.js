// T-398 (user 8 Oct): Supertrend (7,3) on the v2 chart, same definition as the Orchestrator (C-003). The fixture's
// expected values were produced by mia/orchestrator/indicators.py supertrend_series on the same candles.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { supertrend, computeIndicators, SUPERTREND } from '@/components/chart-v2/indicators';

// T-954: the shared parity fixture (server values on SIMULATED candles) every Supertrend copy is held to
const PARITY = JSON.parse(fs.readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)),
  '../../../../tests/fixtures/supertrend_parity.json'), 'utf8')).cases;
import { V2_INDICATORS, V2_INDICATORS_DEFAULT } from '@/components/chart-v2/catalogue';
import { INDICATORS } from '@/lib/chart-history';
import { whyTexts } from '@/components/chart-v2/teaching';

const FX = {"h": [102.5, 104.3, 105.89, 107.25, 109.27, 111.44, 112.96, 113.69, 113.2, 112.54, 112.39, 111.89, 111.42, 110.42, 107.95, 105.41, 103.92, 102.44, 101.17, 100.46, 98.64, 96.48, 96.18, 96.26, 96.47, 98.2, 98.94, 98.67, 100.59, 102.75, 104.44, 108.04, 110.42, 110.72, 113.04, 115.17, 116.14, 118.84, 120.31, 119.19], "l": [99.0, 100.99, 102.27, 103.16, 105.99, 108.21, 109.12, 109.65, 110.38, 108.97, 108.43, 108.68, 108.15, 106.56, 104.75, 101.67, 100.18, 99.23, 97.77, 96.08, 95.43, 93.46, 91.98, 92.26, 93.84, 94.21, 94.97, 95.63, 96.84, 98.83, 101.81, 103.77, 106.57, 108.5, 109.07, 110.61, 113.94, 115.19, 115.88, 116.19], "c": [101.5, 103.0, 103.67, 104.76, 106.99, 109.84, 111.96, 112.39, 111.38, 110.17, 109.83, 110.29, 110.42, 109.12, 106.35, 103.27, 101.18, 100.43, 100.17, 99.16, 97.04, 94.66, 93.38, 93.86, 95.47, 96.9, 97.34, 97.23, 97.84, 100.03, 103.44, 106.74, 108.82, 109.7, 110.47, 112.21, 114.94, 117.54, 118.71, 118.19], "exp": [null, null, null, null, null, null, null, null, null, null, null, null, null, null, [100.495131, 1], [100.495131, 1], [100.495131, 1], [112.16787, -1], [110.641032, -1], [109.722313, -1], [108.44984, -1], [106.288434, -1], [105.581515, -1], [105.581515, -1], [105.581515, -1], [105.581515, -1], [105.581515, -1], [105.581515, -1], [105.581515, -1], [105.581515, -1], [105.581515, -1], [93.831982, 1], [96.496699, 1], [98.374313, 1], [99.722983, 1], [101.162557, 1], [103.30362, 1], [105.283817, 1], [106.141129, 1], [106.158111, 1]]};

describe('chart v2 Supertrend', () => {
  it('matches the Orchestrator supertrend_series value and direction on every candle', () => {
    const { value, dir } = supertrend(FX.h, FX.l, FX.c, 7, 3);
    FX.exp.forEach((e, i) => {
      if (e === null) { expect(value[i]).toBeNull(); expect(dir[i]).toBeNull(); return; }
      expect(value[i]).toBeCloseTo(e[0], 5);
      expect(dir[i]).toBe(e[1]);
    });
  });

  it('T-954: reproduces the server on every case of the shared parity fixture (7,3 and 10,3)', () => {
    expect(PARITY.length).toBeGreaterThanOrEqual(4);
    for (const c of PARITY) {
      const { value, dir } = supertrend(c.high, c.low, c.close, c.period, c.multiplier);
      c.expected.forEach((e, i) => {
        if (e === null) { expect(value[i], `${c.name} ${i}`).toBeNull(); expect(dir[i]).toBeNull(); return; }
        expect(Math.abs(value[i] - e[0]), `${c.name} ${i}`).toBeLessThan(1e-6);
        expect(dir[i], `${c.name} ${i}`).toBe(e[1]);
      });
    }
  });

  it('T-875: flips on the CURRENT final band (Seban / TradingView), as the server does', () => {
    // a gentle down-trend, then one very wide bar closing just below the previous upper band (99.375) but above the
    // current, tightened one: the standard flips up on that bar; the old code (previous band) stayed down
    const h = [], l = [], c = [];
    let price = 100;
    for (let i = 0; i < 40; i += 1) { const o = price, cl = price - 0.05; h.push(o + 0.2); l.push(cl - 0.2); c.push(cl); price = cl; }
    expect(supertrend(h, l, c, 7, 3).dir.at(-1)).toBe(-1);
    const close = 99.325;
    h.push(close); l.push(close - 40); c.push(close);
    expect(supertrend(h, l, c, 7, 3).dir.at(-1)).toBe(1);
  });

  it('uses the config parameters (indicators.yaml SUPERTREND atr_period 7, multiplier 3) and closed candles only', () => {
    expect(SUPERTREND).toEqual({ period: 7, multiplier: 3 });
    const closed = FX.c.map((c, i) => ({ time: 1000 + i * 300, open: c, high: FX.h[i], low: FX.l[i], close: c, volume: 0 }));
    const ind = computeIndicators(closed, { index: true });
    expect(ind.supertrend).toHaveLength(closed.length);
    expect(ind.supertrend.at(-1)).toBeCloseTo(FX.exp.at(-1)[0], 5);
    expect(ind.supertrend_dir.at(-1)).toBe(1);
  });

  it('is a v2-only toggle (off by default); the v1 catalogue is unchanged; EMA 9/20/50/200 kept', () => {
    expect(V2_INDICATORS.map(i => i.id)).toContain('supertrend');
    expect(V2_INDICATORS_DEFAULT.supertrend).toBe(false);
    expect(INDICATORS.map(i => i.id)).not.toContain('supertrend');
    expect(V2_INDICATORS.filter(i => i.id.startsWith('ema')).map(i => i.label)).toEqual(['EMA 9', 'EMA 20', 'EMA 50', 'EMA 200']);
    expect(whyTexts().supertrend).toMatch(/not a signal/);
  });
});
