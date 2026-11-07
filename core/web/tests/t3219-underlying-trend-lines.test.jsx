// T-3219 (owner 7 Nov: "trendline on underlying is still not fixed - even trend line button clicks are not working").
// Root cause: T-3171 took the trend lines off the option premium pane and said "drawn on the underlying only", but the
// underlying pane of a pair (PairedChart LoadedPane -> pane-data.paneDrawing -> CandlesChart) never drew trend lines, so
// on every option chart the Trend lines switch changed nothing anywhere. Now the underlying pane draws them from its own
// candles with the one rule (trendLines) and the one look (TREND_LINE_STYLE); a lone option premium chart says why not.
// Mini DOM + React's client renderer, mocked reads, fake timers; every candle is SIMULATED.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {installMiniDom} from './support/mini-dom.js';
import {TREND_LINE_STYLE, trendLines} from '@/lib/chart-history';
import {paneDrawing} from '@/components/chart/pane-data.js';
import {chartToggleDefaults, flipToggle, toolbarButtons, trendReasonFor} from '@/components/chart/toolbar-model.js';

const T0 = Math.floor(Date.parse('2026-11-06T09:15:00+05:30') / 1000), BAR = 900;
// a rising zigzag: swing highs and lows every few bars, so both trend lines exist (SIMULATED)
const ZIGZAG = Array.from({length: 24}, (_, i) => {
  const v = 24500 + 4 * i + 30 * Math.sin((i * Math.PI) / 3);
  return {time: T0 + i * BAR, open: v, high: v + 5, low: v - 5, close: v, volume: 0};
});
const charts = vi.hoisted(() => []);
vi.mock('../lib/get-json.js', () => ({getJson: async () => ({candles: ZIGZAG, source: 'kite', is_index: true})}));
vi.mock('../lib/api-client.js', () => ({subscribeLivePricesStream: () => ({close() {}})}));
vi.mock('../components/market-insight/CandlesChart', () => ({default: props => { charts.push(props); return null; }}));

const TREND_IDS = Object.keys(TREND_LINE_STYLE);
const trendOverlays = overlays => (overlays || []).filter(o => TREND_IDS.includes(o.id));

describe('the underlying pane draws the trend lines (pane-data.paneDrawing)', () => {
  it('with the switch on, the pane draws the same lines as the one rule, in the trend look (old code: none)', () => {
    const expected = trendLines(null, ZIGZAG, {}).lines;
    expect(expected.length).toBeGreaterThan(0);
    const drawn = paneDrawing(ZIGZAG, {}, {groupsOn: {trend: true}, trendOn: true});
    const lines = trendOverlays(drawn.overlays);
    expect(lines.map(o => o.id)).toEqual(expected.map(l => l.id));
    for (const o of lines) {
      expect(o.lineWidth).toBe(TREND_LINE_STYLE[o.id].lineWidth);
      expect(o.lineStyle).toBe(TREND_LINE_STYLE[o.id].lineStyle);   // dashed, never mistaken for an indicator
      expect(o.points).toEqual(expected.find(l => l.id === o.id).points);
    }
    expect(drawn.trend.lines).toHaveLength(expected.length);
  });

  it('the switch off, or a pane that is not the underlying, draws none', () => {
    expect(trendOverlays(paneDrawing(ZIGZAG, {}, {groupsOn: {trend: false}, trendOn: true}).overlays)).toEqual([]);
    expect(trendOverlays(paneDrawing(ZIGZAG, {}, {groupsOn: {trend: true}}).overlays)).toEqual([]);
  });

  it('a line runs on to the forming bar, as on the main chart', () => {
    const forming = ZIGZAG.at(-1).time + BAR;
    const lines = trendOverlays(paneDrawing(ZIGZAG, {}, {groupsOn: {trend: true}, trendOn: true, currentTime: forming}).overlays);
    const intact = trendLines(null, ZIGZAG, {currentTime: forming}).lines.filter(l => l.broken === null);
    expect(intact.length).toBeGreaterThan(0);
    for (const l of intact) expect(lines.find(o => o.id === l.id).points.at(-1).time).toBe(forming);
  });
});

describe('the Trend lines button drives the underlying pane of an option pair', () => {
  let createRoot, QueryClient, QueryClientProvider, PairedChart;
  beforeAll(async () => {
    vi.useFakeTimers({now: (T0 + 86_400) * 1000, toFake: ['Date', 'setInterval', 'clearInterval', 'setTimeout', 'clearTimeout']});
    installMiniDom();
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    ({createRoot} = await import('react-dom/client'));
    ({QueryClient, QueryClientProvider} = await import('@tanstack/react-query'));
    ({default: PairedChart} = await import('../components/chart/PairedChart.jsx'));
  });
  afterAll(() => { vi.useRealTimers(); delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

  const pair = {mode: 'pair', main: 'contract', underlying: {symbol: 'NIFTY', exchange: null, label: 'NIFTY 50', index: true},
    contract: {symbol: 'NIFTY26NOV24500CE', exchange: 'NFO', label: 'NIFTY 24500 CE', kind: 'option'}};

  it('clicking the switch (flipToggle) adds and removes the lines on the underlying pane, never on the option', async () => {
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const host = document.createElement('div');
    const root = createRoot(host);
    let toggles = chartToggleDefaults();
    const draw = () => act(() => root.render(<QueryClientProvider client={client}>
      <PairedChart pair={pair} range="1D" timeframe="15minute" groupsOn={toggles.groupsOn} indOn={toggles.indOn} show={toggles.show}
        panes={{contract: {node: <i />, closed: [], lines: []}}} /></QueryClientProvider>));
    const underlyingChart = () => charts.filter(c => String(c.contractKey).startsWith('paired:underlying:')).at(-1);
    draw();
    await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    expect(toggles.groupsOn.trend).toBe(true);   // on by default
    expect(trendOverlays(underlyingChart().overlays).length).toBeGreaterThan(0);   // old code: 0
    expect(charts.some(c => String(c.contractKey).startsWith('paired:contract:'))).toBe(false);   // the option is the handed-in main chart
    toggles = flipToggle(toggles, 'group', 'trend');   // the button's onClick
    draw();
    expect(trendOverlays(underlyingChart().overlays)).toEqual([]);
    toggles = flipToggle(toggles, 'group', 'trend');
    draw();
    expect(trendOverlays(underlyingChart().overlays).length).toBeGreaterThan(0);
    act(() => root.unmount());
    client.clear();
  });
});

describe('the Trend lines button says when it cannot draw', () => {
  const trendButton = (view, pair) => toolbarButtons(chartToggleDefaults(), {trendReason: trendReasonFor(view, pair)})
    .flatMap(g => g.items).find(b => b.key === 'group:trend');

  it('an option premium in a pair, a stock or an index: the button works (pressed, no reason)', () => {
    for (const [view, pair] of [[{option: true, basis: 'premium'}, {mode: 'pair'}], [{option: false, basis: 'spot'}, null], [{option: false, basis: 'contract'}, null]]) {
      const b = trendButton(view, pair);
      expect(b.pressed).toBe(true);
      expect(b.reason).toBe('');
    }
  });

  it('a lone option premium chart with no underlying pane: not pressed, with the plain reason', () => {
    const b = trendButton({option: true, basis: 'premium'}, null);
    expect(b.pressed).toBe(false);
    expect(b.reason).toContain('underlying');
    expect(b.title).toContain('underlying');
  });
});
