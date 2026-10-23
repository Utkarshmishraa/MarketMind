import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import {renderWithQuery as renderToStaticMarkup} from './support/render-query';
import { parseYamlSubset } from '../components/dashboard/schedule.js';
import { sectionValue } from '../components/dashboard/server-config.js';
import ChartSwitch from '../components/chart/ChartSwitch.jsx';
import { startIdeasPoll } from '../components/chart/LiveChart.jsx';
import { liveBucketTime, liveIntervalSeconds, nextLiveCandle } from '../components/chart/live-candle.js';
import { LiveChartView } from '../components/chart/LiveChartView.jsx';
import { deriveChart } from '../components/chart/derive.js';
import { drawnLines, SHOW_DEFAULT } from '../components/chart/display.js';
import { computeIndicators, ema } from '../components/chart/indicators.js';
import {
  ageState, chartAriaLabel, defaultSelection, emptyState, fillMarkers, fillsForTrade, historyQuery, ideaComparisonFor, inFreeze, isKiteReason, railModel, resolveView, timeframeButtons, tradeLines,
} from '../components/chart/model.js';
import { stepCrosshairIndex } from '../lib/chart-interaction.js';
import { INDICATORS_DEFAULT, LEVEL_GROUPS_DEFAULT } from '../lib/chart-history.js';

// T-398 Live chart. Config is MIA's REAL files (session_schedule.yaml, market_calendar.json, ideas.yaml), so a
// schedule change moves these tests with it. Every candle, position, fill and idea below is SIMULATED.
const here = path.dirname(fileURLToPath(import.meta.url));
const CONFIG = path.resolve(here, '../../config');
const config = {
  schedule: parseYamlSubset(readFileSync(path.join(CONFIG, 'session_schedule.yaml'), 'utf8')),
  calendar: JSON.parse(readFileSync(path.join(CONFIG, 'market_calendar.json'), 'utf8')),
  staleSeconds: sectionValue(readFileSync(path.join(CONFIG, 'ideas.yaml'), 'utf8'), 'monitoring', 'quote_stale_seconds'),
  rules: {},
};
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

