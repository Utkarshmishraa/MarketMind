import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import {renderWithQuery as renderToStaticMarkup} from './support/render-query';
import ChartSwitch from '../components/chart/ChartSwitch.jsx';
import { liveBucketTime, liveIntervalSeconds, nextLiveCandle } from '../components/chart/live-candle.js';
import { LiveChartView } from '../components/chart/LiveChartView.jsx';
import { ChartZoom } from '../components/chart/ChartZoom.jsx';
import { deriveChart } from '../components/chart/derive.js';
import { drawnLines, SHOW_DEFAULT } from '../components/chart/display.js';
import { computeIndicators, ema } from '../components/chart/indicators.js';
import {
  ageState, chartAriaLabel, defaultSelection, emptyState, fillMarkers, fillsForTrade, historyQuery, historyRequest, inFreeze, indexPicks, isKiteReason, railModel, resolveView, timeframeButtons, tradeLines,
} from '../components/chart/model.js';
import { stepCrosshairIndex } from '../lib/chart-interaction.js';
import { pairForTrade, resolvePair } from '../components/chart/pairing.js';
import { LEVEL_GROUPS_DEFAULT, ideaLevelsFor } from '../lib/chart-history.js';
import { CHART_INDICATORS_DEFAULT } from '../components/chart/catalogue.js';
import { themeTokens } from '../lib/chart-palette.js';
import { configContext } from './support/config-context.js';
import { LAYOUT } from '../lib/ui-layout.js';

// T-398 Live chart. Config is the Orchestrator's config/context answer over MIA's REAL files (session_schedule.yaml,
// market_calendar.json, ideas.yaml; T-1208), so a
// schedule change moves these tests with it. Every candle, position, fill and idea below is SIMULATED.
const here = path.dirname(fileURLToPath(import.meta.url));
const { schedule, calendar, staleSeconds } = configContext();
const config = { schedule, calendar, staleSeconds, rules: {} };
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const D = '2026-10-08';   // Thursday, a trading day in the CAS era
const sec = (hms, day = D) => Math.floor(Date.parse(`${day}T${hms}+05:30`) / 1000);
const iso = (hms, day = D) => new Date(sec(hms, day) * 1000).toISOString();
/** 5-minute candles from 09:15 up to (not including) `untilHms`, closes rising by 1 from `base`. */
function candles5m(untilHms, { base = 100, volume = 1000, day = D } = {}) {
  const out = [];
  for (let t = sec('09:15:00', day), i = 0; t < sec(untilHms, day); t += 300, i += 1) {
    const c = base + i;
    out.push({ time: t, open: c - 0.5, high: c + 1, low: c - 1, close: c, volume });
  }
  return out;
}
const payloadOf = (cs, extra = {}) => ({ symbol: 'X', candles: cs, source: 'kite+cache', levels: {}, is_index: false, ...extra });
const groupsOn = { ...LEVEL_GROUPS_DEFAULT, mine: true };

// SIMULATED Tracker legs (the /api/trades/personal/positions?status=all item shape) and Kite fills (trade journal).
const OPT = {
  id: 'P1', tradingsymbol: 'NIFTY26O1325200CE', display_name: 'NIFTY 13th w OCT 25200 CE', underlying: 'NIFTY', kind: 'OPTION', option_type: 'CE',
  expiry: '2026-10-13', exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 130, status: 'OPEN', avg_price: 118.6, avg_basis: 'FILLS_FIFO_V1',
  anchor_entry: 118.2, opened_at: iso('11:12:04'), opened_at_basis: 'FIRST_FILL', pnl: 1690, ltp: 131.6,
  levels: { status: 'AVAILABLE', stop: 108, current_stop: 112, targets: [131.6, 140], underlying_invalidation: 25110 },
  // T-1529: the Tracker's one level block, as every leg carries it (personal_rules.level_sources)
  level_sources: { mia: { source: 'MIA_RULE', status: 'AVAILABLE', initial_stop: 108, stop: 112, trailed: true, targets: [131.6, 140] },
    yours: { source: 'BROKER_GTT', gtt_stop: null, gtt_target: null, own_stop: null } },
};
const CLOSED_EQ = { id: 'P0', tradingsymbol: 'RELIANCE', kind: 'EQUITY', exchange: 'NSE', product: 'MIS', side: 'BUY', quantity: 10, status: 'CLOSED',
  opened_at: iso('09:40:00'), closed_at: iso('10:30:00'), realised: -120, entry_price: 1400, exit_price: 1388, anchor_entry: 1400, levels: {} };
const JOURNAL = {
  status: 'AVAILABLE', as_of: iso('11:44:30'), items: [
    { trade_id: 't1', order_id: 'o1', symbol: 'NIFTY26O1325200CE', exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 40, price: 118.2, at: iso('11:12:04') },
    { trade_id: 't2', order_id: 'o1', symbol: 'NIFTY26O1325200CE', exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 25, price: 118.25, at: iso('11:12:06') },
    { trade_id: 't3', order_id: 'o2', symbol: 'NIFTY26O1325200CE', exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 130, price: 119.0, at: iso('11:31:40') },
    { trade_id: 't4', order_id: 'o3', symbol: 'NIFTY26O1325200CE', exchange: 'NFO', product: 'MIS', side: 'SELL', quantity: 65, price: 125.4, at: iso('11:40:10') },
    { trade_id: 'x1', order_id: 'o9', symbol: 'BANKNIFTY26O1356500PE', exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 30, price: 210, at: iso('10:00:00') },
  ],
};

describe('the chart route always renders the current chart v2', () => {
  it('ignores retired v1 query links and renders the current chart', () => {
    const html = renderToStaticMarkup(<ChartSwitch query="v1" config={config} />);
    expect(html).toMatch(/data-testid="chart"/);
    expect(html).not.toMatch(/data-testid="chart-v1"/);
    expect(text(html)).toMatch(/Research and monitoring only; not a buy or sell signal/);
    expect(text(html)).not.toMatch(/buy signal|sell signal(?!\.)/i);
    expect(html).not.toContain('Back to the current chart');
  });
});

