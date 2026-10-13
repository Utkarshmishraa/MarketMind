'use client';
import { useCallback, useEffect, useState } from 'react';
import CandlesChart from '@/components/market-insight/CandlesChart';
import { athenaBaseUrl } from '@/lib/backend-transport';
import { getJson } from '@/lib/get-json';
import { historyQuery } from './model';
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

export default function IdeaComparisonPanel({ idea, identity }) {
  const [state, setState] = useState({ candles: [], loading: true, error: '', source: '', asOf: null });
  const { symbol, exchange, label } = identity;
  const load = useCallback(async signal => {
    const query = historyQuery({ chartSymbol: symbol, exchange }, { interval: '5minute', range: '1D' });
    try {
      const body = await getJson(`${athenaBaseUrl()}/zerodha/candles/history?${query}`, signal);
      setState({ candles: cleanHistory(body), loading: false, error: body?.error || '', source: body?.source || body?.provider || 'source unavailable', asOf: body?.as_of || body?.timestamp || null });
    } catch (error) {
      if (!signal?.aborted) setState({ candles: [], loading: false, error: error?.message || 'Request failed', source: '', asOf: null });
    }
  }, [symbol, exchange]);
  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    const timer = window.setInterval(() => { if (!document.hidden) load(controller.signal); }, 60_000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [load]);

  const title = idea?.contract?.display_name || label;
  return (
    <section className={styles.chartPane} aria-label="Suggested option chart" data-testid="chart-v2-option-pane">
      <h2>{title} · suggested option</h2>
      <p className={styles.chartMeta}>{state.loading ? 'Loading 5-minute candles…' : state.error ? `Unavailable · ${state.error}` : `${state.source} · ${state.asOf || 'time not reported'}`}</p>
      {state.candles.length ? <CandlesChart candles={state.candles} contractKey={`${symbol}|${exchange || ''}`} height={430} volume label={`${label} 5-minute candles`} /> : null}
      {!state.loading && !state.candles.length ? <p role={state.error ? 'alert' : 'status'}>{state.error ? `Chart unavailable: ${state.error}` : 'No candles in this range.'}</p> : null}
    </section>
  );
}
