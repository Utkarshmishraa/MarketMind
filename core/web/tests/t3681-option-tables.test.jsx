// T-3681 (owner 16 Nov 2026, in session): the Option chain page's bottom area was unreadable. The chain table showed
// only a "Signals" column per side over ATM ± 10 strikes, the near-price and agreement tables ran 1800-2600 px wide
// inside a 1000 px page, the two charts were stacked (about 3300 px of page) and every table took the full width.
// Fails on the old code: no chart picker (two chart rows), the chain opened on ± 10 with one column per side, no column
// groups, no data-span on the tables. Mocked data (the shared fixtures), fixed clock; behaviour only, no layout values.
import {afterAll, beforeAll, describe, expect, it} from 'vitest';
import {act} from 'react';
import {renderWithQuery} from './support/render-query';
import {installMiniDom} from './support/mini-dom.js';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import {chartRows, InsightScreenView} from '../components/market-insight/InsightScreen.jsx';
import {ChainView, GroupedChainTable, atmSignalIndex} from '../components/market-insight/OptionChainTab.jsx';
import {BIG_TABLES, CHART_AREA, CHARTS, COLUMN_GROUPS, DEFAULT_CHARTS, DEFAULT_STRIKE_WINDOW, HALF_FIT, packSpans, toggleChart} from '../components/market-insight/model.js';
import {LAYOUT} from '../lib/ui-layout.js';
import * as F from './market-insight-fixtures.js';

const noop = () => {};
const UI = {bandWhy: '', aWhy: false, term: '', tour: 0, learn: false};
const text = h => h.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
const ctx = {symbol: 'NIFTY', symbols: ['NIFTY', 'BANKNIFTY'], session: F.OPEN, now: F.NOW, data: SCREEN_DATA, renderers: FIXTURE_RENDERERS,
  actions: new Proxy({}, {get: () => noop}), strike: null};
const page = () => renderWithQuery(<InsightScreenView symbol="NIFTY" symbols={['NIFTY', 'BANKNIFTY']} pair="NIFTY_BANKNIFTY" q="q1" strike={null}
  now={F.NOW} actions={ctx.actions} renderers={FIXTURE_RENDERERS} staleAfter={180} ui={UI} data={SCREEN_DATA} placed drawPending />);
const headCells = h => [...h.slice(h.indexOf('<thead'), h.indexOf('</thead>')).matchAll(/<th[^>]*>([\s\S]*?)<\/th>/g)].map(m => text(m[1]));

describe('charts: one chart area with a picker, never stacked', () => {
  it('one full-width row holds every chart behind a picker; only the picked chart is drawn', () => {
    const rows = chartRows(ctx, null);
    expect(rows).toHaveLength(1);
    expect(rows[0].id).toBe(CHART_AREA);
    expect(LAYOUT.grid.fullRow).toContain(CHART_AREA);
    const html = renderWithQuery(<>{rows[0].body}</>);
    expect([...html.matchAll(/data-chart-pick="(\w+)"/g)].map(m => m[1])).toEqual(CHARTS.map(c => c.id));
    expect(html).toMatch(/data-chart-pick="oi"[^>]*aria-pressed="true"|aria-pressed="true"[^>]*data-chart-pick="oi"/);
    expect([...html.matchAll(/data-chart-row="(\w+)"/g)].map(m => m[1])).toEqual([...DEFAULT_CHARTS]);
  });

  it('the viewer picks one or several; the last picked chart stays; a strike chart button picks the option chart', () => {
    expect(toggleChart(['oi'], 'optionChart')).toEqual(['oi', 'optionChart']);
    expect(toggleChart(['oi', 'optionChart'], 'oi')).toEqual(['optionChart']);
    expect(toggleChart(['optionChart'], 'optionChart')).toEqual(['optionChart']);
    expect(toggleChart(['oi', 'optionChart'], 'optionChart', {only: true})).toEqual(['oi', 'optionChart']);
    const both = renderWithQuery(<>{chartRows(ctx, null, ['oi', 'optionChart'])[0].body}</>);
    expect([...both.matchAll(/data-chart-row="(\w+)"/g)].map(m => m[1])).toEqual(['oi', 'optionChart']);
  });

  it('the page draws the chart area once, before the Option tables section', () => {
    const html = page();
    expect(html.split(`data-card="${CHART_AREA}"`)).toHaveLength(2);
    expect(html).not.toContain('data-card="positions-chart"');
    expect(html.indexOf(`data-card="${CHART_AREA}"`)).toBeLessThan(html.indexOf('data-testid="option-tables-section"'));
  });
});