// T-1510: the rail is the Desk's lanes (t1510-desk-list.test.js proves they are the Desk's); T-2196 (owner 29 Oct: "My
// trades comes at the bottom — it should be on top"): My trades leads. T-2340: the indices and the search are in the pick
// bar above the charts, not in the rail
describe('the rail: My trades first, then the rest of the Desk list; the indices in the pick bar', () => {
  it('renders My trades on top, then the other Desk lanes; the pick bar has Fin NIFTY and Midcap NIFTY; opens on your newest open trade', () => {
    const desk = [{ id: 'desk-active', lane: 'active', title: 'My trades', open: true, items: [{ key: 'trade:P1', kind: 'trade', id: 'P1', label: 'NIFTY 13th w OCT 25200 CE' }] },
      { id: 'desk-done', lane: 'done', title: 'Done today', open: false, empty: 'No idea has ended today.', items: [] }];
    const secs = railModel({ desk });
    expect(secs.map(s => s.id)).toEqual(['desk-active', 'desk-done']);   // T-2340 old code: desk-active, indices, ...
    expect(indexPicks().map(i => i.symbol)).toEqual(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY']);
    const view = resolveView({ kind: 'trade', id: 'P1' }, [OPT]);
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00')), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
    const markup = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, { sections: secs, indices: indexPicks() })} />);
    expect(markup).toMatch(/data-testid="chart-pick-bar"[\s\S]*data-rail="indices"[\s\S]*Fin NIFTY[\s\S]*Midcap NIFTY[\s\S]*role="search"/);
    expect(markup).toMatch(/<section[^>]*data-rail="desk-active"[^>]*data-open="true"/);
    expect(markup).not.toMatch(/<section[^>]*data-rail="desk-done"[^>]*data-open="true"/);   // a footer lane starts folded, as on the Desk
    const rail = markup.slice(markup.indexOf('aria-label="Symbols"'));
    // Part 9: a folded lane (Done today) shows its head and count only (the one left menu's fold); its rows open with it
    expect(text(rail)).toMatch(/My trades 1 NIFTY 13th w OCT 25200 CE.*Add current chart to manual watch.*Done today 0/);
    expect(text(rail)).not.toContain('No idea has ended today');
    expect(rail).not.toMatch(/Search stocks|data-rail="indices"/);
    // until the Desk list answers, the top lane says it is reading (never "No open trades.")
    const reading = text(renderToStaticMarkup(<LiveChartView {...viewProps(d, view, { sections: railModel({ desk: [{ ...desk[0], items: [] }, desk[1]] }), listLoading: true })} />));
    expect(reading).toMatch(/My trades.*Reading your trades….*Loading the Desk list…/);
    expect(reading).not.toMatch(/Done today/);
    expect(defaultSelection([CLOSED_EQ, OPT, { ...OPT, id: 'P2', opened_at: iso('10:00:00') }])).toEqual({ kind: 'trade', id: 'P1' });
    expect(defaultSelection([CLOSED_EQ])).toEqual({ kind: 'index', symbol: 'NIFTY' });
  });
});

// T-1919 / T-2307 (moved from the Playwright spec t1919-chart-stock-search.spec.ts): the search in the pick bar above the
// charts filters the existing read-only ticker universe (stockChoices: tests/chart-stock-search.test.js) and a pick opens
// that stock and closes the list. SIMULATED universe.
describe('T-1919 Charts stock search in the pick bar', () => {
  const UNIVERSE = [{ symbol: 'RELIANCE', companyName: 'Reliance Industries' }, { symbol: 'TCS', companyName: 'Tata Consultancy Services' },
    { symbol: 'INFY', companyName: 'Infosys' }];
  const view = resolveView({ kind: 'index', symbol: 'NIFTY' }, []);
  const d = deriveChart({ payload: payloadOf(candles5m('11:45:00')), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
  const bar = stockValue => {
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, { stockValue, stockChoices: UNIVERSE, indices: indexPicks() })} />);
    return html.slice(html.indexOf('data-testid="chart-pick-bar"'), html.indexOf('</form>', html.indexOf('data-testid="chart-pick-bar"')));
  };
  it('the search is in the pick bar above the charts; with no text no list is open', () => {
    const empty = bar('');
    expect(empty).toMatch(/type="search"[^>]*aria-label="Search stocks or options"/);
    expect(empty).not.toContain('data-testid="chart-stock-results"');
  });
  it('"t" lists Tata Consultancy Services; "tata" narrows to the one TCS button', () => {
    expect(text(bar('t'))).toContain('Tata Consultancy Services');
    const list = bar('tata');
    const ul = list.slice(list.indexOf('aria-label="Available stocks"'));
    expect(ul.match(/<button/g)).toHaveLength(1);
    expect(text(ul)).toContain('TCS');
    expect(text(ul)).not.toContain('INFY');
  });
  it('a pick opens that stock and empties the search (the list closes); the universe is a read-only GET', () => {
    const chart = readFileSync(path.join(here, '../components/chart/LiveChart.jsx'), 'utf8');
    expect(chart).toMatch(/onStockPick=\{sym => \{ setStock\(''\); setSelection\(\{kind: 'stock', symbol: sym\}\); \}\}/);
    expect(chart).toMatch(/stockChoices=\{tickerUniverse\.data\?\.items \|\| \[\]\}/);
    expect(chart).toMatch(/useDataset\('tickerUniverse'\)/);
  });
});

describe('T-610 idea visibility menu', () => {
  it('does not let the retired Levels-card preference hide ideas behind an on menu toggle', () => {
    const view = resolveView({kind: 'index', symbol: 'NIFTY'}, []);
    const idea = {id: 'I1', status: 'ACTIVE', kind: 'EQUITY', symbol: 'NIFTY', side: 'BUY', entry: 100, stop: 95, targets: [110]};
    const d = deriveChart({payload: payloadOf(candles5m('11:45:00')), timeframe: '5minute', nowSec: sec('11:47:00'), config, view,
      ideas: [idea], groupsOn: {...groupsOn, idea: false}});
    expect(d.lines.filter(l => l.group === 'idea').map(l => l.title)).toEqual(['BUY ENTRY 100', 'STOP 95', 'T1 110']);
    expect(drawnLines(d.lines, {...SHOW_DEFAULT, ideas: false}).some(l => l.group === 'idea')).toBe(false);
  });
});

