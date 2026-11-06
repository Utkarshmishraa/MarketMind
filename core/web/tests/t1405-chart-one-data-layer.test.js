// T-1405 (one data layer): the Charts page polls through React Query (paused in a hidden tab, one poll per key), not a
// hand-written visibility timer. Fails on the old LiveChart, which polled the candles and the trade journal through
// components/chart/poller.js createVisibilityPoller.
import {existsSync, readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const chart = name => fileURLToPath(new URL(`../components/chart/${name}`, import.meta.url));

describe('T-1405 Charts polls through React Query', () => {
  it('has no hand-written visibility poller any more', () => {
    expect(existsSync(chart('poller.js'))).toBe(false);
    const src = readFileSync(chart('LiveChart.jsx'), 'utf8');
    expect(src).not.toMatch(/createVisibilityPoller|from '\.\/poller'/);
  });

  it('reads the candles and the trade journal as paused-when-hidden React Query polls', () => {
    const src = readFileSync(chart('LiveChart.jsx'), 'utf8');
    const polls = [...src.matchAll(/useQuery\(\{([\s\S]*?)\n  \}\);/g)].map(m => m[1]);
    const journal = polls.find(p => p.includes("'trade-journal'"));
    const candles = polls.find(p => p.includes("'candle-poll'"));
    for (const poll of [journal, candles]) {
      expect(poll).toBeTruthy();
      expect(poll).toMatch(/refetchIntervalInBackground: false/);
      expect(poll).toMatch(/refetchOnWindowFocus: /);
    }
    expect(journal).toMatch(/refetchInterval: 120_000/);
    expect(candles).toMatch(/refetchInterval: \(\) => nextCandleReadMs\(timeframe,/);   // T-3097: the timed poll
  });
});
