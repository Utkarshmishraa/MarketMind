'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import CandlesChart from '@/components/market-insight/CandlesChart';
import { athenaBaseUrl } from '@/lib/backend-transport';
import { getJson } from '@/lib/get-json';
import { historyQuery } from './model';
import { ideaComparisonFor } from './model';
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

function IdeaChart({ identity }) {
  const [state, setState] = useState({ candles: [], loading: true, error: '', source: '', asOf: null });
  const {symbol, exchange, label} = identity;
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
  return (
    <section className={styles.compareCard} aria-label={`${label} chart`}>
      <h3>{label}</h3>
      <p>{state.loading ? 'Loading 5-minute candles…' : state.error ? `Unavailable · ${state.error}` : `${state.source} · ${state.asOf || 'time not reported'}`}</p>
      {state.candles.length ? <CandlesChart candles={state.candles} contractKey={`${symbol}|${exchange || ''}`} height={300} volume label={`${label} 5-minute candles`} /> : null}
      {!state.loading && !state.candles.length ? <p role={state.error ? 'alert' : 'status'}>{state.error ? `Chart unavailable: ${state.error}` : 'No candles in this range.'}</p> : null}
    </section>
  );
}

export default function IdeaCompareDialog({ idea, onClose }) {
  const closeRef = useRef(null);
  useEffect(() => {
    if (!idea) return undefined;
    const prior = document.activeElement;
    const onKeyDown = event => { if (event.key === 'Escape') onClose(); };
    document.addEventListener('keydown', onKeyDown);
    closeRef.current?.focus();
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      if (prior instanceof HTMLElement && prior.isConnected) prior.focus();
    };
  }, [idea, onClose]);
  if (!idea) return null;
  const pair = ideaComparisonFor(idea);
  return (
    <div className={styles.compareScrim} role="presentation" onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
      <section className={styles.compareDialog} role="dialog" aria-modal="true" aria-labelledby="chart-idea-compare-title">
        <header className={styles.compareHead}>
          <div><h2 id="chart-idea-compare-title">Idea chart comparison · {idea.underlying || idea.symbol}</h2><p>Underlying and suggested option · 5-minute candles · read-only</p></div>
          <button ref={closeRef} type="button" className={styles.btn} onClick={onClose}>Close</button>
        </header>
        {pair ? <div className={styles.compareGrid}>
          <IdeaChart identity={pair.underlying} />
          <IdeaChart identity={pair.option} />
        </div> : <p role="status">The option contract symbol is not present in this idea, so its chart cannot be selected safely.</p>}
      </section>
    </div>
  );
}