describe('Kite WebSocket chart bars', () => {
  it('rolls live ticks into a forming candle while leaving closed history untouched', () => {
    const session = { schedule: { date: D, state: 'OPEN', verified: true, segments: { CM_CAS: { continuous: ['09:15', '15:15'] } } } };   // SIMULATED
    const first = nextLiveCandle(null, { at: sec('11:42:05'), ltp: 25100 }, liveIntervalSeconds('5minute'), candles5m('11:40:00'), session);
    const next = nextLiveCandle(first, { at: sec('11:44:10'), ltp: 25112 }, liveIntervalSeconds('5minute'), candles5m('11:40:00'), session);
    expect(first).toEqual({ time: sec('11:40:00'), open: 25100, high: 25100, low: 25100, close: 25100 });
    expect(next).toEqual({ ...first, high: 25112, close: 25112 });
    expect(nextLiveCandle(next, { at: sec('11:39:50'), ltp: 25000 }, 300, candles5m('11:40:00'), session)).toEqual(next);
    expect(liveBucketTime(sec('10:10:00'), 3600, session)).toBe(sec('09:15:00'));
    expect(liveBucketTime(sec('10:20:00'), 3600, session)).toBe(sec('10:15:00'));
    expect(liveBucketTime(sec('10:45:00'), 3600, session)).toBe(sec('10:15:00'));
  });
});

function viewProps(d, view, extra = {}) {
  const noop = () => {};
  return { d, view, sections: railModel({}), selectedKey: '', range: '1D', timeframe: '5minute', basis: view.basis === 'underlying' ? 'underlying' : 'premium',
    indOn: CHART_INDICATORS_DEFAULT, groupsOn, loading: false, note: '', readout: '', showTable: false, symbolIdeas: [], stockValue: '',
    onSelect: noop, onStockChange: noop, onStockSubmit: noop, onBasis: noop, onRange: noop, onTimeframe: noop, onRefresh: noop, onFocusLevel: noop,
    onToggleTable: noop, onToggle: noop, chartSlot: <div />, ...extra };
}

describe('owner 6 Nov: zoom buttons, the trend line in words, no "invalidation" on the page', () => {
  const view = resolveView({ kind: 'index', symbol: 'NIFTY' }, []);
  const d = deriveChart({ payload: payloadOf(candles5m('11:45:00'), { is_index: true }), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
  const idea = { id: 7, symbol: 'NIFTY', kind: 'OPTION', status: 'ACTIVE', underlying_invalidation: 24514.2, contract: { display_name: 'NIFTY 17th w NOV 24500 CE' } };
  it('one zoom in / zoom out / fit set on the chart; the fit button says it goes back to the default view', () => {
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, { chartSlot: <div><ChartZoom onZoom={() => {}} /></div> })} />);
    for (const id of ['live-chart-zoom-in', 'live-chart-zoom-out', 'live-chart-zoom-fit']) expect(html.split(`data-testid="${id}"`)).toHaveLength(2);   // old code: none
    expect(html).toContain('aria-label="Back to the default view"');
  });
  it('the reason shows under the chart when there is no current line, and goes when trend lines are off', () => {
    const none = { ...d, trend: { lines: [], reason: 'No current trend line yet: test.', notes: [] } };
    expect(renderToStaticMarkup(<LiveChartView {...viewProps(none, view)} />)).toMatch(/data-testid="live-chart-trend-note"[^>]*>.*No current trend line yet/);
    expect(renderToStaticMarkup(<LiveChartView {...viewProps(none, view, { groupsOn: { ...groupsOn, trend: false } })} />)).not.toContain('live-chart-trend-note');
  });
  it('Past ideas and the Trade levels list use plain words and name the contract', () => {
    const lines = ideaLevelsFor('NIFTY', [idea]);
    const html = renderToStaticMarkup(<LiveChartView {...viewProps({ ...d, lines }, view, { symbolIdeas: [idea], shownLines: lines })} />);
    expect(text(html)).toContain('stop on the underlying 24,514.20 · NIFTY 17th w NOV 24500 CE');
    expect(text(html)).toContain('Idea stop 24,514.2 · NIFTY 17th w NOV 24500 CE');
    expect(html).toContain('title="Stop on NIFTY for idea NIFTY 17th w NOV 24500 CE; not your trade"');
    expect(text(html)).not.toMatch(/invalidation/i);   // old code: 'invalidation 24,514.20 (underlying)'
  });
});

describe('indicators: no volume and no VWAP on any index series; closed candles only', () => {
  const cs = candles5m('11:45:00');
  it('index quick switches carry one plain reason and no repeated paragraph', () => {
    const view = resolveView({ kind: 'index', symbol: 'NIFTY' }, []);
    const d = deriveChart({ payload: payloadOf(cs, { is_index: true }), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view)} />);
    for (const id of ['vwap', 'volume']) {
      expect(html).toMatch(new RegExp(`data-ind="${id}"[^>]*aria-disabled="true"[^>]*title="[^"]*: indices have no traded volume"`));   // T-2340: "<label>: <reason>"
    }
    expect(html).not.toContain('data-ind-reason');
  });
  it('an index has no VWAP and no volume; a stock has session VWAP intraday and none on day candles', () => {
    const idx = deriveChart({ payload: payloadOf(cs, { is_index: true }), timeframe: '5minute', nowSec: sec('11:47:00'), config, view: resolveView({ kind: 'index', symbol: 'NIFTY' }, []), groupsOn });
    expect(idx.indicators.vwap).toBeNull();
    expect(idx.indicators.vol_sma20).toBeNull();
    expect(idx.rules.vwap.ok).toBe(false);
    expect(idx.rules.vwap.reason).toMatch(/UNAVAILABLE for an index/);
    expect(idx.rules.volume.ok).toBe(false);
    const stock = deriveChart({ payload: payloadOf(cs), timeframe: '5minute', nowSec: sec('11:47:00'), config, view: resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []), groupsOn });
    expect(stock.indicators.vwap.at(-1)).toBeGreaterThan(0);
    expect(stock.rules.volume.ok).toBe(true);
    expect(computeIndicators(cs, { index: false, intraday: false }).vwap).toBeNull();
  });
  it('the underlying of a NIFTY option is an index series too (the canvas drew volume there)', () => {
    const under = pairForTrade(OPT).underlying;
    expect(under).toMatchObject({ symbol: 'NIFTY', index: true, freezeKind: 'index' });
    const v = resolveView({ kind: 'index', symbol: under.symbol }, []);
    expect(v.chartSymbol).toBe('NIFTY');
    expect(v.indexSeries).toBe(true);
    const d = deriveChart({ payload: payloadOf(cs, { is_index: false }), timeframe: '5minute', nowSec: sec('11:47:00'), config, view: v, groupsOn });
    expect(d.indicators.vwap).toBeNull();
    expect(d.rules.volume.ok).toBe(false);
  });
  it('the historical forming candle is excluded and no indicator uses it; the legend says so', () => {
    const wild = [...cs.slice(0, -1), { ...cs.at(-1), close: 1e6, high: 1e6 }];   // 11:40 candle, forming at 11:43
    const d = deriveChart({ payload: payloadOf(wild), timeframe: '5minute', nowSec: sec('11:43:00'), config, view: resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []), groupsOn });
    expect(d.forming.time).toBe(sec('11:40:00'));
    expect(d.closed).toHaveLength(wild.length - 1);
    expect(d.indicators.count).toBe(wild.length - 1);
    const closes = wild.slice(0, -1).map(c => c.close);
    expect(d.indicators.ema9.at(-1)).toBeCloseTo(ema(closes, 9).at(-1), 8);
    expect(Math.max(...d.indicators.ema9.filter(v => v !== null))).toBeLessThan(1000);
    expect(d.legend).toMatch(/last closed 11:40 · 11:40–11:45 forming, not drawn · 29 candles · 09:15–11:40 IST/);
    const done = deriveChart({ payload: payloadOf(wild), timeframe: '5minute', nowSec: sec('11:46:00'), config, view: resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []), groupsOn });
    expect(done.forming).toBeNull();
    expect(done.closed).toHaveLength(wild.length);
  });
});

