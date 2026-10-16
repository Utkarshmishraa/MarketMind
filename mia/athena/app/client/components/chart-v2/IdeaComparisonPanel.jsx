'use client';
import { useCallback, useEffect, useState } from 'react';
import CandlesChart from '@/components/market-insight/CandlesChart';
import { athenaBaseUrl } from '@/lib/backend-transport';
import { getJson } from '@/lib/get-json';
import { HISTORY_TIMEOUT_MS, historyQuery } from './model';
import { buildLevelLines, seriesPoints } from '@/lib/chart-history';
import { computeIndicators } from './indicators';
import { V2_INDICATORS } from './catalogue';
import { SHOW_DEFAULT, effectiveIndicators } from './display';

/**
 * T-853 (owner 16 Oct: "indicators or levels are only getting applied to options chart not on underlying"): the second
 * chart of a pair draws the same overlay indicators (EMAs, VWAP, Bollinger) and level groups (previous day, opening
 * range, swings, 20D/52W, range) the toolbar has switched on, computed from ITS OWN candles and levels. Pane indicators
 * (RSI, ATR, ADX) stay on the main chart. Pure.
 */
export function panelOverlays(candles, levels, { indOn = {}, groupsOn = {}, show = SHOW_DEFAULT, index = false } = {}) {
  const list = Array.isArray(candles) ? candles : [];
  if (!list.length) return { overlays: [], lines: [] };
  const on = effectiveIndicators(indOn, show);
  const ind = computeIndicators(list, { index, intraday: true });
  const overlays = [];
  for (const def of V2_INDICATORS) {
    if (def.kind !== 'overlay' || !on[def.id] || def.id === 'volume' || def.id === 'supertrend') continue;
    const ids = def.id === 'bb' ? ['bb_upper', 'bb_mid', 'bb_lower'] : [def.id];
    for (const id of ids) if (ind[id]) overlays.push({ id, color: def.color, points: seriesPoints(list, ind[id]) });
  }
  const lines = show.levels === false ? [] : buildLevelLines(levels, { candles: list, ideas: [], symbol: '' })
    .filter(l => l.group !== 'idea' && groupsOn[l.group])
    .map(l => ({ price: l.price, title: show.labels === false ? '' : l.title, color: l.color, lineWidth: l.lineWidth, lineStyle: l.lineStyle }));
  return { overlays, lines };
}
import styles from './ChartV2.module.css';

function cleanHistory(body) {
  return (Array.isArray(body?.candles) ? body.candles : []).map(c => {
    const timestamp = c.time ?? c.timestamp ?? c.sec;
    const time = typeof timestamp === 'number' ? Math.floor(timestamp) : Math.floor(Date.parse(timestamp) / 1000);
    const values = [c.open, c.high, c.low, c.close].map(Number);
    return { time, open: values[0], high: values[1], low: values[2], close: values[3], volume: Number(c.volume) };
  }).filter(c => Number.isFinite(c.time) && [c.open, c.high, c.low, c.close].every(Number.isFinite))
    .sort((a, b) => a.time - b.time).filter((c, i, all) => i === 0 || c.time !== all[i - 1].time);
}

function loadedText(at) {
  if (!Number.isFinite(at)) return 'earlier';
  const s = Math.max(0, Math.round((Date.now() - at) / 1000));
  return s < 60 ? `${s} s ago` : `${Math.round(s / 60)} min ago`;
}

export default function IdeaComparisonPanel({ idea, identity, role = 'option', indOn = null, groupsOn = null, show = null }) {
  const [state, setState] = useState({ candles: [], levels: null, loading: true, error: '', source: '', asOf: null });
  const { symbol, exchange, label } = identity;
  const load = useCallback(async signal => {
    const query = historyQuery({ chartSymbol: symbol, exchange }, { interval: '5minute', range: '1D' });
    try {
      const body = await getJson(`${athenaBaseUrl()}/zerodha/candles/history?${query}`, signal, HISTORY_TIMEOUT_MS);
      setState({ candles: cleanHistory(body), levels: body?.levels || null, index: Boolean(body?.is_index), loading: false, error: body?.error || '', refreshError: '', source: body?.source || body?.provider || 'source unavailable', asOf: body?.as_of || body?.timestamp || null, loadedAt: Date.now() });
    } catch (error) {
      if (signal?.aborted) return;
      const message = error?.message || 'Request failed';
      // T-840: a failed refresh keeps the candles already drawn (with their age); only a first load can be empty
      setState(prev => (prev.candles.length ? { ...prev, loading: false, refreshError: message }
        : { candles: [], loading: false, error: message, refreshError: '', source: '', asOf: null, loadedAt: null }));
    }
  }, [symbol, exchange]);
  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    const timer = window.setInterval(() => { if (!document.hidden) load(controller.signal); }, 60_000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [load]);

  const title = idea?.contract?.display_name || label;
  const drawn = indOn ? panelOverlays(state.candles, state.levels, { indOn, groupsOn: groupsOn || {}, show: show || SHOW_DEFAULT, index: state.index }) : { overlays: [], lines: [] };
  return (
    <section className={styles.chartPane} aria-label={role === 'underlying' ? 'Underlying chart' : 'Suggested option chart'} data-testid={role === 'underlying' ? 'chart-v2-trade-underlying-pane' : 'chart-v2-option-pane'}
      data-overlays={drawn.overlays.length} data-levels={drawn.lines.length}>
      <h2>{title} · {role === 'underlying' ? 'underlying' : 'suggested option'}</h2>
      <p className={styles.chartMeta} data-testid="option-pane-meta">{state.loading ? 'Loading 5-minute candles…' : state.error ? `Unavailable · ${state.error}` : `${state.source} · ${state.asOf || 'time not reported'}`}
        {state.refreshError ? <span data-stale="true">{` · refresh failed (${state.refreshError}) · showing candles loaded ${loadedText(state.loadedAt)}`}</span> : null}</p>
      {state.candles.length ? <CandlesChart candles={state.candles} contractKey={`${symbol}|${exchange || ''}`} height={430} volume label={`${label} 5-minute candles`}
        overlays={drawn.overlays} lines={drawn.lines} /> : null}
      {!state.loading && !state.candles.length ? <p role={state.error ? 'alert' : 'status'}>{state.error ? `Chart unavailable: ${state.error}` : 'No candles in this range.'}</p> : null}
    </section>
  );
}