// SIMULATED Tracker legs (the /api/tracker/personal/positions?status=all item shape) and Kite fills (trade journal).
const OPT = {
  id: 'P1', tradingsymbol: 'NIFTY26O1325200CE', display_name: 'NIFTY 13th w OCT 25200 CE', underlying: 'NIFTY', kind: 'OPTION', option_type: 'CE',
  expiry: '2026-10-13', exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 130, status: 'OPEN', avg_price: 118.6, avg_basis: 'FILLS_FIFO_V1',
  anchor_entry: 118.2, opened_at: iso('11:12:04'), opened_at_basis: 'FIRST_FILL', pnl: 1690, ltp: 131.6,
  levels: { status: 'AVAILABLE', stop: 108, current_stop: 112, targets: [131.6, 140], underlying_invalidation: 25110 },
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

describe('the rail: indices first, with ideas and trades collapsible below', () => {
  const ideas = [{ id: 'I1', symbol: 'HDFCBANK', kind: 'EQUITY', status: 'PENDING' }, { id: 'I2', symbol: 'TCS', status: 'CANCELLED' }];
  it('orders sections and keeps Fin NIFTY; open trades before closed; expiry and gross-before-charges on each trade', () => {
    const secs = railModel({ positions: [CLOSED_EQ, OPT], ideas });
    expect(secs.map(s => s.id)).toEqual(['indices', 'ideas', 'trades']);
    expect(secs[2].items.map(i => i.id)).toEqual(['P1', 'P0']);
    expect(secs[2].items[0].label).toBe('NIFTY 13th w OCT 25200 CE · exp Tue 13 Oct');
    expect(secs[2].items[0].pnl).toBe('+₹1,690 gross, before charges');
    expect(secs[2].items[1].pnl).toBe('−₹120 gross, before charges');
    expect(secs[1].items.map(i => i.symbol)).toEqual(['HDFCBANK']);   // a cancelled idea is not listed
    expect(secs[0].items.map(i => i.symbol)).toEqual(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY']);
  });
  it('renders an open Indices dropdown above collapsed Ideas and My trades', () => {
    const view = resolveView({ kind: 'trade', id: 'P1' }, [OPT], 'premium');
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00')), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
    const markup = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, { sections: railModel({ positions: [OPT], ideas }) })} />);
    const html = text(markup);
    const a = html.indexOf('Indices'), b = html.indexOf('Ideas'), c = html.indexOf('My trades');
    expect(a).toBeGreaterThan(-1);
    expect(a).toBeLessThan(b);
    expect(b).toBeLessThan(c);
    expect(markup).toMatch(/<details[^>]*data-rail="indices"[^>]*open=""/);
    expect(markup).toMatch(/<details[^>]*data-rail="ideas"/);
    expect(markup).toMatch(/<details[^>]*data-rail="trades"/);
    expect(html).toMatch(/Fin NIFTY/);
    expect(html).toMatch(/Midcap NIFTY/);
    expect(defaultSelection([CLOSED_EQ, OPT, { ...OPT, id: 'P2', opened_at: iso('10:00:00') }])).toEqual({ kind: 'trade', id: 'P1' });
    expect(defaultSelection([CLOSED_EQ])).toEqual({ kind: 'index', symbol: 'NIFTY' });
  });
  it('keeps Orchestrator idea_id as the selectable chart identity', () => {
    const secs = railModel({ideas: [
      {idea_id: 'idea-dabur', symbol: 'DABUR', kind: 'OPTION', status: 'ACTIVE', contract: {display_name: 'DABUR OCT 375 PE', underlying: 'DABUR'}},
      {idea_id: 'idea-tiindia', symbol: 'TIINDIA', kind: 'OPTION', status: 'ACTIVE', contract: {display_name: 'TIINDIA OCT 2200 PE', underlying: 'TIINDIA'}},
    ]});
    expect(secs[1].items.map(item => [item.id, item.symbol])).toEqual([
      ['idea-dabur', 'DABUR'], ['idea-tiindia', 'TIINDIA'],
    ]);
  });
  it('groups live ideas by status and orders each group by its recorded event time', () => {
    const secs = railModel({ideas: [
      {idea_id: 'active-old', symbol: 'TCS', status: 'ACTIVE', entry_at: iso('10:05:00')},
      {idea_id: 'active-new', symbol: 'RELIANCE', status: 'ACTIVE', entry_at: iso('11:15:00'), events: [{type: 'NEW_IDEA', at: iso('11:14:00')}]},
      {idea_id: 'approaching', symbol: 'SBILIFE', status: 'APPROACHING', events: [{type: 'APPROACHING', at: iso('11:30:00')}]},
      {idea_id: 'watch', symbol: 'DABUR', status: 'WATCH_ONLY', events: [{type: 'WATCHLIST', at: iso('11:20:00')}]},
      {idea_id: 'other', symbol: 'HDFCBANK', status: 'PENDING'},
    ]}).find(s => s.id === 'ideas');
    expect(secs.groups.map(g => [g.id, g.items.length])).toEqual([
      ['active', 2], ['approaching', 1], ['watch', 1], ['other', 1],
    ]);
    expect(secs.groups[0].items.map(i => i.id)).toEqual(['active-new', 'active-old']);
    expect(secs.groups[0].items[0].timeText).toContain('Triggered 8 Oct 2026, 11:14 IST');
    expect(secs.groups[1].items[0].timeText).toContain('Approaching since 8 Oct 2026, 11:30 IST');
    expect(secs.groups[2].items[0].timeText).toContain('Watching since 8 Oct 2026, 11:20 IST');
    expect(secs.groups[3].items[0].timeText).toBe('Trigger set time unavailable');
  });
  it('keeps the original firing time on ended ideas and does not call a watch event a trigger', () => {
    const secs = railModel({ideas: [
      {idea_id: 'active-with-exit-event', symbol: 'TCS', status: 'ACTIVE', entry_at: iso('10:05:00'), events: [
        {type: 'NEW_IDEA', at: iso('10:04:00')}, {type: 'STOP_HIT', at: iso('11:00:00')},
      ]},
      {idea_id: 'watch-with-trigger-level', symbol: 'DABUR', status: 'WATCHLIST', events: [
        {type: 'IDEA', at: iso('09:10:00')}, {type: 'WATCHLIST', at: iso('09:20:00')},
      ]},
    ]}).find(s => s.id === 'ideas');
    const active = secs.groups.flatMap(g => g.items).find(i => i.id === 'active-with-exit-event');
    const watching = secs.groups.flatMap(g => g.items).find(i => i.id === 'watch-with-trigger-level');
    expect(active.timeText).toContain('Triggered 8 Oct 2026, 10:04 IST');
    expect(watching.timeText).toContain('Watching since 8 Oct 2026, 09:20 IST');
  });
});

