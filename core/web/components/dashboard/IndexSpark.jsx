'use client';
// T-1017 (owner 18 Oct): each index tile shows its spot line through the day (5-minute closes from the same candle
// history the Charts page reads; one source), with the previous close as a dashed reference. The tile part is pure
// (props in, markup out, like parts.jsx); useIndexSparks does the reading at the page level. Overlaid beside the price (no
// layout height), so the tile never shifts when the line arrives; no data draws nothing, never a flat line.
import {useQueryClient} from '@tanstack/react-query';
import {useLiveQuery} from '@/lib/use-live-query';
import { serverBaseUrl } from '@/lib/backend-transport';
import styles from './Dashboard.module.css';

const W = 120, H = 26;
export const LIVE_PHASES = ['SESSION', 'AUCTION', 'POSTAUCTION'];

/** {SYMBOL: closes[] | null(loading)} for the index tiles; refreshed every 5 min in session, read once when closed. */
// T-1145: the lines are kept for SPARK_TTL_MS across mounts, so re-opening a page or tab draws them at once instead of
// fetching and redrawing every time (the late redraw was the visible 'reload'). A live refresh still replaces them.
// T-2667 (live 2 Nov): before today's first bar the broker's 1D read answers the LAST session (by design, for pre-open
// and closed days), and a page that read it then kept that line in session: the end label showed the previous close
// (23,053.1) while NIFTY traded at 23,296. In session only today's bars count (sparkCloses), the read is keyed by the
// live day (the step from pre-open into the session reads at once) and re-read every minute while today's line is missing.
const SPARK_TTL_MS = 5 * 60_000;
export const SPARK_WAIT_MS = 60_000;

/** The closes the day line draws: in session only the bars of `day` (IST yyyy-mm-dd), otherwise the last session's. */
export function sparkCloses(candles, {live = false, day = null} = {}) {
  const rows = Array.isArray(candles) ? candles : [];
  const shown = live && day ? rows.filter(c => String(c?.date || '').slice(0, 10) === day) : rows;
  return shown.map(c => Number(c?.close)).filter(Number.isFinite);
}

/** The read's options (pure, tested): its key, and how often it re-reads given the lines it holds now. */
export function sparkReadPlan(list, live, day, held) {
  const waiting = live && list.some(s => !Array.isArray(held?.[s]) || held[s].length < 2);
  return {key: ['index-sparks', list, live ? day : 'closed'], intervalMs: live ? (waiting ? SPARK_WAIT_MS : SPARK_TTL_MS) : 0};
}

export function useIndexSparks(symbols, live, day = null) {
  const list = (symbols || []).filter(Boolean);
  const client = useQueryClient();
  const plan = sparkReadPlan(list, live, day, client.getQueryData(['index-sparks', list, live ? day : 'closed']));
  const read = useLiveQuery({key: plan.key, enabled: list.length > 0,
    intervalMs: plan.intervalMs, staleTime: SPARK_TTL_MS,
    queryFn: () => readSparks(list, {live, day}) });
  return read.data || {};
}

/** T-3799: the day lines of every index in `list`, side by side; one index whose read fails draws no line ([]) and never
 *  takes the other indices' lines with it (with 9 indices one slow answer emptied every chart). */
export async function readSparks(list, {live = false, day = null} = {}, get = fetch) {
  return Object.fromEntries(await Promise.all(list.map(async symbol => {
    try {
      const q = new URLSearchParams({symbol, interval: '5minute', range: '1D'}).toString();
      const res = await get(`${serverBaseUrl()}/zerodha/candles/history?${q}`, {cache: 'no-store'});
      if (!res.ok) return [symbol, []];
      const body = await res.json();
      return [symbol, sparkCloses(body?.candles, {live, day})];
    } catch { return [symbol, []]; }   // this index draws "no day line"; the others keep theirs
  })));
}

const endText = v => v.toLocaleString('en-IN', {minimumFractionDigits: 1, maximumFractionDigits: 1});

/** T-1536: the day line with an end dot and its value (the last five-minute close), so where the index is now reads off
 * the line itself; the dashed previous close stays the reference. The value is the line's own last point, not the live
 * price (that lives once, in the Market panel). */
export function IndexDayLine({symbol, closes: held, previous, className, price = null}) {
  // T-4190 (live 19 Nov 2026: Midcap NIFTY stayed 14,128.0 from 11:08 to 11:10 while the strip and the card's own 'From the
  // open' moved to 14,108.35): the five-minute closes are read every five minutes, so the end value froze between reads.
  // The line ends at the live price (the quote poll the rest of the card follows) when it is given, so the end dot and
  // value move with it
  const closes = Array.isArray(held) && held.length >= 2 && Number.isFinite(Number(price)) && price !== null ? [...held, Number(price)] : held;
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
        title="Latest price on the day line">{endText(last)}</b></span>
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
