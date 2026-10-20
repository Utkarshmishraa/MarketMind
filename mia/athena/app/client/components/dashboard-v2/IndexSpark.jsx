'use client';
// T-1017 (owner 18 Oct): each index tile shows its spot line through the day (5-minute closes from the same candle
// history the Charts page reads; one source), with the previous close as a dashed reference. The tile part is pure
// (props in, markup out, like parts.jsx); useIndexSparks does the reading at the page level. Overlaid beside the price (no
// layout height), so the tile never shifts when the line arrives; no data draws nothing, never a flat line.
import { useEffect, useState } from 'react';
import { athenaBaseUrl } from '@/lib/backend-transport';
import styles from './DashboardV2.module.css';

const W = 120, H = 26;
export const LIVE_PHASES = ['OPENING', 'SESSION', 'AUCTION', 'POSTAUCTION'];

/** {SYMBOL: closes[] | null(loading)} for the index tiles; refreshed every 5 min in session, read once when closed. */
// T-1145: the lines are kept for SPARK_TTL_MS across mounts, so re-opening a page or tab draws them at once instead of
// fetching and redrawing every time (the late redraw was the visible 'reload'). A live refresh still replaces them.
const SPARK_TTL_MS = 5 * 60_000;
const sparkCache = new Map();   // key -> {at, sparks}
export function useIndexSparks(symbols, live) {
  const key = (symbols || []).filter(Boolean).join(',');
  const [sparks, setSparks] = useState(() => sparkCache.get(key)?.sparks || {});
  useEffect(() => {
    const list = key ? key.split(',') : [];
    if (!list.length) return undefined;
    let active = true, timer = null;
    const load = async () => {
      const got = await Promise.all(list.map(async symbol => {
        try {
          const q = new URLSearchParams({symbol, interval: '5minute', range: '1D'}).toString();
          const res = await fetch(`${athenaBaseUrl()}/zerodha/candles/history?${q}`, {cache: 'no-store'});
          const body = res.ok ? await res.json() : null;
          return [symbol, (Array.isArray(body?.candles) ? body.candles : []).map(c => Number(c?.close)).filter(Number.isFinite)];
        } catch { return [symbol, []]; }
      }));
      if (!active) return;
      const next = Object.fromEntries(got);
      sparkCache.set(key, {at: Date.now(), sparks: next});
      setSparks(next);
      if (live) timer = setTimeout(load, 300_000);
    };
    const cached = sparkCache.get(key);
    if (cached && Date.now() - cached.at < SPARK_TTL_MS) {   // fresh enough: draw now, refresh on the live timer
      setSparks(cached.sparks);
      if (live) timer = setTimeout(load, Math.max(1000, SPARK_TTL_MS - (Date.now() - cached.at)));
    } else load();
    return () => { active = false; clearTimeout(timer); };
  }, [key, live]);
  return sparks;
}

export default function IndexSpark({symbol, closes, previous, className = styles.idxSpark}) {
  // T-1053: the Insight page's index rows reuse this line (one component) with their own placement class.
  if (closes == null) return <span className={className} aria-hidden="true" data-testid="idx-spark" data-state="loading" />;
  if (closes.length < 2) return <span className={className} data-testid="idx-spark" data-state="none" title="No intraday candles for this index yet" />;
  const ref = Number.isFinite(Number(previous)) && previous !== null ? Number(previous) : null;
  const lo = Math.min(...closes, ref ?? Infinity), hi = Math.max(...closes, ref ?? -Infinity);
  const y = v => (hi === lo ? H / 2 : H - 1 - ((v - lo) / (hi - lo)) * (H - 2));
  const x = i => (i / (closes.length - 1)) * W;
  const points = closes.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const up = ref == null ? closes[closes.length - 1] >= closes[0] : closes[closes.length - 1] >= ref;
  return (
    <svg className={className} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" data-testid="idx-spark" data-state="line"
      data-points={closes.length} role="img" aria-label={`${symbol} spot through the day, ${closes.length} five-minute closes`}>
      {ref != null && <line x1="0" x2={W} y1={y(ref)} y2={y(ref)} className={styles.idxSparkRef} />}
      <polyline points={points} fill="none" className={up ? styles.idxSparkUp : styles.idxSparkDown} />
    </svg>
  );
}