describe('the closing-auction freeze (schedule era NSE-CAS-2026-08)', () => {
  const cs = candles5m('15:25:00');
  it('shades 15:15 to now on a CAS stock and on an index; 15:15+ candles are frozen; FROZEN, not STALE', () => {
    for (const view of [resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []), resolveView({ kind: 'index', symbol: 'NIFTY' }, [])]) {
      const now = sec('15:27:30');
      const d = deriveChart({ payload: payloadOf(cs), timeframe: '5minute', nowSec: now, receivedSec: now - 400, config, view, groupsOn });
      expect(d.zones).toHaveLength(1);
      expect(d.zones[0]).toMatchObject({ start: sec('15:15:00'), end: now, endsAtNow: true, officialKnown: false, startText: '15:15', endText: '15:35' });
      expect(d.closed.filter(c => inFreeze(c, d.zones)).map(c => c.time)).toEqual([sec('15:15:00'), sec('15:20:00')]);   // 15:25 has no candle yet
      expect(d.age.tone).toBe('FROZEN');
      const html = text(renderToStaticMarkup(<LiveChartView {...viewProps(d, view)} />));
      expect(html).toMatch(/FROZEN 15:15–now \(closing auction/);
    }
  });
  it('after 15:35 marks the official close apart from the last continuous price', () => {
    const view = resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []);
    const d = deriveChart({ payload: payloadOf(candles5m('15:30:00')), timeframe: '5minute', nowSec: sec('15:41:00'), config, view, groupsOn });
    expect(d.zones[0]).toMatchObject({ officialKnown: true, end: sec('15:35:00') });
    const titles = d.lines.map(l => l.title);
    expect(titles.some(t => t.startsWith('LAST CONTINUOUS 15:15'))).toBe(true);
    expect(titles.some(t => t.startsWith('OFFICIAL CLOSE 15:35'))).toBe(true);
    expect(text(renderToStaticMarkup(<LiveChartView {...viewProps(d, view)} />))).toMatch(/official close 15:35 · last continuous 15:15/);
  });
  it('option premium keeps trading (no zone) but says the underlying cannot be checked; no zone before the CAS era', () => {
    const prem = deriveChart({ payload: payloadOf(cs), timeframe: '5minute', nowSec: sec('15:22:00'), config, view: resolveView({ kind: 'trade', id: 'P1' }, [OPT], 'premium'), groupsOn });
    expect(prem.zones).toEqual([]);
    expect(prem.underlyingNote).toBe('Underlying frozen: trigger/stop not checkable 15:15–15:35.');
    const old = '2026-07-01';
    const pre = deriveChart({ payload: payloadOf(candles5m('15:25:00', { day: old })), timeframe: '5minute', nowSec: sec('15:27:00', old), config, view: resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []), groupsOn });
    expect(pre.zones).toEqual([]);
  });
  it('the last-price age counts up and turns STALE at quote_stale_seconds (120 from ideas.yaml)', () => {
    expect(ageState(null, sec('11:02:00'), 120)).toMatchObject({tone: 'UNAVAILABLE', text: 'Last price is not available'});  // T-1869
    expect(config.staleSeconds).toBe(120);
    expect(ageState(sec('11:00:00'), sec('11:01:59'), 120).tone).toBe('LIVE');
    expect(ageState(sec('11:00:00'), sec('11:02:00'), 120)).toMatchObject({ tone: 'STALE', secs: 120 });
    expect(ageState(sec('11:00:00'), sec('11:02:00'), 120, { frozen: true }).tone).toBe('FROZEN');
  });
});

describe('timeframes: the code matrix, the disabled reason as visible text', () => {
  it('uses RANGE_TIMEFRAMES and labels 1W as built from daily', () => {
    const one = timeframeButtons('1D');
    expect(one.filter(t => t.ok).map(t => t.id)).toEqual(['minute', '5minute', '15minute', '60minute']);
    expect(one.find(t => t.id === 'week').label).toBe('1W (built from daily)');
    expect(timeframeButtons('MAX').filter(t => t.ok).map(t => t.id)).toEqual(['day', 'week']);
  });
  it('T-1510: one timeframe switch offers every timeframe (one the range cannot give switches the range, and says so); T-2340: no More menu', () => {
    const view = resolveView({ kind: 'index', symbol: 'NIFTY' }, []);
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00'), { is_index: true }), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view)} />);
    expect(html).toMatch(/<select[^>]*aria-label="Timeframe"/);
    expect(html).not.toMatch(/<option[^>]*disabled/);
    expect(html).toMatch(/<option value="week">1W<\/option>/);
    expect(html).toMatch(/data-testid="live-chart-toolbar"[\s\S]*<select[^>]*aria-label="Range"/);   // T-2340: the range is on the toolbar
    expect(html).not.toContain('live-chart-more-menu');
    for (const id of ['ind:vwap', 'ind:ema20', 'ind:volume', 'group:prev', 'show:ideas', 'show:mine']) expect(html).toMatch(new RegExp(`data-toggle="${id}"`));
    expect(html).toMatch(/data-toggle="ind:vwap"[^>]*aria-pressed="false"[^>]*aria-disabled="true"[^>]*title="VWAP: indices have no traded volume"/);
    expect(html).not.toContain('data-testid="live-chart-indicators-menu"');
    expect(html).not.toContain('data-testid="live-chart-levels-menu"');
    expect(html).not.toContain('data-testid="live-chart-overlay-menu"');
    expect(html.match(/data-ind="vwap"/g)).toHaveLength(1);   // no control offered twice
    expect(html).toContain('data-testid="live-chart-session-facts"');
    expect(html).not.toMatch(/data-testid="live-chart-status"|READ-ONLY|Kite stream ·/);   // T-1141: shown once, in the shell
    expect(text(html)).toMatch(/1D switches the range to 5D \(a 1D range is a single day candle\)\./);
    expect(text(html)).toMatch(/3m, 10m and 30m candles exist in Kite but are not offered here/);
  });
});

