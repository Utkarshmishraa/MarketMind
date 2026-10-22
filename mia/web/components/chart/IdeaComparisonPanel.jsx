'use client';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import CandlesChart from '@/components/market-insight/CandlesChart';
import { serverBaseUrl } from '@/lib/backend-transport';
import { getJson } from '@/lib/get-json';
import { subscribeLivePricesStream } from '@/lib/api-client';
import { liveIntervalSeconds, nextLiveCandle } from './live-candle';
import { HISTORY_TIMEOUT_MS, historyQuery, splitForming } from './model';
import {mergeCandles} from '@/lib/chart-history';
import {ageLabel, istClock} from '@/lib/ist-format';
import { buildLevelLines, seriesPoints } from '@/lib/chart-history';
import { computeIndicators } from './indicators';
import { CHART_INDICATORS } from './catalogue';
import { SHOW_DEFAULT, effectiveIndicators } from './display';

/**
 * T-853 (owner 16 Oct: "indicators or levels are only getting applied to options chart not on underlying"): the second
 * chart of a pair draws the same overlay indicators (EMAs, VWAP, Bollinger) and level groups (previous day, opening
 * range, swings, 20D/52W, range) the toolbar has switched on, computed from ITS OWN candles and levels. Pane indicators
 * (RSI, ATR, ADX) stay on the main chart. Pure.
 */
export function panelOverlays(candles, levels, { indOn = {}, groupsOn = {}, show = SHOW_DEFAULT, index = false, ideas = [], symbol = '' } = {}) {
  const list = Array.isArray(candles) ? candles : [];
  if (!list.length) return { overlays: [], lines: [] };
  const on = effectiveIndicators(indOn, show);
  const ind = computeIndicators(list, { index, intraday: true });
  const overlays = [];
  for (const def of CHART_INDICATORS) {
    if (def.kind !== 'overlay' || !on[def.id] || def.id === 'volume' || def.id === 'supertrend') continue;
    const ids = def.id === 'bb' ? ['bb_upper', 'bb_mid', 'bb_lower'] : [def.id];
    for (const id of ids) if (ind[id]) overlays.push({ id, color: def.color, points: seriesPoints(list, ind[id]) });
  }
  const lines = buildLevelLines(levels, { candles: list, ideas, symbol })
    .filter(l => l.group === 'idea' ? show.ideas !== false : show.levels !== false && groupsOn[l.group])
    .map(l => ({ price: l.price, title: show.labels === false ? '' : l.title, color: l.color, lineWidth: l.lineWidth, lineStyle: l.lineStyle }));
  return { overlays, lines };
}
import styles from './LiveChart.module.css';

function cleanHistory(body) {
  return (Array.isArray(body?.candles) ? body.candles : []).map(c => {
    const timestamp = c.time ?? c.timestamp ?? c.sec;
    const time = typeof timestamp === 'number' ? Math.floor(timestamp) : Math.floor(Date.parse(timestamp) / 1000);
    const values = [c.open, c.high, c.low, c.close].map(Number);
    return { time, open: values[0], high: values[1], low: values[2], close: values[3], volume: Number(c.volume) };
  }).filter(c => Number.isFinite(c.time) && [c.open, c.high, c.low, c.close].every(Number.isFinite))
    .sort((a, b) => a.time - b.time).filter((c, i, all) => i === 0 || c.time !== all[i - 1].time);
}

/** T-1107: the closed history with the forming 5-minute bar from live ticks on top (replaces a same-time bar). Pure. */
export function withLiveCandle(candles, live) {
  const list = Array.isArray(candles) ? candles : [];
  if (!live || !Number.isFinite(Number(live.time))) return list;
  const last = list.at(-1);
  if (last && Number(last.time) > Number(live.time)) return list;
  if (last && Number(last.time) === Number(live.time)) return [...list.slice(0, -1), { ...last, ...live, volume: last.volume }];
  return [...list, { ...live, volume: 0 }];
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
  return { ltp, at, received };
}

function loadedText(at) {
  if (!Number.isFinite(at)) return 'earlier';
  const s = Math.max(0, Math.round((Date.now() - at) / 1000));
  return s < 60 ? `${s} s ago` : `${Math.round(s / 60)} min ago`;
}