describe('tables: ATM ± 2 by default, grouped columns, half width when the content fits', () => {
  const chain = () => { const h = page(); const at = h.indexOf('data-big-table="chain"'); return h.slice(at, h.indexOf('data-big-table="matrix"')); };

  it('the chain opens on ATM ± 2 strikes (five rows around the ATM strike) with the wider choices offered', () => {
    const h = chain();
    const strikes = [...h.matchAll(/data-strike="(\d+)"/g)].map(m => Number(m[1]));
    expect(DEFAULT_STRIKE_WINDOW).toBe(2);
    expect(strikes).toEqual([24900, 24950, 25000, 25050, 25100]);
    const picker = h.slice(h.indexOf('aria-label="Strikes"'));
    expect(text(picker.slice(0, picker.indexOf('</div>')))).toMatch(/ATM ± 2 ± 5 ± 10 All/);
    expect(picker).toMatch(/aria-pressed="true"[^>]*>ATM ± 2</);
  });

  it('calls | strike | puts with one column group at a time, the calls mirrored, the header in a sticky thead', () => {
    const h = chain();
    expect(h).toContain('data-column-group="prices"');
    const cols = headCells(h);
    expect(cols.slice(0, 3)).toEqual(['Calls (CE)', 'Strike', 'Puts (PE)']);
    expect(cols.slice(3)).toEqual(['Model IV', 'Change %', 'Price', 'Strike', 'Price', 'Change %', 'Model IV']);
    const c = F.CHAIN, rows = c.strikes.slice(2, 7), sigs = atmSignalIndex(null, 'NIFTY');
    const oi = renderWithQuery(<GroupedChainTable c={c} rows={rows} group="oi" sigs={sigs} inCorr={() => false} />);
    expect(headCells(oi).slice(3)).toEqual(['OI change %', 'OI change', 'OI', 'Strike', 'OI', 'OI change', 'OI change %']);
    const flow = renderWithQuery(<GroupedChainTable c={c} rows={rows} group="flow" sigs={sigs} inCorr={() => false} />);
    expect(headCells(flow).slice(3)).toEqual(['Build-up', 'Volume', 'Strike · pattern', 'Volume', 'Build-up']);
    expect(COLUMN_GROUPS.map(g => g.label)).toEqual(['Prices', 'Positions (OI)', 'Flow']);
  });

  it('half or full width by content: the chain and the agreement table side by side, the text-heavy matrix full', () => {
    expect(packSpans(BIG_TABLES.map(t => t.shape))).toEqual(['half', 'full', 'half']);
    expect(packSpans([{cols: HALF_FIT.cols}, {cols: HALF_FIT.cols + 1}])).toEqual(['full', 'full']);   // a lone half takes the row
    expect(packSpans([{cols: 3}, {cols: 3, wide: true}, {cols: 4}])).toEqual(['half', 'full', 'half']);
    expect(packSpans(CHARTS)).toEqual(['full', 'full']);   // the option chart needs the room
    const h = page();
    const spans = Object.fromEntries([...h.matchAll(/data-big-table="(\w+)" data-span="(\w+)"/g)].map(m => [m[1], m[2]]));
    expect(spans).toEqual({chain: 'half', matrix: 'full', confluence: 'half'});
  });
});

describe('the chain table: widening the strikes and switching the columns', () => {
  let createRoot;
  beforeAll(async () => {
    installMiniDom();
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    ({createRoot} = await import('react-dom/client'));
  });
  afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; });
  const reactProps = el => el[Object.keys(el).find(k => k.startsWith('__reactProps$'))];
  const press = (box, group, label) => {
    const b = box.querySelector(`[aria-label="${group}"]`).querySelectorAll('[aria-pressed]').find(x => x.textContent === label);
    act(() => reactProps(b).onClick());
  };

  it('± 5 and All widen the rows; Flow swaps the columns', () => {
    const box = document.createElement('div');
    const root = createRoot(box);
    act(() => root.render(<ChainView symbols={['NIFTY']} active="NIFTY" setActive={noop} chain={F.q(F.CHAIN)} atm={F.q(F.ATM)} session={F.OPEN} now={F.NOW} compact />));
    expect(box.querySelectorAll('[data-strike]').length).toBe(5);
    press(box, 'Strikes', '± 5');
    expect(box.querySelectorAll('[data-strike]').length).toBe(F.CHAIN.strikes.length);
    press(box, 'Strikes', 'All');
    expect(box.querySelectorAll('[data-strike]').length).toBe(F.CHAIN.strikes.length);
    press(box, 'Columns', 'Flow');
    expect(box.querySelector('[data-column-group]').getAttribute('data-column-group')).toBe('flow');
    act(() => root.unmount());
  });
});
