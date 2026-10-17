import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import IndexStrip, { kiteName } from '../components/dashboard/IndexStrip.jsx';
import KpiStrip from '../components/dashboard/KpiStrip.jsx';
import Movers from '../components/dashboard/Movers.jsx';

// 7 Oct UI feedback. SIMULATED fixtures.
const hover = { bind: () => ({}), hide: () => {} };
const feed = { error: '', data: { source: 'KITE_CLOSED', orchestrator: { status: 'DELAYED', observed_at: '2026-10-05T10:00:00+00:00' }, vix: { current: 14.46, change: 0.97, percent_change: 7.19 },
  breadth: { advances: 13, declines: 35, ratio: 0.37 }, indices: [
    { symbol: 'NIFTY', name: 'NIFTY 50', last: 22421.95, change: -198.5, percent_change: -0.88, open: 22543.7, high: 22610.6, low: 22217.3, previous_close: 22620.45 },
    { symbol: 'BANKNIFTY', name: 'BANK NIFTY', last: 54450.75, change: -182.3, percent_change: -0.33, open: 1, high: 55091.45, low: 54066.6, previous_close: 54633.05 },
    { symbol: 'MIDCPNIFTY', name: 'NIFTY MIDCAP SELECT', last: 13562.75, change: -168.45, percent_change: -1.23, high: 13754.8, low: 13427.75, previous_close: 13731.2 }] } };

describe('index table', () => {
  const html = renderToStaticMarkup(<IndexStrip feed={feed} selected="NSE:NIFTY 50" onSelect={() => {}} hover={hover} selectable={new Set(['NSE:NIFTY 50', 'NSE:NIFTY BANK'])} />);
  it('uses the exchange (Kite) index names, never "Bank" or "BANK NIFTY"', () => {
    expect(kiteName(feed.data.indices[1])).toBe('NIFTY BANK');
    expect(html).toContain('NIFTY BANK');
    expect(html).toContain('NIFTY 50');
    expect(html).not.toMatch(/BANK NIFTY|>Bank</);
    expect(html).toContain('INDIA VIX');
  });
  it('is one dense table; only indices with a verified constituent list can switch the heatmap', () => {
    expect(html).toContain('<table');
    expect(html).not.toContain('indexTile');
    const buttons = [...html.matchAll(/<button[^>]*>([^<]*)<\/button>/g)].map(m => m[1]);
    expect(buttons).toEqual(['NIFTY 50', 'NIFTY BANK']);   // NIFTY MID SELECT has no official list: level only
  });
});

describe('KPI strip', () => {
  const stats = { sectors: [{ name: 'Financial Services', count: 12, avg: 0.8 }, { name: 'Information Technology', count: 6, avg: -0.5 }] };
  const html = renderToStaticMarkup(<KpiStrip universe={{ name: 'NIFTY 50' }} stats={stats} ideas={{ data: { buy: [{}], sell: [] }, error: '' }} health={{ data: { athena: 'healthy' }, error: false }} hover={hover} insight={feed} />);
  it('is one line without News or My trades', () => {
    expect(html).toContain('Session summary');
    expect(html).not.toMatch(/News|My trades/);
    expect(html).toContain('Financials');
    expect(html).toContain('1 bullish · 0 bearish');
  });
});

describe('movers table', () => {
  const item = (symbol, pct, price, sector) => ({ symbol, dayChangePct: pct, currentPrice: price, sector, quoteStatus: 'VALID', companyName: symbol });
  const items = [item('AAA', 2, 100, 'Financial Services'), item('BBB', 3, 50, 'Information Technology'), item('CCC', -1, 10, 'Metals & Mining')];
  it('lists the rising ones sorted by move with sortable column headers', () => {
    const html = renderToStaticMarkup(<Movers items={items} hover={hover} onOpen={() => {}} />);
    expect(html.indexOf('BBB')).toBeLessThan(html.indexOf('AAA'));
    expect(html).not.toContain('>CCC<');
    expect(html).toContain('aria-sort="descending"');
    expect(html).toContain('Falling · 1');
  });
});
