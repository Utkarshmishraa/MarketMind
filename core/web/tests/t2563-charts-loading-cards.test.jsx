// T-2563 (owner 31 Oct; the 1 Nov attempt was reverted at CLS 0.025): while a chart's first candles are read, the context
// cards are not a blank column. From 1181 px the cards are laid out hidden until the candles land (T-1648, so they appear
// settled); over that reserved column the page now draws the cards' titles with loading lines, removed (never moved) when
// the candles land. Below 1181 px the cards themselves say loading, never "No closed candles yet" / "No levels drawn" /
// "No idea" while their reads are pending. Fails on the old code: no loading view and the cards said "none".
import {describe, expect, it} from 'vitest';
import {renderWithQuery as render} from './support/render-query';
import {ChartsView} from '../components/chart/ChartsView.jsx';
import {chartNow, deriveChart} from '../components/chart/derive.js';
import {resolveView} from '../components/chart/model.js';
import {railSections} from '../components/chart/rail-model.js';
import {CHART_INDICATORS_DEFAULT} from '../components/chart/catalogue.js';
import {LEVEL_GROUPS_DEFAULT} from '../lib/chart-history.js';
import {configContext} from './support/config-context.js';

const NOW = Date.parse('2026-10-08T11:41:58+05:30');
const {schedule, calendar, staleSeconds} = configContext();
const config = {schedule, calendar, staleSeconds, rules: {}};
const noop = () => {};
const view = resolveView({kind: 'index', symbol: 'NIFTY'}, []);
const page = (d, extra = {}) => render(<ChartsView d={d} view={view} sections={railSections({positions: []})} selectedKey="" range="1D" timeframe="5minute" basis="premium"
  indOn={CHART_INDICATORS_DEFAULT} groupsOn={{...LEVEL_GROUPS_DEFAULT}} loading={false} note="" readout="" showTable={false} symbolIdeas={[]} stockValue=""
  onSelect={noop} onStockChange={noop} onStockSubmit={noop} onBasis={noop} onRange={noop} onTimeframe={noop} onRefresh={noop} onFocusLevel={noop}
  onToggleTable={noop} onToggle={noop} chartSlot={<div />} nowMs={NOW} staleSeconds={60} {...extra} />);
const section = (html, testid) => html.split(`data-testid="${testid}"`)[1]?.split('</section>')[0] || '';

describe('T-2563 Charts context cards during the first candle read', () => {
  // the page's own path: deriveChart, then chartNow with the history not loaded yet (the loading line)
  const pending = chartNow(deriveChart({payload: null, timeframe: '5minute', nowSec: Math.floor(NOW / 1000), config, view, groupsOn: {...LEVEL_GROUPS_DEFAULT}}),
    {nowSec: Math.floor(NOW / 1000), config, view, loaded: false});

  it('draws the cards\' titles with loading lines over the reserved column, and the cards say loading, not none', () => {
    expect(pending.empty?.kind).toBe('loading');
    const html = page(pending, {symbolIdeasLoading: true});
    const overlay = html.split('data-testid="live-chart-context-loading"')[1]?.split('</aside>')[0] || '';
    expect(overlay).toContain('role="status"');
    for (const title of ['Levels', 'High-low', 'Ideas on this chart']) expect(overlay).toContain(title);
    expect(section(html, 'live-chart-session-facts')).toContain('data-ui="loading"');
    expect(section(html, 'live-chart-session-facts')).not.toContain('No closed candle yet');
    expect(section(html, 'live-chart-ideas')).toContain('data-ui="loading"');
    expect(section(html, 'live-chart-ideas')).not.toContain('No idea on this chart');
  });

  it('once the candles and ideas are read the loading view is gone and the cards say what they hold', () => {
    const settled = deriveChart({payload: {symbol: 'NIFTY', candles: [], source: 'kite', levels: {}, is_index: true}, timeframe: '5minute',
      nowSec: Math.floor(NOW / 1000), config, view, groupsOn: {...LEVEL_GROUPS_DEFAULT}});
    const html = page(settled, {symbolIdeasLoading: false});
    expect(html).not.toContain('live-chart-context-loading');
    expect(section(html, 'live-chart-ideas')).toContain('No idea on this chart');
  });
});
