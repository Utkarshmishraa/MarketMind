// T-4025 (owner 17 Nov 2026 14:01, in session): the Charts page's NIFTY 1-minute chart drew no candle of today, a grey
// block of frozen bars and a flat RSI, "last candle 15:29 · 22 h 32 min ago" top right and "NIFTY 50 · ₹" as its title. The
// read had answered with the previous session only (the broker's stream tail missed for a moment: the broker fix is its
// own test), and the page drew it as if it were today's with no word. Fails on the old code: no "Today's candles not read"
// line, and the single index pane said "₹". SIMULATED candles, fixed clock (Tue 17 Nov 2026 14:01:30 IST).
import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {ChartsView} from '../components/chart/ChartsView.jsx';
import {deriveChart} from '../components/chart/derive.js';
import {resolveView} from '../components/chart/model.js';
import {railSections} from '../components/chart/rail-model.js';
import {CHART_INDICATORS_DEFAULT} from '../components/chart/catalogue.js';
import {LEVEL_GROUPS_DEFAULT} from '../lib/chart-history.js';
import {behindToday} from '../lib/market-day.js';
import {phaseAt} from '../lib/session-phase.js';
import {configContext} from './support/config-context.js';

vi.mock('../components/chart/quick-view-context', async (orig) => ({...(await orig()), useContractQuickView: () => ({open() {}, staleSeconds: 60, closed: false})}));

const NOW = Date.parse('2026-11-17T14:01:30+05:30');
const {schedule, calendar, staleSeconds} = configContext();
const config = {schedule, calendar, staleSeconds, rules: {}};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ');

/** One session's 1-minute bars from 09:15 to `until` (HH:MM, inclusive); frozen (one price) from 15:15, as NIFTY's index. */
function minutes(day, until, base) {
  const out = [];
  for (let t = Date.parse(`${day}T09:15:00+05:30`) / 1000; t <= Date.parse(`${day}T${until}:00+05:30`) / 1000; t += 60) {
    const frozen = t >= Date.parse(`${day}T15:15:00+05:30`) / 1000;
    const p = frozen ? base : base + ((out.length * 7) % 40);
    out.push({time: t, open: p, high: frozen ? p : p + 3, low: frozen ? p : p - 3, close: frozen ? p : p + 1, volume: 0});
  }
  return out;
}
const view = resolveView({kind: 'index', symbol: 'NIFTY'}, []);
const derive = candles => deriveChart({payload: {symbol: 'NIFTY', candles, source: 'cache', levels: {}, is_index: true, tail_pending: true},
  timeframe: 'minute', nowSec: Math.floor(NOW / 1000), config, view, groupsOn: {...LEVEL_GROUPS_DEFAULT}});
const noop = () => {};
const render = (d, behind) => {
  const client = new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}});
  try {
    return renderToStaticMarkup(<QueryClientProvider client={client}><ChartsView d={d} view={view} sections={railSections({positions: []})} selectedKey="" range="1D"
      timeframe="minute" indOn={{...CHART_INDICATORS_DEFAULT, rsi14: true}} groupsOn={{...LEVEL_GROUPS_DEFAULT}} loading={false} note="" readout="" showTable={false}
      symbolIdeas={[]} stockValue="" onSelect={noop} onStockChange={noop} onStockSubmit={noop} onRange={noop} onTimeframe={noop} onRefresh={noop} onFocusLevel={noop}
      onToggleTable={noop} onToggle={noop} chartSlot={<div />} nowMs={NOW} staleSeconds={60} behind={behind} /></QueryClientProvider>);
  } finally { client.clear(); }
};

afterEach(() => vi.restoreAllMocks());

describe('T-4025 a chart in session that holds only an earlier session says so', () => {
  it('the owner’s picture: yesterday up to 15:28 at 14:01 -> one plain line on the chart with where it ends', () => {
    vi.spyOn(Date, 'now').mockReturnValue(NOW);
    const d = derive(minutes('2026-11-16', '15:28', 25200));
    expect(d.closed.at(-1).time).toBe(Date.parse('2026-11-16T15:28:00+05:30') / 1000);
    expect(d.behind).toBe('Mon 16 Nov 15:29');
    const html = render(d, {reason: '', detail: ''});
    const line = text(html.split('data-testid="live-chart-behind"')[1].split('</p>')[0]);
    expect(line).toContain("Today's candles not read: only earlier sessions came back. Showing up to Mon 16 Nov 15:29.");
    expect(html).toMatch(/data-testid="live-chart-behind"[^>]*role="alert"|role="alert"[^>]*data-testid="live-chart-behind"/);
    // a failed refresh names itself; the raw error stays in the tooltip
    const failed = render(d, {reason: 'the last read failed', detail: 'HTTP 502'});
    expect(text(failed)).toContain("Today's candles not read: the last read failed. Showing up to Mon 16 Nov 15:29.");
    expect(failed).toContain('title="HTTP 502"');
  });

  it('the single NIFTY 50 pane is in index points, never ₹', () => {
    vi.spyOn(Date, 'now').mockReturnValue(NOW);
    const html = render(derive(minutes('2026-11-17', '14:00', 25400)), {reason: '', detail: ''});
    expect(text(html.split('data-testid="paired-chart-unit"')[1].split('</span>')[0])).toContain('index points');
    expect(html).not.toContain('live-chart-behind');   // today's candles: no line
  });

  it('bars without a price are never drawn nor fed to the indicators', () => {
    vi.spyOn(Date, 'now').mockReturnValue(NOW);
    const bars = minutes('2026-11-17', '14:00', 25400);
    const holes = bars.map((c, i) => (i % 50 === 7 ? {time: c.time, open: null, high: null, low: null, close: null, volume: 0} : c));
    const d = derive(holes);
    expect(d.closed.every(c => [c.open, c.high, c.low, c.close].every(Number.isFinite))).toBe(true);
    expect(d.indicators.rsi14).toHaveLength(d.closed.length);
    expect(d.behind).toBe('');
  });

  it('behindToday follows the session owner: nothing before the first bar of today closed, nothing off a session day', () => {
    const at = iso => phaseAt(config, Date.parse(iso));
    const y = {time: Date.parse('2026-11-16T15:28:00+05:30') / 1000};
    expect(behindToday(y, at('2026-11-17T09:00:00+05:30'), 60)).toBe('');     // pre-open
    expect(behindToday(y, at('2026-11-17T09:15:30+05:30'), 60)).toBe('');     // the first minute still forming
    expect(behindToday(y, at('2026-11-17T09:17:00+05:30'), 60)).toBe('Mon 16 Nov 15:29');
    expect(behindToday(y, at('2026-11-17T09:17:00+05:30'), null)).toBe('Mon 16 Nov');   // day candles: the day only
    expect(behindToday({time: Date.parse('2026-11-20T15:28:00+05:30') / 1000}, at('2026-11-21T11:00:00+05:30'), 60)).toBe('');   // a Saturday
  });
});
