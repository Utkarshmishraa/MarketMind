// Owner 16 Nov 2026 (Option chain, live page: "the charts at the lower tables for OI data look too big; the data on
// screen below is not very easy to read and has a scroll bar too"): the OI charts are capped by one layout value
// (layout.json optionCharts.chartMaxH, the CSS variable --oi-chart-h: a chart, its heading and its key numbers fit in
// about half a 1366 x 768 screen), sit side by side where the room allows with Expand for one full-width chart; no box
// under components/market-insight scrolls inside a fixed height except the chain matrix; a strike list shows the strikes
// near ATM until Show all. Fails on the old code: the charts scaled with the page width (425 px at 1366, 607 px at
// 1920), the tables and the strike list scrolled in 70vh / 420 px boxes. SIMULATED data.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {LAYOUT} from '../lib/ui-layout.js';
import {innerScrollCount} from '../lib/ui-core/inner-scroll.js';
import {ChartPair} from '../components/market-insight/OiAnalyticsTab.jsx';
import {nearStrikes} from '../components/market-insight/PriceVsOiTab.jsx';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const read = rel => fs.readFileSync(path.join(WEB, rel), 'utf8');

describe('Option chain: charts sized by one layout value', () => {
  it('the chart cap comes from layout.json and fits half a 1366 x 768 screen with its heading and numbers', () => {
    const h = LAYOUT.optionCharts.chartMaxH;
    expect(h + 84).toBeLessThanOrEqual(768 / 2);
    expect(read('app/ui-tokens.css')).toContain(`--oi-chart-h: ${h}px;`);
    expect(read('components/market-insight/MarketInsight.module.css')).toMatch(/\.chart \{[^}]*max-height: var\(--oi-chart-h\)/);
  });
  it('two charts side by side, each with Expand for a full-width view', () => {
    const html = renderToStaticMarkup(<ChartPair><p>one</p><p>two</p></ChartPair>);
    expect((html.match(/data-testid="oi-chart-expand"/g) || []).length).toBe(2);
    expect(html).toContain('Expand');
  });
});

describe('Option chain: no inner scroll bars', () => {
  it('no stylesheet under components/market-insight scrolls inside a fixed height, except the chain matrix', () => {
    const dir = path.join(WEB, 'components/market-insight');
    const hits = fs.readdirSync(dir).filter(f => f.endsWith('.css')).filter(f => innerScrollCount(read(`components/market-insight/${f}`)));
    expect(hits).toEqual([]);
    expect(innerScrollCount('.a { max-height: 70vh; overflow: auto; }')).toBe(1);
    expect(innerScrollCount('.t [data-chain-scroll] { max-height: 70vh; overflow: auto; }')).toBe(0);
    expect(innerScrollCount('.a { overflow-x: auto; max-width: 100%; }')).toBe(0);
  });
  it('a strike list shows the strikes near ATM (and the chosen one) until Show all', () => {
    const strikes = Array.from({length: 41}, (_, i) => ({strike: 24000 + 50 * i, is_atm: i === 20}));
    const n = LAYOUT.optionCharts.strikeNear;
    const near = nearStrikes(strikes, 25000, 24000);
    expect(near.length).toBe(2 * n + 2);   // ATM ± n, and the chosen far strike
    expect(near.map(x => x.strike)).toContain(24000);
    expect(nearStrikes(strikes, 25000, 25000, true)).toHaveLength(41);
  });
});
