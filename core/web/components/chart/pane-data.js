// T-1510: the pure data rules of one pane of the paired chart (PairedChart.jsx) and the Contract quick view: the candle
// history read cleaned, the forming bar from the Kite stream on top, the overlays and lines it draws, and its price with
// the T-1445 freshness words. Moved here from the retired IdeaComparisonPanel (T-853, T-1107, T-1121) so every pane uses
// the same rules. No DOM, no network.
import {fixed} from '@/lib/ui-core/money.js';   // T-2507: the one price format (was chart/model.js fmtPrice)
import {TREND_LINE_STYLE, buildLevelLines, indicatorColor, seriesPoints, trendBreakMarkers, trendLines} from '@/lib/chart-history';
import {chartColor} from '@/lib/chart-palette';
import {computeIndicators} from './indicators';
import {CHART_INDICATORS} from './catalogue';
import {SHOW_DEFAULT, drawnLines} from './display';
import {ltpFreshness, quickLtp} from './quick-view-model';

export function cleanHistory(body) {
  return (Array.isArray(body?.candles) ? body.candles : []).map(c => {
    const timestamp = c.time ?? c.timestamp ?? c.sec;
    const time = typeof timestamp === 'number' ? Math.floor(timestamp) : Math.floor(Date.parse(timestamp) / 1000);
    const values = [c.open, c.high, c.low, c.close].map(Number);
    return {time, open: values[0], high: values[1], low: values[2], close: values[3], volume: Number(c.volume)};
  }).filter(c => Number.isFinite(c.time) && [c.open, c.high, c.low, c.close].every(Number.isFinite))
    .sort((a, b) => a.time - b.time).filter((c, i, all) => i === 0 || c.time !== all[i - 1].time);
}

/** T-1107: the closed history with the forming bar from live ticks on top (replaces a same-time bar). Pure. */
export function withLiveCandle(candles, live) {
  const list = Array.isArray(candles) ? candles : [];
  if (!live || !Number.isFinite(Number(live.time))) return list;
  const last = list.at(-1);
  if (last && Number(last.time) > Number(live.time)) return list;
  if (last && Number(last.time) === Number(live.time)) return [...list.slice(0, -1), {...last, ...live, volume: last.volume}];
  return [...list, {...live, volume: 0}];
}

/** T-1107: one stream packet -> a tick for this symbol, or null (other symbols, disconnected, stale or bad price). Pure. */
export function tickFor(packet, symbol, exchange = 'NSE', staleSeconds = 120, nowMs = Date.now()) {
  if (!packet || packet.error || packet?.ws?.connected === false) return null;
  const row = (packet.prices || []).find(p => String(p?.symbol || '').toUpperCase() === String(symbol || '').toUpperCase()
    && String(p?.exchange || '').toUpperCase() === String(exchange || 'NSE').toUpperCase());
  const ltp = Number(row?.ltp);
  if (!row || !Number.isFinite(ltp) || ltp <= 0) return null;
  const age = Number(row.ageSeconds);
  if (Number.isFinite(age) && age > staleSeconds) return null;
  const received = Math.floor(nowMs / 1000 - (Number.isFinite(age) ? age : 0));
  const at = Math.floor(Date.parse(row.priceAt || row.receivedAt || '') / 1000) || received;
  return {ltp, at, received};
}

/**
 * T-853: what a pane draws from ITS OWN closed candles: the overlay indicators the toolbar has on (EMAs, VWAP, Bollinger;
 * pane indicators stay on the Charts page's main chart), the server's level groups that are on, and the pane's idea and
 * trade lines (pairing.paneLevels), each filtered by the Show menu exactly as the main chart (display.drawnLines). Pure.
 */
export function paneDrawing(candles, levels, {indOn = {}, groupsOn = {}, show = SHOW_DEFAULT, index = false, own = [], trendOn = false,
  currentTime = null, daily = false} = {}) {
  const list = Array.isArray(candles) ? candles : [];
  // T-3219 (owner 7 Nov: "trendline on underlying is still not fixed - even trend line button clicks are not working"):
  // T-3171 took the trend lines off the option premium pane and said "drawn on the underlying only", but this pane (the
  // underlying of a pair) never drew any, so on every option chart the Trend lines switch changed nothing. With
  // `trendOn` (the underlying pane, the switch on) the pane draws the main chart's trend lines from its own closed
  // candles (lib/chart-history.trendLines, the one rule), in the one look (TREND_LINE_STYLE), with the break marks.
  const trend = trendOn && groupsOn.trend !== false && list.length ? trendLines(levels?.swings, list, {currentTime, daily}) : null;
  const trendOverlays = (trend?.lines || []).map(l => ({id: l.id, color: chartColor(TREND_LINE_STYLE[l.id]?.tone),
    lineWidth: TREND_LINE_STYLE[l.id]?.lineWidth, lineStyle: TREND_LINE_STYLE[l.id]?.lineStyle, points: l.points}));
  const markers = trend ? trendBreakMarkers(trend, show).sort((a, b) => a.time - b.time) : [];
  const lines = [];
  if (list.length) {
    lines.push(...buildLevelLines(levels, {candles: list}).filter(l => groupsOn[l.group]));
  }
  const mine = groupsOn.mine === false ? (own || []).filter(l => l.group !== 'mine') : (own || []);
  const drawn = drawnLines([...lines, ...mine], show)
    .map(l => ({id: l.id, group: l.group, price: l.price, title: show.labels === false ? '' : l.title, color: l.color, lineWidth: l.lineWidth, lineStyle: l.lineStyle}));
  if (!list.length) return {overlays: [], lines: drawn, trend, markers};
  const on = indOn || {};
  const ind = computeIndicators(list, {index, intraday: true});
  const overlays = [];
  for (const def of CHART_INDICATORS) {
    if (def.kind !== 'overlay' || !on[def.id] || def.id === 'volume' || def.id === 'supertrend') continue;
    const ids = def.id === 'bb' ? ['bb_upper', 'bb_mid', 'bb_lower'] : [def.id];
    for (const id of ids) if (ind[id]) overlays.push({id, color: indicatorColor(def), points: seriesPoints(list, ind[id])});
  }
  return {overlays: [...overlays, ...trendOverlays], lines: drawn, trend, markers};
}

/**
 * T-1445: a pane's price and where it came from (a Kite stream tick, else the last closed candle), with the freshness
 * words: nothing while fresh, "STALE · N min" only when stale, never a ticking timer. `intervalS`: the candle length.
 */
export function panePrice({tick = null, lastCandle = null, intervalS = 300, source = '', nowMs, staleSeconds = null, closed = false}) {
  const ltp = quickLtp({tick, lastCandle: lastCandle ? {...lastCandle, time: lastCandle.time + intervalS - 300} : null, historySource: source, closed});
  const words = ltp.source.startsWith('last 5-minute candle close') ? `last closed candle · ${source || 'candle history'}` : ltp.source;
  return {...ltp, source: words, text: ltp.value === null ? '—' : fixed(ltp.value), ...ltpFreshness(ltp, {nowMs, staleSeconds, closed})};
}