export default function IdeaComparisonPanel({ idea, identity, role = 'option', indOn = null, groupsOn = null, show = null, range = '1D', timeframe = '5minute', timeSync = null, historyStart = null, staleSeconds = null }) {
  const [state, setState] = useState({ candles: [], levels: null, loading: true, error: '', source: '', asOf: null });
  const { symbol, exchange, label } = identity;
  // T-1146 (owner 20 Oct): the second chart was fixed at 5 minutes / 1 day; it now follows the toolbar's range and timeframe
  const dataKey = `${symbol}|${exchange || ''}|${range}|${timeframe}`;
  const load = useCallback(async signal => {
    const query = historyQuery({ chartSymbol: symbol, exchange }, { interval: timeframe, range });
    try {
      const body = await getJson(`${serverBaseUrl()}/zerodha/candles/history?${query}`, signal, HISTORY_TIMEOUT_MS);
      let candles = cleanHistory(body);
      if (Number.isFinite(historyStart) && candles.length && historyStart < candles[0].time) {
        const olderQuery = historyQuery({chartSymbol: symbol, exchange}, {interval: timeframe, range: 'MAX',
          before: candles[0].time, days: Math.max(1, Math.ceil((candles[0].time - historyStart) / 86400))});
        const older = await getJson(`${serverBaseUrl()}/zerodha/candles/history?${olderQuery}`, signal, HISTORY_TIMEOUT_MS);
        candles = mergeCandles(cleanHistory(older), candles);
      }
      if (signal?.aborted) return;
      setState({ key: dataKey, candles, levels: body?.levels || null, index: Boolean(body?.is_index), loading: false, error: body?.error || '', refreshError: '', source: body?.source || body?.provider || 'source unavailable', asOf: body?.as_of || body?.timestamp || null, loadedAt: Date.now() });
    } catch (error) {
      if (signal?.aborted) return;
      const message = error?.message || 'Request failed';
      // T-840: a failed refresh keeps the candles already drawn (with their age); only a first load can be empty.
      // T-1146: only candles of THIS contract, range and timeframe are kept, never the previous selection's
      setState(prev => (prev.key === dataKey && prev.candles.length ? { ...prev, loading: false, refreshError: message }
        : { key: dataKey, candles: [], levels: null, loading: false, error: message, refreshError: '', source: '', asOf: null, loadedAt: null }));
    }
  }, [symbol, exchange, range, timeframe, dataKey, historyStart]);
  // T-1107 (owner 19 Oct: "underlying charts are not loading on ws"): history alone refreshed every 60 s, so the pane
  // lagged the main chart by up to a minute. The forming bar now follows the same Kite WebSocket stream; the 60 s history
  // read still replaces closed bars (and keeps indicators on closed candles only).
  const [live, setLive] = useState({ candle: null, at: null });
  const candlesRef = useRef([]);
  candlesRef.current = state.candles;
  const liveSeconds = liveIntervalSeconds(timeframe);   // day and week candles take no live bar
  useEffect(() => {
    setLive({ candle: null, at: null });
    if (!symbol || !liveSeconds) return undefined;
    const market = exchange || 'NSE';
    let active = true;
    const subscription = subscribeLivePricesStream(packet => {
      if (!active) return;
      const tick = tickFor(packet, symbol, market, staleSeconds ?? 0);
      if (!tick) return;
      setLive(prev => ({ candle: nextLiveCandle(prev.candle, tick, liveSeconds, candlesRef.current), at: tick.received }));
    }, [`${market}:${symbol}`]);
    return () => { active = false; subscription.close(); };
  }, [symbol, exchange, liveSeconds, staleSeconds]);

  useEffect(() => {
    const controller = new AbortController();
    setState(prev => (prev.key === dataKey ? prev : { key: dataKey, candles: [], levels: null, loading: true, error: '', source: '', asOf: null }));
    load(controller.signal);
    const timer = window.setInterval(() => { if (!document.hidden) load(controller.signal); }, 60_000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [load]);

  const title = idea?.contract?.display_name || label;
  const current = state.key === dataKey;
  const closed = current ? splitForming(state.candles, timeframe, Math.floor(Date.now() / 1000)).closed : [];
  const shown = withLiveCandle(closed, live.candle);
  const liveAge = Number.isFinite(live.at) ? Math.max(0, Math.round(Date.now() / 1000 - live.at)) : null;
  const candleAt = closed.length ? closed.at(-1).time + (liveSeconds || 0) : null;
  // The source stays named (honest data: SIMULATED / REPLAY / a provider), followed by the candle's own age (T-1331).
  const historyText = `${state.source || 'source unavailable'} · ${Number.isFinite(candleAt)
    ? `Last closed candle ${istClock(candleAt * 1000)} IST · ${ageLabel(Date.now() / 1000 - candleAt)} ago`
    : 'Candle time unavailable'}`;
  // T-1121: overlays and levels come from the closed history only; worked out once per history read, not per tick
  const drawn = useMemo(() => panelOverlays(closed, state.levels, { indOn: indOn || {}, groupsOn: groupsOn || {},
    show: show || SHOW_DEFAULT, index: state.index, ideas: idea ? [idea] : [], symbol }),
    [state.candles, state.levels, state.index, indOn, groupsOn, show, idea, symbol]);
  return (
    <section className={styles.chartPane} aria-label={role === 'underlying' ? 'Underlying chart' : 'Suggested option chart'} data-testid={role === 'underlying' ? 'live-chart-trade-underlying-pane' : 'live-chart-option-pane'}
      data-range={range} data-timeframe={timeframe} data-candle-count={closed.length}
      data-first-candle={closed[0]?.time ?? undefined} data-last-candle={closed.at(-1)?.time ?? undefined}
      data-overlays={drawn.overlays.length} data-levels={drawn.lines.length} data-live-candle={live.candle?.time || undefined}>
      <h2>{title} · {role === 'underlying' ? 'underlying' : 'suggested option'}</h2>
      <p className={styles.chartMeta} data-testid="option-pane-meta">{state.loading || !current ? 'Loading candles…' : state.error ? `Unavailable · ${state.error}` : liveAge !== null ? `${Number.isFinite(staleSeconds) && liveAge <= staleSeconds ? 'LIVE' : 'STALE'} · Kite WebSocket · ${liveAge} s ago` : historyText}
        {state.refreshError ? <span data-stale="true">{` · refresh failed (${state.refreshError}) · showing candles loaded ${loadedText(state.loadedAt)}`}</span> : null}</p>
      {shown.length ? <CandlesChart candles={shown} contractKey={dataKey} height="100%" volume label={`${label} candles`}
        overlays={drawn.overlays} lines={drawn.lines} timeSync={timeSync} /> : null}
      {!state.loading && !state.candles.length ? <p role={state.error ? 'alert' : 'status'}>{state.error ? `Chart unavailable: ${state.error}` : 'No candles in this range.'}</p> : null}
    </section>
  );
}