describe('honest empty states', () => {
  it('a holiday names the next session from market_calendar.json and never says reconnect', () => {
    const view = resolveView({ kind: 'index', symbol: 'NIFTY' }, []);
    const d = deriveChart({ payload: payloadOf([]), timeframe: '5minute', nowSec: sec('11:00:00', '2026-10-02'), config, view, groupsOn });
    expect(d.empty.kind).toBe('holiday');
    expect(d.empty.text).toBe('No candles: Fri 2 Oct is an NSE trading holiday. Next session Mon 5 Oct.');
    expect(d.empty.text).not.toMatch(/reconnect/i);
    const wk = deriveChart({ payload: payloadOf([]), timeframe: '5minute', nowSec: sec('11:00:00', '2026-10-10'), config, view, groupsOn });
    expect(wk.empty.text).toMatch(/weekend.*Next session Mon 12 Oct/);
  });
  it('"Reconnect Zerodha" only when Kite is the reason', () => {
    expect(emptyState({ error: 'Zerodha session expired. Reconnect Kite in Settings.' })).toMatchObject({ kind: 'kite', reconnect: true });
    expect(emptyState({ error: 'Zerodha is not connected. Connect Kite in Settings to load candles.' }).text).toMatch(/Reconnect Zerodha in Settings/);
    expect(isKiteReason("No Kite instrument token for 'NIFTY26O1325200CE'.")).toBe(false);
    expect(emptyState({ error: 'Zerodha rate limit hit; try again in a moment.' }).reconnect).toBe(false);
    expect(emptyState({ error: '', count: 0, phase: { id: 'SESSION' }, symbol: 'TCS' }).text).not.toMatch(/reconnect/i);
  });
});

describe("the Premium view asks the server for the contract on its own exchange (NFO/BFO token from Kite's dump)", () => {
  it("premium sends the leg's tradingsymbol and exchange; underlying, index and stock views send no exchange", () => {
    const prem = new URLSearchParams(historyQuery(resolveView({ kind: 'trade', id: 'P1' }, [OPT], 'premium'), { interval: '5minute', range: '1D' }));
    expect(Object.fromEntries(prem)).toEqual({ symbol: 'NIFTY26O1325200CE', interval: '5minute', range: '1D', exchange: 'NFO' });
    const back = new URLSearchParams(historyQuery(resolveView({ kind: 'trade', id: 'P1' }, [OPT], 'premium'), { interval: 'day', range: 'MAX', before: 1700000000, days: 30 }));
    expect(back.get('before')).toBe('1700000000');
    expect(back.get('days')).toBe('30');
    expect(back.get('exchange')).toBe('NFO');
    const und = new URLSearchParams(historyRequest(pairForTrade(OPT).underlying, { timeframe: '5minute', range: '1D' }));
    expect(und.get('symbol')).toBe('NIFTY');
    expect(und.has('exchange')).toBe(false);
    expect(new URLSearchParams(historyQuery(resolveView({ kind: 'index', symbol: 'NIFTY' }, []), { interval: '5minute', range: '1D' })).has('exchange')).toBe(false);
    const bfo = { ...OPT, id: 'P3', tradingsymbol: 'SENSEX26O1582000PE', underlying: 'SENSEX', exchange: 'BFO' };
    expect(new URLSearchParams(historyQuery(resolveView({ kind: 'trade', id: 'P3' }, [bfo]), { interval: '5minute', range: '1D' })).get('exchange')).toBe('BFO');
    const mcx = { ...OPT, id: 'P4', exchange: 'MCX' };   // the server rejects other exchanges: never sent
    expect(new URLSearchParams(historyQuery(resolveView({ kind: 'trade', id: 'P4' }, [mcx]), { interval: '5minute', range: '1D' })).has('exchange')).toBe(false);
  });
  it("an unknown or expired contract shows the server's honest reason, never Reconnect Zerodha", () => {
    const view = resolveView({ kind: 'trade', id: 'P1' }, [{ ...OPT, tradingsymbol: 'NIFTY26SEP25000CE' }], 'premium');
    const error = "No Kite instrument token for 'NIFTY26SEP25000CE': not in today's Kite NFO instrument list (expired or unknown contract; Kite serves history only for contracts that are still listed).";
    const d = deriveChart({ payload: null, timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn, error });
    expect(d.empty).toMatchObject({ kind: 'error', reconnect: false });
    expect(d.empty.text).toBe(`Chart unavailable: ${error}`);
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view)} />);
    expect(text(html)).toMatch(/Could not read this chart's candles.*Details No Kite instrument token for 'NIFTY26SEP25000CE'.*expired or unknown contract/);
    expect(html).toMatch(/role="alert"/);
    expect(text(html)).not.toMatch(/Reconnect Zerodha|Open Settings/);
    const unread = "No Kite instrument token for 'NIFTY26O1325200CE': the Kite NFO instrument list could not be read.";
    expect(emptyState({ error: unread })).toMatchObject({ kind: 'error', reconnect: false });
  });
});

describe('the Charts ideas, legs and Desk list are the shared datasets (T-586 follow-up: one read per browser)', () => {
  it('reads deskIdeas / personalPositions / monitor (its Desk view) / deskInbox and opens no event stream or poll of its own', () => {
    const src = readFileSync(new URL('../components/chart/LiveChart.jsx', import.meta.url), 'utf8');
    for (const name of ['deskIdeas', 'personalPositions', 'monitor', 'deskInbox']) expect(src).toContain(`useDataset('${name}'`);
    // the change events reach these reads through the tab's data hub (hooks/query-core useDataHubBridge), not a second stream
    expect(src).not.toMatch(/new\s+EventSource|EventSourceClass|startIdeasPoll|\/api\/trades\/personal\/positions/);
  });
});