describe('T-610 idea visibility menu', () => {
  it('does not let the retired Levels-card preference hide ideas behind an on menu toggle', () => {
    const view = resolveView({kind: 'index', symbol: 'NIFTY'}, []);
    const idea = {id: 'I1', kind: 'EQUITY', symbol: 'NIFTY', side: 'BUY', entry: 100, stop: 95, targets: [110]};
    const d = deriveChart({payload: payloadOf(candles5m('11:45:00')), timeframe: '5minute', nowSec: sec('11:47:00'), config, view,
      ideas: [idea], groupsOn: {...groupsOn, idea: false}});
    expect(d.lines.filter(l => l.group === 'idea').map(l => l.title)).toEqual(['BUY ENTRY 100', 'STOP 95', 'T1 110']);
    expect(drawnLines(d.lines, {...SHOW_DEFAULT, ideas: false}).some(l => l.group === 'idea')).toBe(false);
  });
});

describe('Kite WebSocket chart bars', () => {
  it('rolls live ticks into a forming candle while leaving closed history untouched', () => {
    const first = nextLiveCandle(null, { at: sec('11:42:05'), ltp: 25100 }, liveIntervalSeconds('5minute'), candles5m('11:40:00'));
    const next = nextLiveCandle(first, { at: sec('11:44:10'), ltp: 25112 }, liveIntervalSeconds('5minute'), candles5m('11:40:00'));
    expect(first).toEqual({ time: sec('11:40:00'), open: 25100, high: 25100, low: 25100, close: 25100 });
    expect(next).toEqual({ ...first, high: 25112, close: 25112 });
    expect(nextLiveCandle(next, { at: sec('11:39:50'), ltp: 25000 }, 300, candles5m('11:40:00'))).toEqual(next);
    expect(liveBucketTime(sec('10:10:00'), 3600)).toBe(sec('09:15:00'));
    expect(liveBucketTime(sec('10:20:00'), 3600)).toBe(sec('10:15:00'));
    expect(liveBucketTime(sec('10:45:00'), 3600)).toBe(sec('10:15:00'));
  });
});

function viewProps(d, view, extra = {}) {
  const noop = () => {};
  return { d, view, sections: railModel({}), selectedKey: '', range: '1D', timeframe: '5minute', basis: view.basis === 'underlying' ? 'underlying' : 'premium',
    indOn: INDICATORS_DEFAULT, groupsOn, loading: false, note: '', readout: '', showTable: false, symbolIdeas: [], stockValue: '',
    onSelect: noop, onStockChange: noop, onStockSubmit: noop, onBasis: noop, onRange: noop, onTimeframe: noop, onRefresh: noop, onFocusLevel: noop,
    onToggleTable: noop, onToggleInd: noop, onAllOff: noop, onToggleGroup: noop, chartSlot: <div />, ...extra };
}

