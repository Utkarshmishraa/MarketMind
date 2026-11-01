// T-2563 (owner 31 Oct): while the Charts page reads a chart's first candles and the Desk's ideas, every context card
// (Trade levels, Chart high-low, Past ideas on this symbol) shows its title and the shared loading skeleton, never a
// blank box or an empty answer. Trade levels said "No levels drawn", Chart high-low "No closed candles yet" and Past ideas
// "No MarketMind idea" while their reads were pending. (The column itself stays laid out hidden during a chart's first
// candle read, T-1648: shown, its cards moved when the candles landed, t1394-charts CLS 0.08.) Fails on the old code: no
// status in those cards. Pending fixture, fixed clock, first render.
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {LiveChartView} from '../components/chart/LiveChartView.jsx';
import {chartNow, deriveChart} from '../components/chart/derive.js';
import {railModel, resolveView} from '../components/chart/model.js';
import {LEVEL_GROUPS_DEFAULT} from '../lib/chart-history.js';
import {CHART_INDICATORS_DEFAULT} from '../components/chart/catalogue.js';
import {configContext} from './support/config-context.js';

const {schedule, calendar, staleSeconds} = configContext();
const config = {schedule, calendar, staleSeconds, rules: {}};
const NOW = Math.floor(Date.parse('2026-10-08T11:47:00+05:30') / 1000);
const noop = () => {};

function pendingChart(extra = {}) {
  const view = resolveView({kind: 'index', symbol: 'NIFTY'}, []);
  const d = chartNow(deriveChart({payload: null, timeframe: '5minute', nowSec: NOW, config, view, groupsOn: LEVEL_GROUPS_DEFAULT}),
    {nowSec: NOW, config, view, loaded: false});
  return renderWithQuery(<LiveChartView d={d} view={view} sections={railModel({})} selectedKey="" range="1D" timeframe="5minute" basis="premium"
    indOn={CHART_INDICATORS_DEFAULT} groupsOn={LEVEL_GROUPS_DEFAULT} loading note="" readout="" showTable={false} symbolIdeas={[]} symbolIdeasLoading
    stockValue="" onSelect={noop} onStockChange={noop} onStockSubmit={noop} onBasis={noop} onRange={noop} onTimeframe={noop} onRefresh={noop}
    onFocusLevel={noop} onToggleTable={noop} onToggle={noop} chartSlot={<div />} {...extra} />);
}
/** The context card whose heading has `id` (LiveChartView's aria-labelledby ids). */
const card = (html, id) => html.split('<section').find(part => part.includes(`aria-labelledby="${id}"`)) || '';

describe('T-2563 Charts context cards while their reads are pending', () => {
  it('Trade levels, Chart high-low and Past ideas each show the title and a loading state, not an empty answer', () => {
    const html = pendingChart();
    expect(html).toContain('data-first-load="single"');   // the chart's first candles are being read
    for (const [id, title, empty] of [['live-chart-lv', 'Trade levels', 'No levels drawn'], ['live-chart-sess', 'Chart high-low', 'No closed candles yet'],
      ['live-chart-ideas', 'Past ideas on this symbol', 'No MarketMind idea']]) {
      const part = card(html, id);
      expect(part, title).toContain(title);
      expect(part, `${title}: loading`).toMatch(/data-ui="loading"[^>]*>|role="status"[^>]*aria-busy="true"/);
      expect(part, `${title}: no empty answer while pending`).not.toContain(empty);
    }
  });

  it('the ideas read answered with none: Past ideas says so (the skeleton was only for the pending read)', () => {
    const part = card(pendingChart({symbolIdeasLoading: false}), 'live-chart-ideas');
    expect(part).toContain('No MarketMind idea on this symbol today.');
    expect(part).not.toContain('data-ui="loading"');
  });
});