describe('my trade lines from fills (FILLS_FIFO_V1), read-only', () => {
  it('marks every fill (partial fills and the exit) with side, quantity and Kite time; labels open average and first entry', () => {
    const fills = fillsForTrade(JOURNAL.items, OPT);
    expect(fills.map(f => f.trade_id)).toEqual(['t1', 't2', 't3', 't4']);   // the other contract is left out
    const cs = candles5m('11:50:00', { base: 115 });
    const markers = fillMarkers(fills, cs, OPT);
    // T-521: the two 11:12 partial fills share the 11:10 candle, so they are ONE marker (their texts used to overprint)
    expect(markers.map(m => m.text)).toEqual(['BUY 65 @ avg 118.22 (2 fills) 11:12:04–11:12:06', 'BUY 130 @ 119.00 11:31:40', 'exit SELL 65 @ 125.40 11:40:10']);
    expect(markers[0]).toMatchObject({ time: sec('11:10:00'), position: 'atPriceMiddle', shape: 'arrowUp' });
    expect(markers[0].price).toBeCloseTo((40 * 118.2 + 25 * 118.25) / 65, 6);
    const { lines, notes } = tradeLines(OPT, fills);
    const titles = lines.map(l => l.title);
    expect(titles).toEqual(['YOUR OPEN AVG 118.60 (3 fills)', 'YOUR FIRST ENTRY 118.20', 'RULE STOP AT ENTRY 108.00', 'RULE STOP NOW 112.00 (trailed)', 'RULE T1 131.60', 'RULE T2 140.00']);   // T-1510: the rule levels are MIA's in every payload
    expect(notes).toEqual([]);
    expect(lines.every(l => l.color !== themeTokens('dark').lineStrong)).toBe(true);   // never the market levels' grey (T-1486)
  });
  it('T-1311: with level_sources the rule stop and targets are labelled MIA and the broker GTT and your own stop YOUR', () => {
    const sources = { mia: { source: 'MIA_RULE', initial_stop: 108, stop: 112, trailed: true, targets: [131.6, 140] },
      yours: { source: 'BROKER_GTT', gtt_stop: 104.5, gtt_target: 150, own_stop: 110 } };
    const { lines } = tradeLines({ ...OPT, level_sources: sources, user_plan: { stop: 99 } }, []);
    const titles = lines.map(l => l.title);
    expect(titles).toEqual(expect.arrayContaining(['RULE STOP AT ENTRY 108.00', 'RULE STOP NOW 112.00 (trailed)', 'RULE T1 131.60', 'RULE T2 140.00',
      'YOUR OWN STOP 110.00 (your plan)', 'YOUR GTT STOP 104.50', 'YOUR GTT TARGET 150.00']));
    expect(titles.some(t => t.startsWith('MY STOP') || /^MY T\d/.test(t))).toBe(false);   // nothing of MIA's is called "MY"
    expect(titles.some(t => t.startsWith('YOUR OPEN AVG'))).toBe(true);   // the fills are yours
  });
  it('says what is missing instead of inventing it; carried legs say "carried · price derived"', () => {
    const bare = { ...OPT, levels: { status: 'UNAVAILABLE' }, level_sources: { mia: { status: 'UNAVAILABLE', initial_stop: null, stop: null, targets: [] }, yours: {} },
      avg_price: null, opened_at_basis: 'CARRIED_FROM_EARLIER_SESSION' };
    const { lines, notes } = tradeLines(bare, [], { journalOk: true });
    expect(lines.map(l => l.title)).toEqual(['YOUR FIRST ENTRY 118.20 · carried · price derived']);
    expect(notes).toContain('No stop recorded at entry in your trade record: not drawn.');
    expect(notes.some(n => n.startsWith('Open average unknown'))).toBe(true);
    const carried = tradeLines({ ...OPT, opened_at_basis: 'CARRIED_FROM_EARLIER_SESSION' }, [], { journalOk: false });
    expect(carried.lines[0].title).toBe('YOUR OPEN AVG 118.60 (fill count unavailable) · carried · price derived');
    const und = tradeLines(OPT, [], { basis: 'underlying' });
    expect(und.lines.map(l => l.title)).toEqual(['Rule stop on NIFTY 25,110.00']);
  });
  it('T-1529: the stop and target lines come only from level_sources; without it they are UNAVAILABLE, never the raw levels', () => {
    // old code: the leg's raw levels (stop 108, current_stop 112, targets) and user_plan drew MIA / YOUR lines anyway
    const noBlock = { ...OPT, level_sources: undefined, user_plan: { stop: 99 } };
    const { lines, notes } = tradeLines(noBlock, []);
    expect(lines.map(l => l.title)).toEqual(['YOUR OPEN AVG 118.60 (0 fills)', 'YOUR FIRST ENTRY 118.20']);
    expect(notes).toContain('Levels UNAVAILABLE (no level block in your trade record): stop and target lines not drawn.');
    expect(notes.some(n => /NO STOP/i.test(n))).toBe(false);
    // a closed leg carries the block too (no stop in force): MIA's stop at entry and targets, nothing marked IN FORCE
    const closed = { ...OPT, status: 'CLOSED', entry_price: 118.6, exit_price: 125, level_sources: { ...OPT.level_sources, in_force: null } };
    const titles = tradeLines(closed, []).lines.map(l => l.title);
    expect(titles).toEqual(expect.arrayContaining(['RULE STOP AT ENTRY 108.00', 'RULE T1 131.60', 'RULE T2 140.00']));
    expect(titles.some(t => t.includes('IN FORCE'))).toBe(false);
  });
  it('draws them through deriveChart as markers and my lines (the fills list is the Trades page\'s, T-2507)', () => {
    const view = resolveView({ kind: 'trade', id: 'P1' }, [OPT], 'premium');
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00', { base: 115 })), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, journal: JOURNAL, groupsOn });
    expect(d.fillsAsOf).toBeUndefined();
    expect(d.markers).toHaveLength(3);   // T-521: the two 11:12 partial fills share one candle, one marker
    expect(d.lines.filter(l => l.group === 'mine')).toHaveLength(6);
    const off = deriveChart({ payload: payloadOf(candles5m('11:45:00')), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, journal: JOURNAL, groupsOn: { ...groupsOn, mine: false } });
    expect(off.lines.filter(l => l.group === 'mine')).toHaveLength(0);
  });
});