describe('indicators: no volume and no VWAP on any index series; closed candles only', () => {
  const cs = candles5m('11:45:00');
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
  it('the underlying view of a NIFTY option is an index series too (the canvas drew volume there)', () => {
    const v = resolveView({ kind: 'trade', id: 'P1' }, [OPT], 'underlying');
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
    expect(prem.underlyingNote).toBe('Underlying frozen: trigger/invalidation not checkable 15:15–15:35.');
    const old = '2026-07-01';
    const pre = deriveChart({ payload: payloadOf(candles5m('15:25:00', { day: old })), timeframe: '5minute', nowSec: sec('15:27:00', old), config, view: resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []), groupsOn });
    expect(pre.zones).toEqual([]);
  });
  it('the last-price age counts up and turns STALE at quote_stale_seconds (120 from ideas.yaml)', () => {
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
  it('T-1142: a timeframe dropdown keeps unoffered timeframes listed, disabled, with a visible reason (not only a title)', () => {
    const view = resolveView({ kind: 'index', symbol: 'NIFTY' }, []);
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00'), { is_index: true }), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view)} />);
    expect(html).toMatch(/<select[^>]*aria-label="Timeframe"/);
    expect(html).toMatch(/<select[^>]*aria-label="Range"/);
    expect(html).toMatch(/<option value="day" disabled="" title="1D not offered for 1D[^"]*">1D ✕<\/option>/);
    expect(html).toMatch(/<option value="week"[^>]*title="1W \(built from daily\)"[^>]*>1W<\/option>|<option value="week"[^>]*>1W ✕<\/option>/);   // short text, the full name in its tooltip
    expect(html).not.toMatch(/role="group" aria-label="(Range|Timeframe)"/);   // no more full-width button rows
    // indicators and level groups are menus on the toolbar; the side panel shows the session in numbers
    expect(html).toContain('data-testid="live-chart-indicators-menu"');
    expect(html).toContain('data-testid="live-chart-levels-menu"');
    expect(html).toContain('data-testid="live-chart-session-facts"');
    expect(html).not.toMatch(/data-testid="live-chart-status"|READ-ONLY|Kite stream ·/);   // T-1141: shown once, in the shell
    expect(text(html)).toMatch(/1D not offered for 1D: a 1D range is a single day candle; offered for 5D, 1M, 3M, 6M, 1Y, 5Y, MAX\./);
    expect(text(html)).toMatch(/3m, 10m and 30m candles exist in Kite but are not offered here/);
  });
});

describe('honest empty states', () => {
  it('a holiday names the next session from market_calendar.json and never says reconnect', () => {
    const view = resolveView({ kind: 'index', symbol: 'NIFTY' }, []);
    const d = deriveChart({ payload: payloadOf([]), timeframe: '5minute', nowSec: sec('11:00:00', '2026-10-02'), config, view, groupsOn });
    expect(d.empty.kind).toBe('holiday');
    expect(d.empty.text).toBe('No candles: Fri 02 Oct is an NSE trading holiday. Next session Mon 05 Oct.');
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
    const und = new URLSearchParams(historyQuery(resolveView({ kind: 'trade', id: 'P1' }, [OPT], 'underlying'), { interval: '5minute', range: '1D' }));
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
    expect(text(html)).toMatch(/Chart unavailable: No Kite instrument token for 'NIFTY26SEP25000CE'.*expired or unknown contract/);
    expect(html).toMatch(/role="alert"/);
    expect(text(html)).not.toMatch(/Reconnect Zerodha|Open Settings/);
    const unread = "No Kite instrument token for 'NIFTY26O1325200CE': the Kite NFO instrument list could not be read.";
    expect(emptyState({ error: unread })).toMatchObject({ kind: 'error', reconnect: false });
  });
});

describe('the ideas stream: change hints refresh immediately, with a hidden-aware recovery poll', () => {
  it('refreshes on idea changes/resync only, pauses hidden fetches, and closes the stream', async () => {
    const listeners = {};
    const doc = { hidden: false, addEventListener: (n, f) => { listeners[n] = f; }, removeEventListener: vi.fn() };
    let tick = null, cleared = 0, streamUrl = '', streamClosed = false;
    const streamListeners = {};
    class FakeEventSource {
      constructor(url) { streamUrl = url; }
      addEventListener(name, fn) { streamListeners[name] = fn; }
      close() { streamClosed = true; }
    }
    const setTimer = (fn, ms) => { expect(ms).toBe(60_000); tick = fn; return 1; };
    const clearTimer = () => { cleared += 1; tick = null; };
    const fetcher = vi.fn(async () => ({ ideas: [{ id: 'I1' }] }));
    const got = [];
    const stop = startIdeasPoll(v => got.push(v), { doc, fetcher, base: '/o', setTimer, clearTimer,
      EventSourceClass: FakeEventSource, sessionDate: () => '2026-10-13' });
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(fetcher.mock.calls[0][0]).toBe('/o/api/orchestrator/ideas?mode=live&limit=100&session=2026-10-13');
    expect(streamUrl).toBe('/api/orchestrator/events');
    streamListeners.change({data: JSON.stringify({type: 'decision_recorded'})});
    expect(fetcher).toHaveBeenCalledTimes(1);
    streamListeners.change({data: JSON.stringify({type: 'new_idea'})});
    expect(fetcher).toHaveBeenCalledTimes(2);
    streamListeners.resync({data: JSON.stringify({type: 'resync'})});
    expect(fetcher).toHaveBeenCalledTimes(3);
    tick();
    expect(fetcher).toHaveBeenCalledTimes(4);
    doc.hidden = true; listeners.visibilitychange();
    expect(cleared).toBe(1);
    expect(tick).toBeNull();
    streamListeners.change({data: JSON.stringify({type: 'new_idea'})});
    expect(fetcher).toHaveBeenCalledTimes(4);
    doc.hidden = false; listeners.visibilitychange();
    expect(fetcher).toHaveBeenCalledTimes(5);
    expect(typeof tick).toBe('function');
    stop();
    expect(streamClosed).toBe(true);
    await Promise.resolve();
    expect(got[0]).toEqual([{ id: 'I1' }]);
  });

  it('reports a failed current-session refresh instead of silently retaining old-session ideas', async () => {
    const doc = { hidden: false, addEventListener: vi.fn(), removeEventListener: vi.fn() };
    const onError = vi.fn();
    const fetcher = vi.fn(async () => { throw new Error('unavailable'); });
    const stop = startIdeasPoll(vi.fn(), { doc, fetcher, base: '/o', setTimer: () => 1, clearTimer: vi.fn(),
      EventSourceClass: null, sessionDate: () => '2026-10-13', onError });
    await vi.waitFor(() => expect(onError).toHaveBeenCalledWith(expect.any(Error)));
    stop();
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
    expect(titles).toEqual(['MY OPEN AVG 118.60 (3 fills)', 'MY FIRST ENTRY 118.20', 'MY STOP AT ENTRY 108.00', 'MY STOP NOW 112.00', 'MY T1 131.60', 'MY T2 140.00']);
    expect(notes).toEqual([]);
    expect(lines.every(l => l.color !== '#f59e0b')).toBe(true);   // never the PDH/PDL amber
  });
  it('T-1311: with level_sources the rule stop and targets are labelled MIA and the broker GTT and your own stop YOUR', () => {
    const sources = { mia: { source: 'MIA_RULE', initial_stop: 108, stop: 112, trailed: true, targets: [131.6, 140] },
      yours: { source: 'BROKER_GTT', gtt_stop: 105, gtt_target: 150, own_stop: 110 } };
    const { lines } = tradeLines({ ...OPT, level_sources: sources, user_plan: { stop: 99 } }, []);
    const titles = lines.map(l => l.title);
    expect(titles).toEqual(expect.arrayContaining(['MIA STOP AT ENTRY 108.00', 'MIA STOP NOW 112.00 (trailed)', 'MIA T1 131.60', 'MIA T2 140.00',
      'YOUR OWN STOP 110.00 (your plan)', 'YOUR GTT STOP 105.00', 'YOUR GTT TARGET 150.00']));
    expect(titles.some(t => t.startsWith('MY STOP') || /^MY T\d/.test(t))).toBe(false);   // nothing of MIA's is called "MY"
    expect(titles.some(t => t.startsWith('MY OPEN AVG'))).toBe(true);   // the fills are still mine
  });
  it('says what is missing instead of inventing it; carried legs say "carried · price derived"', () => {
    const bare = { ...OPT, levels: { status: 'UNAVAILABLE' }, avg_price: null, opened_at_basis: 'CARRIED_FROM_EARLIER_SESSION' };
    const { lines, notes } = tradeLines(bare, [], { journalOk: true });
    expect(lines.map(l => l.title)).toEqual(['MY FIRST ENTRY 118.20 · carried · price derived']);
    expect(notes).toContain('No stop recorded at entry in the Tracker data: not drawn.');
    expect(notes.some(n => n.startsWith('Open average unknown'))).toBe(true);
    const carried = tradeLines({ ...OPT, opened_at_basis: 'CARRIED_FROM_EARLIER_SESSION' }, [], { journalOk: false });
    expect(carried.lines[0].title).toBe('MY OPEN AVG 118.60 (fill count unavailable) · carried · price derived');
    const und = tradeLines(OPT, [], { basis: 'underlying' });
    expect(und.lines.map(l => l.title)).toEqual(['MY INVALIDATION 25,110.00 (underlying points)']);
  });
  it('draws them through deriveChart with "fills as of hh:mm" and markers', () => {
    const view = resolveView({ kind: 'trade', id: 'P1' }, [OPT], 'premium');
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00', { base: 115 })), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, journal: JOURNAL, groupsOn });
    expect(d.fillsAsOf).toBe('fills as of 11:44');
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
    expect(text(html)).toMatch(/Levels and last 20 candles/);
    expect(text(html)).toMatch(/Last 20 closed candles/);
    expect(text(html)).toMatch(/PDH 1,412\.5/);
    expect(html).toMatch(/data-testid="live-chart-level"[^>]*aria-label="Focus chart on PDH 1,412\.5 at 1,412\.50"/);
    expect(chartAriaLabel('RELIANCE', '5minute', d.lines)).toMatch(/Levels: PDH 1,412\.5; PDL 1,390./);
  });
  it('T-1142: the toolbar keeps every Show group (levels ... ideas) in one collapsible Show menu', () => {
    const view = resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []);
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00'), { levels: { pdh: 1412.5, pdl: 1390 } }), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
    const on = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, { show: { levels: true, ideas: true, mine: true, indicators: true, labels: true, sessions: true }, shownLines: d.lines, onToggleShow: () => {} })} />);
    expect(on).toMatch(/aria-label="Show on the chart"/);
    for (const id of ['levels', 'indicators', 'labels', 'sessions']) expect(on).toMatch(new RegExp(`data-show="${id}"[^>]*aria-pressed="true"`));
    expect(on).toMatch(/data-testid="live-chart-overlay-menu"/);
    expect(on).toMatch(/data-show="mine"[^>]*aria-pressed="true"/);
    expect(on).toMatch(/data-show="ideas"[^>]*aria-pressed="true"/);
    expect(on).toMatch(/<summary>Show<\/summary>/);   // nothing hidden: no count
    expect(text(on)).toMatch(/PDH 1,412\.5/);
    const off = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, { show: { levels: false, ideas: false, mine: false, indicators: false, labels: true }, shownLines: [], onToggleShow: () => {} })} />);
    expect(off).toMatch(/data-show="levels"[^>]*aria-pressed="false"/);
    expect(off).toMatch(/data-panes="0"/);
    expect(text(off)).not.toMatch(/PDH 1,412\.5/);
  });
  it('renders the option and underlying charts inside the center chart area without a modal', () => {
    const view = resolveView({ kind: 'idea', id: 'I-OPT', symbol: 'NIFTY' }, [], 'premium');
    const idea = { id: 'I-OPT', kind: 'OPTION', symbol: 'NIFTY', underlying: 'NIFTY', option_type: 'CE',
      contract: {display_name: 'NIFTY 13th w OCT 25200 CE', tradingsymbol: 'NIFTY26O1325200CE', exchange: 'NFO'} };
    const comparisonPair = ideaComparisonFor(idea);
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00')), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view, {
      chartSlot: <div data-testid="primary-candles" />, comparisonIdea: idea, comparisonPair,
    })} />);
    expect(html).toMatch(/data-testid="live-chart-pair"/);
    expect(html).toMatch(/data-testid="live-chart-underlying-pane"/);
    expect(html).toMatch(/data-testid="live-chart-option-pane"/);
    expect(text(html)).toMatch(/NIFTY · underlying/);
    expect(text(html)).toMatch(/NIFTY 13th w OCT 25200 CE · suggested option/);
    expect(html).toMatch(/data-testid="primary-candles"/);
    // T-1403: the page's one detail drawer is a non-modal role="dialog" (closed here); no modal chart comparison
    expect(html).not.toMatch(/aria-modal="true"|live-chart-compare-button|Idea chart comparison/);
  });
});

