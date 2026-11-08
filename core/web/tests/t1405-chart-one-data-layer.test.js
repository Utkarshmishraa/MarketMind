// T-1405 (one data layer) / T-3272 Charts rebuild (owner 8 Nov 2026): the Charts page polls its ONE chart view read
// through React Query (paused in a hidden tab, re-read on return, timed just after each whole minute), never a
// hand-written visibility timer, and no longer reads the trade journal, the candles or the OI on their own.
import {existsSync, readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const chart = name => fileURLToPath(new URL(`../components/chart/${name}`, import.meta.url));
const code = name => readFileSync(chart(name), 'utf8').replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, '');

describe('T-1405 / T-3272 Charts polls one view through React Query', () => {
  it('has no hand-written visibility poller and no LiveChart', () => {
    expect(existsSync(chart('poller.js'))).toBe(false);
    expect(existsSync(chart('LiveChart.jsx'))).toBe(false);
    expect(code('ChartsPage.jsx')).not.toMatch(/createVisibilityPoller|from '\.\/poller'/);
  });

  it('the view read is a paused-when-hidden poll timed to the bar close; the page reads no journal, candles or OI itself', () => {
    const hook = code('use-chart-view.js');
    expect(hook).toMatch(/useQuery\(\{/);
    expect(hook).toMatch(/refetchIntervalInBackground: false/);
    expect(hook).toMatch(/refetchOnWindowFocus: 'always'/);
    expect(hook).toMatch(/nextCandleReadMs\(timeframe,/);
    expect(hook).toMatch(/\/zerodha\/chart\/view/);
    const page = [code('ChartsPage.jsx'), hook, code('use-chart-canvas.js')].join('\n');
    expect(page).not.toMatch(/trade-journal|oi\/analytics|useMarketInsight|deskIdeas|'monitor'|deskInbox/);
    expect(page.match(/zerodha\/candles\/history/g) || []).toHaveLength(1);   // the drag-back page only
  });
});