describe('text alternative', () => {
  it('arrow keys step one candle; the aria label carries level prices', () => {
    expect(stepCrosshairIndex(null, 'ArrowLeft', 10)).toBe(9);
    expect(stepCrosshairIndex(9, 'ArrowLeft', 10)).toBe(8);
    expect(stepCrosshairIndex(9, 'ArrowRight', 10)).toBe(9);
    expect(stepCrosshairIndex(3, 'Home', 10)).toBe(0);
    expect(stepCrosshairIndex(3, 'x', 10)).toBeNull();
    const view = resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []);
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00'), { levels: { pdh: 1412.5, pdl: 1390 } }), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, { showTable: true })} />);
    expect(text(html)).toMatch(/Last 20 candles/);
    expect(text(html)).toMatch(/Last 20 closed candles/);
    expect(html).not.toContain('Levels drawn');   // T-2507: one list of levels (the Trade levels card)
    // T-2507 (design 8.2): the "Last candle" KPI became the chart corner's time and age of the newest closed candle
    const aged = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, { nowMs: sec('11:47:00') * 1000 })} />);
    expect(text(aged.slice(aged.indexOf('data-testid="live-chart-candle-age"'), aged.indexOf('data-testid="live-chart-frame"')))).toContain('last candle 11:45 · 2 min ago');
    expect(aged).not.toContain('data-kpi="candle"');
    expect(text(html)).toMatch(/PDH 1,412\.5/);
    expect(html).toMatch(/data-testid="live-chart-level"[^>]*aria-label="Focus chart on PDH 1,412\.5 at 1,412\.50"/);
    expect(chartAriaLabel('RELIANCE', '5minute', d.lines)).toMatch(/Levels: PDH 1,412\.5; PDL 1,390./);
  });
  it('T-1510 / T-2340: MIA levels, Your levels, Labels and Sessions are toolbar switches', () => {
    const view = resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []);
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00'), { levels: { pdh: 1412.5, pdl: 1390 } }), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
    const on = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, { show: { ideas: true, mine: true, labels: true, sessions: true }, shownLines: d.lines })} />);
    for (const id of ['labels', 'sessions']) expect(on).toMatch(new RegExp(`data-toggle="show:${id}"[^>]*aria-pressed="true"`));
    expect(on).toMatch(/data-toggle="show:ideas"[^>]*aria-pressed="true"[^>]*>Rule levels</);
    expect(on).toMatch(/data-toggle="show:mine"[^>]*aria-pressed="true"[^>]*>Your levels</);
    expect(on).not.toMatch(/data-toggle="show:(levels|indicators)"/);   // the duplicate master switches are gone
    expect(text(on)).toMatch(/PDH 1,412\.5/);
    const off = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, { show: { ideas: false, mine: false, labels: true, sessions: true } })} />);
    expect(off).toMatch(/data-toggle="show:ideas"[^>]*aria-pressed="false"/);
  });
  it('renders the option and underlying charts inside the center chart area without a modal', () => {
    const view = resolveView({ kind: 'idea', id: 'I-OPT', symbol: 'NIFTY' }, []);
    const idea = { id: 'I-OPT', kind: 'OPTION', symbol: 'NIFTY', underlying: 'NIFTY', option_type: 'CE',
      contract: {display_name: 'NIFTY 13th w OCT 25200 CE', tradingsymbol: 'NIFTY26O1325200CE', exchange: 'NFO'} };
    const pair = { ...resolvePair({ symbol: 'NIFTY26O1325200CE', exchange: 'NFO', underlying: 'NIFTY', kind: 'OPTION', label: 'NIFTY 13th w OCT 25200 CE' }),
      main: 'underlying', source: 'idea' };
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00')), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, {
      chartSlot: <div data-testid="primary-candles" />, comparisonIdea: idea, pair,
    })} />);
    expect(html).toMatch(/data-testid="paired-chart"[^>]*data-mode="pair"/);
    expect(html).toMatch(/data-testid="paired-chart-underlying"/);
    expect(html).toMatch(/data-testid="paired-chart-contract"/);
    expect(text(html)).toMatch(/NIFTY 50 · underlying/);
    expect(text(html)).toMatch(/NIFTY 13th w OCT 25200 CE · suggested option/);
    expect(html).toMatch(/data-testid="primary-candles"/);
    // T-1403: the page's one detail drawer is a non-modal role="dialog" (closed here); no modal chart comparison
    expect(html).not.toMatch(/aria-modal="true"|live-chart-compare-button|Idea chart comparison/);
  });
});