describe('live chart rail: option idea contract label (live 8 Oct: "[object Object]")', () => {
  it('uses the contract object display name, never prints the object', async () => {
    const { railModel } = await import('../components/chart/model.js');
    const ideas = [{ id: 1, kind: 'OPTION', status: 'ACTIVE', underlying: 'BHARTIARTL',
      contract: { display_name: 'BHARTIARTL OCT 1800 PE', tradingsymbol: 'BHARTIARTL26OCT1800PE' } },
    { id: 2, kind: 'OPTION', status: 'PENDING', underlying: 'DIXON', contract: {} },
    { id: 3, kind: 'EQUITY', status: 'ACTIVE', symbol: 'PGEL' }];
    const rows = railModel({ ideas }).find(s => s.id === 'ideas').items;
    expect(rows.map(r => r.sub)).toEqual(['BHARTIARTL OCT 1800 PE · active', 'option · pending', 'stock · active']);
    expect(rows.some(r => r.sub.includes('[object'))).toBe(false);
  });
  it('builds an underlying + contract comparison only from an exact option tradingsymbol', () => {
    expect(ideaComparisonFor({kind: 'OPTION', underlying: 'NSE:DABUR', contract: {
      display_name: 'DABUR OCT 375 PE', tradingsymbol: 'DABUR26OCT375PE', exchange: 'NFO',
    }})).toEqual({
      underlying: {symbol: 'DABUR', exchange: null, label: 'DABUR'},
      option: {symbol: 'DABUR26OCT375PE', exchange: 'NFO', label: 'DABUR OCT 375 PE'},
    });
    expect(ideaComparisonFor({kind: 'OPTION', symbol: 'DABUR', contract: {display_name: 'DABUR OCT 375 PE'}})).toBeNull();
    expect(ideaComparisonFor({kind: 'EQUITY', symbol: 'DABUR'})).toBeNull();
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
      'Research and monitoring only', 'Wheel scrolls the page', 'Levels and last 20 candles']) {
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
  it('marks the rail and context as the wide side panels; the CSS gives each 23% and fits the shell from 1181 px', () => {
    const view = resolveView({ kind: 'stock', symbol: 'RELIANCE' }, []);
    const d = deriveChart({ payload: payloadOf(candles5m('11:45:00')), timeframe: '5minute', nowSec: sec('11:47:00'), config, view, groupsOn });
    const html = renderToStaticMarkup(<LiveChartView {...viewProps(d, view)} />);
    expect(html).toMatch(/<nav class="[^"]*side[^"]*"[^>]*aria-label="Symbols"[^>]*data-side="rail"/);
    expect(html).toMatch(/<aside class="[^"]*side[^"]*"[^>]*aria-label="Context"[^>]*data-side="context"/);
    const css = readFileSync(path.resolve(here, '../components/chart/LiveChart.module.css'), 'utf8');
    expect(css).toMatch(/\.grid \{[^}]*grid-template-columns: minmax\(250px, 23%\) minmax\(0, 1fr\) minmax\(280px, 23%\)/);
    expect(css).not.toMatch(/grid-template-columns: 240px minmax\(0, 1fr\) 280px/);
    const fit = css.slice(css.indexOf('@media (min-width: 1181px)'));
    expect(fit).toMatch(/\.root \{ height: 100%;/);
    expect(fit).toMatch(/\.stage \{[^}]*height: 100%/);
    expect(fit).toMatch(/\.frame \{ flex: 1 1 auto; height: auto;/);
    expect(fit).toMatch(/\.side, \.main \{[^}]*overflow-y: auto/);
    // T-509 floor: no font size under 12 px in the module
    for (const [, px] of css.matchAll(/font-size: ([\d.]+)px/g)) expect(Number(px)).toBeGreaterThanOrEqual(12);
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

// T-843 (owner 16 Oct): an option trade opens its premium chart AND its underlying, like an option idea.
describe('T-843 trade pair', () => {
  it('an option trade pairs with its underlying; other trades do not', async () => {
    const { tradeComparisonFor } = await import('../components/chart/model.js');
    expect(tradeComparisonFor({ kind: 'OPTION', option_type: 'CE', underlying: 'nifty', tradingsymbol: 'NIFTY26O1922950CE' }))
      .toEqual({ underlying: { symbol: 'NIFTY', exchange: null, label: 'NIFTY' } });
    expect(tradeComparisonFor({ kind: 'EQUITY', tradingsymbol: 'INFY' })).toBe(null);
    expect(tradeComparisonFor({ kind: 'OPTION', option_type: 'PE', tradingsymbol: 'X26OCT1PE' })).toBe(null);   // no underlying
  });
});

// T-853 (owner 16 Oct: indicators / levels only on the option chart): the pair's second chart draws the switched-on
// overlay indicators and level groups from its own candles and levels.
describe('T-853 second chart overlays', () => {
  const day = Date.parse('2026-10-16T09:15:00+05:30') / 1000;
  const candles = Array.from({ length: 40 }, (_, i) => ({ time: day + i * 300, open: 100 + i, high: 101 + i, low: 99 + i, close: 100.5 + i, volume: 1000 }));
  const levels = { pdh: 150, pdl: 90, pdc: 120, or_high: 104, or_low: 99, swings: [] };
  it('draws the switched-on EMAs / VWAP and the previous-day levels; nothing when switched off', async () => {
    const { panelOverlays } = await import('../components/chart/IdeaComparisonPanel.jsx');
    const on = panelOverlays(candles, levels, { indOn: { ema9: true, ema20: true, vwap: true, rsi14: true }, groupsOn: { prev: true, orb: false } });
    expect(on.overlays.map(o => o.id).sort()).toEqual(['ema20', 'ema9', 'vwap']);   // RSI is a pane: main chart only
    expect(on.lines.map(l => l.title.split(' ')[0])).toEqual(['PDH', 'PDL', 'PDC']);
    const off = panelOverlays(candles, levels, { indOn: { ema9: true }, groupsOn: { prev: true }, show: { levels: false, indicators: false, labels: true } });
    expect(off).toEqual({ overlays: [], lines: [] });
  });
});
