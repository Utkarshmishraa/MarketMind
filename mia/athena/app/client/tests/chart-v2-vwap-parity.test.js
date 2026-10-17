// T-962: the browser's session VWAP is held to the one formula (mia/orchestrator/ideas/series.py session_vwap: typical
// price x volume, cumulative, reset per IST session date, null while the session volume is 0). The shared fixture holds
// the owner's values on SIMULATED candles over two sessions.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { sessionVwap } from '@/components/chart-v2/indicators';

const FX = JSON.parse(fs.readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)),
  '../../../../tests/fixtures/vwap_parity.json'), 'utf8'));

describe('chart v2 session VWAP', () => {
  it('matches the server session_vwap on every candle, resetting at the session boundary', () => {
    const got = sessionVwap(FX.candles);
    expect(got).toHaveLength(FX.expected.length);
    FX.expected.forEach((exp, i) => {
      if (exp === null) expect(got[i], `bar ${i}`).toBeNull();
      else expect(Math.abs(got[i] - exp), `bar ${i}: ${got[i]} vs ${exp}`).toBeLessThan(1e-6);
    });
  });
});
