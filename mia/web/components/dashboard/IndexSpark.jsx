'use client';
// T-1017 (owner 18 Oct): each index tile shows its spot line through the day (5-minute closes from the same candle
// history the Charts page reads; one source), with the previous close as a dashed reference. The tile part is pure
// (props in, markup out, like parts.jsx); useIndexSparks does the reading at the page level. Overlaid beside the price (no
// layout height), so the tile never shifts when the line arrives; no data draws nothing, never a flat line.
import {useLiveQuery} from '@/lib/use-live-query';
import { serverBaseUrl } from '@/lib/backend-transport';
import styles from './Dashboard.module.css';

const W = 120, H = 26;
export const LIVE_PHASES = ['OPENING', 'SESSION', 'AUCTION', 'POSTAUCTION'];

/** {SYMBOL: closes[] | null(loading)} for the index tiles; refreshed every 5 min in session, read once when closed. */
// T-1145: the lines are kept for SPARK_TTL_MS across mounts, so re-opening a page or tab draws them at once instead of
// fetching and redrawing every time (the late redraw was the visible 'reload'). A live refresh still replaces them.
const SPARK_TTL_MS = 5 * 60_000;
export function useIndexSparks(symbols, live) {
  const list = (symbols || []).filter(Boolean);
  const read = useLiveQuery({key: ['index-sparks', list], enabled: list.length > 0,
    intervalMs: live ? SPARK_TTL_MS : 0, staleTime: SPARK_TTL_MS,
    queryFn: async () => Object.fromEntries(await Promise.all(list.map(async symbol => {
      const q = new URLSearchParams({symbol, interval: '5minute', range: '1D'}).toString();
      const res = await fetch(`${serverBaseUrl()}/zerodha/candles/history?${q}`, {cache: 'no-store'});
      if (!res.ok) throw new Error(`Index history HTTP ${res.status}`);
      const body = await res.json();
      return [symbol, (Array.isArray(body?.candles) ? body.candles : []).map(c => Number(c?.close)).filter(Number.isFinite)];
    }))) });
  return read.data || {};
}

const endText = v => v.toLocaleString('en-IN', {minimumFractionDigits: 1, maximumFractionDigits: 1});

/** T-1536: the day line with an end dot and its value (the last five-minute close), so where the index is now reads off
 * the line itself; the dashed previous close stays the reference. The value is the line's own last point, not the live
 * price (that lives once, in the Market panel). */
export function IndexDayLine({symbol, closes, previous, className}) {
  const line = <IndexSpark symbol={symbol} closes={closes} previous={previous} className={styles.sparkSvg} />;
  if (!Array.isArray(closes) || closes.length < 2) return <span className={className}>{line}</span>;
  const ref = Number.isFinite(Number(previous)) && previous !== null ? Number(previous) : null;
  const last = closes[closes.length - 1];
  const top = `${(sparkScale(closes, ref)(last) / H) * 100}%`;
  const up = ref == null ? last >= closes[0] : last >= ref;
  return (
    <span className={`${className} ${styles.sparkBox}`} data-testid="idx-day-line">
      <span className={styles.sparkPlot}>{line}<i className={styles.sparkDot} data-dir={up ? 'up' : 'down'} style={{top}} /></span>
      <span className={styles.sparkEnd}><b className={styles.num} style={{top: `clamp(8px, ${top}, calc(100% - 8px))`}} data-testid="idx-spark-end"
        title="Last five-minute close on the line">{endText(last)}</b></span>
    </span>
  );
}

/** The line's one vertical scale (closes and the previous close), shared by the line and its end dot. */
function sparkScale(closes, ref) {
  const lo = Math.min(...closes, ref ?? Infinity), hi = Math.max(...closes, ref ?? -Infinity);
  return v => (hi === lo ? H / 2 : H - 1 - ((v - lo) / (hi - lo)) * (H - 2));
}

export default function IndexSpark({symbol, closes, previous, className = styles.idxSpark}) {
  // T-1053: the Insight page's index rows reuse this line (one component) with their own placement class.
  if (closes == null) return <span className={className} aria-hidden="true" data-testid="idx-spark" data-state="loading" />;
  if (closes.length < 2) return <span className={className} data-testid="idx-spark" data-state="none" title="No intraday candles for this index yet" />;
  const ref = Number.isFinite(Number(previous)) && previous !== null ? Number(previous) : null;
  const y = sparkScale(closes, ref);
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