describe('T-610 layout (user 9 Oct ~19:05): wider side panels, the chart directly under its toolbar, every note below it', () => {
  const at = (html, needle) => { const i = html.indexOf(needle); expect(i, needle).toBeGreaterThan(-1); return i; };
  it('renders the timeframe reasons, legend, freeze line, notes, readout and disclaimer after the chart container', () => {
    const view = resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []);
    const d = deriveChart({ payload: payloadOf(candles5m('15:30:00')), timeframe: '5minute', nowSec: sec('15:41:00'), config, view, groupsOn });
    expect(d.zones.length).toBeGreaterThan(0);
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, { note: 'Reached the oldest candles Kite has for this symbol.', chartSlot: <div data-testid="slot" /> })} />);
    const frame = at(html, 'data-testid="live-chart-frame"');
    expect(at(html, 'aria-label="Timeframe"')).toBeLessThan(frame);   // the compact toolbar stays above
    for (const needle of ['data-testid="live-chart-below"', 'data-testid="live-chart-tf-why"', 'data-tf-reason=', 'data-testid="live-chart-legend"',
      'data-testid="live-chart-freeze"', 'data-testid="live-chart-readout"', 'Reached the oldest candles', 'data-testid="live-chart-disclaimer"',
      'Research and monitoring only', 'Wheel scrolls the page', 'Last 20 candles']) {
      expect(at(html, needle), `${needle} after the chart`).toBeGreaterThan(frame);
    }
    // nothing but the toolbar sits between the stage start and the chart
    const stage = html.slice(at(html, 'data-testid="live-chart-stage"'), frame);
    expect(stage).not.toMatch(/live-chart-legend|live-chart-freeze|data-tf-reason|role="status"|Research and monitoring/);
    // the disabled timeframe's reason is still written out (now below the chart, in About)
    expect(html).toMatch(/id="tf-why-day"/);
  });
  it('an honest empty state replaces the chart content, so it is the one line allowed above the chart', () => {
    const view = resolveView({ kind: 'index', symbol: 'NIFTY' }, []);
    const d = deriveChart({ payload: payloadOf([]), timeframe: '5minute', nowSec: sec('11:00:00', '2026-10-02'), config, view, groupsOn });
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view)} />);
    const empty = at(html, 'data-testid="live-chart-empty"');
    expect(empty).toBeGreaterThan(at(html, 'data-testid="live-chart-stage"'));
    expect(empty).toBeLessThan(at(html, 'data-testid="live-chart-frame"'));
    expect(text(html)).toMatch(/NSE trading holiday/);
  });
  it('marks the rail and context as the wide side panels; the rail is the one left-menu width, the context 23%; no page box or card scrolls inside', () => {
    const view = resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []);
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00')), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view)} />);
    expect(html).toMatch(/<nav class="ui-side [^"]*"[^>]*aria-label="Symbols"[^>]*data-side="rail"/);   // Part 9: the one left menu (SideNav)
    expect(html).toMatch(/<aside class="[^"]*side[^"]*"[^>]*aria-label="Context"[^>]*data-side="context"/);
    const css = readFileSync(path.resolve(here, '../components/chart/LiveChart.module.css'), 'utf8');
    // Part 9 (owner 4 Nov): the rail column is --side-col at every width (layout.json bp.*.side, the Desk list's width too)
    expect(css).toMatch(/\.grid \{[^}]*grid-template-columns: var\(--side-col\) minmax\(0, 1fr\) minmax\(280px, 23%\)/);
    expect([...css.matchAll(/\.grid \{ grid-template-columns: ([^;]+);/g)].map(m => m[1].split(' ')[0])).toEqual(['var(--side-col)', 'minmax(0,', 'var(--side-col)']);
    expect(css).not.toMatch(/grid-template-columns: 240px minmax\(0, 1fr\) 280px/);
    // T-2163 (owner: one scroll area per page, the shell's main content container): the page, its columns and its cards
    // grow with their content at every width; only the chart frame is a bounded box. T-2170: the stock search list too
    // grows with its rows (a short list + Show more), it never scrolls inside.
    // Fails on the old CSS: from 1181 px .root clipped, .side / .main and every context card scrolled inside.
    const LAYOUT_BOXES = new Set(['.page', '.root', '.grid', '.side', '.main', '.stage', '.context', '.card', '.rail', '.below', '.stockResults', '.stockList']);
    const scrollers = [];
    for (const [, selectors, body] of css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      const boxes = selectors.split(',').map(sel => sel.trim().split(/[\s>+~]+/).pop().replace(/:global\([^)]*\)/g, '').replace(/\[[^\]]*\]|:[\w-]+(\([^)]*\))?/g, ''));
      if (boxes.some(b => LAYOUT_BOXES.has(b)) && /overflow(-y)?:\s*(auto|scroll|hidden)/.test(body)) scrollers.push(selectors.trim());
    }
    expect(scrollers).toEqual([]);
    // T-509 floor: no font size under 12 px in the module
    for (const [, px] of css.matchAll(/font-size: ([\d.]+)px/g)) expect(Number(px)).toBeGreaterThanOrEqual(12);
  });
  it('T-2170: the stock search lists layout.json chartSearch.shown matches and a Show more line, never the whole list', () => {
    const view = resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []);
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00')), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
    const stocks = Array.from({length: 20}, (_, i) => ({symbol: `STK${String(i).padStart(2, '0')}`, companyName: `Company ${i}`}));
    const {shown, step} = LAYOUT.chartSearch;
    expect(shown).toBeLessThan(stocks.length);   // the fixture is longer than the short list
    // T-2340: the matches float under the search while it holds text (none while it is empty)
    expect(renderToStaticMarkup(<LiveChartView {...viewProps(d, view, {stockChoices: stocks})} />)).not.toContain('data-testid="chart-stock-results"');
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, {stockChoices: stocks, stockValue: 'STK'})} />);
    const results = html.slice(html.indexOf('data-testid="chart-stock-results"'), html.indexOf('</form>', html.indexOf('data-testid="chart-stock-results"')));
    expect(results.match(/<li>/g)).toHaveLength(shown);
    expect(results).toContain('STK00');
    expect(results).not.toContain(`STK${String(shown).padStart(2, '0')}`);
    expect(text(results)).toContain(`Show ${Math.min(step, stocks.length - shown)} more`);
    expect(text(results)).toContain(`${stocks.length - shown} more · type to narrow`);
    // a short match list draws every row and no Show more line
    const few = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, {stockChoices: stocks.slice(0, 3), stockValue: 'STK'})} />);
    expect(few).not.toContain('data-testid="chart-stock-more"');
  });
});


describe('T-797 history retry policy', () => {
  it('backs off for 5, 10, 20 seconds then uses the normal poll', async () => {
    const { historyRetryDelay, emptyState } = await import('../components/chart/model.js');
    expect([0, 1, 2, 3, 4].map(n => historyRetryDelay(n))).toEqual([5000, 10000, 20000, 60000, 60000]);
    expect(historyRetryDelay(3, 3600000)).toBe(3600000);
    expect(emptyState({ error: 'HTTP 500', retrySeconds: 5 })).toMatchObject({retry: true, text: 'Chart unavailable: HTTP 500 · retrying in 5 s'});
  });
});

// T-853 (owner 16 Oct: indicators / levels only on the option chart): the pair's second chart draws the switched-on
// overlay indicators and level groups from its own candles and levels.
describe('T-853 second chart overlays', () => {
  const day = Date.parse('2026-10-16T09:15:00+05:30') / 1000;
  const candles = Array.from({ length: 40 }, (_, i) => ({ time: day + i * 300, open: 100 + i, high: 101 + i, low: 99 + i, close: 100.5 + i, volume: 1000 }));
  const levels = { pdh: 150, pdl: 90, pdc: 120, or_high: 104, or_low: 99, swings: [] };
  it('draws the switched-on EMAs / VWAP and the previous-day levels; nothing when switched off', async () => {
    const { paneDrawing } = await import('../components/chart/pane-data.js');
    const on = paneDrawing(candles, levels, { indOn: { ema9: true, ema20: true, vwap: true, rsi14: true }, groupsOn: { prev: true, orb: false } });
    expect(on.overlays.map(o => o.id).sort()).toEqual(['ema20', 'ema9', 'vwap']);   // RSI is a pane: main chart only
    expect(on.lines.map(l => l.title.split(' ')[0])).toEqual(['PDH', 'PDL', 'PDC']);
    const off = paneDrawing(candles, levels, { indOn: {}, groupsOn: {} });
    expect(off).toEqual({ overlays: [], lines: [], markers: [], trend: null });   // T-3219: no trend switch, no trend lines or marks
  });
});
