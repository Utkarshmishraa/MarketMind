'use client';
// T-2507 / T-2509 W (design 8.1 / 8.2 Desk), restored 9 Nov 2026 (owner: "refactor, not change"): the selected idea's
// Size card, "Money needed per lot": what 1 lot needs, what it risks to the stop, how many lots your cash (option buying)
// or margin (option selling, futures, shorts) covers and how many today's room allows. Limits only: the app never
// suggests or sets a size. Every figure is lib/desk-logic/size-view.js sizeView (the idea's server sizing, served in the
// idea's case read as `size`; the one Kite cash reader; the served Room today); this file draws it. Margin is read for
// the SELECTED idea only, through the server's Kite margin calculation (POST risk-budget/size): a read of information;
// it places, modifies or cancels no order.
import {useQuery} from '@tanstack/react-query';
import FactRows from '@/components/ui/FactRows';
import ReadError from '@/components/ui/ReadError';
import {lastGoodText} from '@/lib/read-failure';
import {getJson} from '@/lib/get-json';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {datasetQuery} from '@/hooks/query-core';
import {roomToday} from '@/lib/room-today';
import SIZE from '@/lib/desk-logic/size-view.js';
import {SIZE_PATH, sizeTitle} from './case-model';
import styles from './Case.module.css';

/** POST the size request; throws the server's words when it refuses. */
export async function readSizeMargin(body, post = fetch) {
  const response = await post(`${ideasBaseUrl()}${SIZE_PATH}`, {method: 'POST', cache: 'no-store',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const out = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof out?.detail === 'string' ? out.detail : `HTTP ${response.status}`);
  return out;
}

export function Drawn({v}) {
  return <div data-testid="size-card" data-margin={v.margin || undefined} data-unit={v.unit || 'lot'}>
    <FactRows rows={v.rows.map(r => ({key: r.key, label: r.label, value: r.value, tone: r.tone && r.tone !== 'mute' ? r.tone : 'calm'}))} label={sizeTitle(v.unit)} />
    <p className={styles.label}>{v.note}</p>
  </div>;
}

/** The selected idea's size view (sizeView) with its margin read when the idea needs one (option selling, futures,
 *  shorts: one request per idea, kept a minute). Owner 12 Nov 2026: shared by this card and the Desk's "Take this?"
 *  summary, so both say the same figures from the same reads (React Query keeps one of each). */
export function useSizeView(size) {
  const budget = useQuery({queryKey: ['orchestrator', '/api/ideas/risk-budget'], staleTime: 60_000, retry: false,
    queryFn: () => getJson(`${ideasBaseUrl()}/api/ideas/risk-budget`, {maxAgeMs: 48_000})});
  const risk = useQuery(datasetQuery('riskDay'));
  const room = roomToday(risk.error ? null : risk.data ?? null);
  const sizing = size?.sizing || null;
  const request = sizing ? SIZE.marginRequest(size) : null;
  const q = useQuery({queryKey: ['orchestrator', SIZE_PATH, request], queryFn: () => readSizeMargin(request),
    enabled: Boolean(request), staleTime: 60_000, retry: false, refetchOnWindowFocus: false});
  // T-2558: a failed margin read is the shared failed-read face with Retry for this read; the rows say "no answer"
  const margin = request ? {data: q.data ?? null, loading: q.isPending, error: q.error ? 'no answer' : ''} : undefined;
  return {v: SIZE.sizeView(sizing, {budget: budget.data ?? null, room, margin}), marginQuery: request ? q : null};
}

/** `size`: the case read's {sizing, option, side, exchange, tradingsymbol, lotSize, entry, stop}. */
export default function SizeCard({size}) {
  const {v, marginQuery: q} = useSizeView(size);
  return <>
    {q?.error ? <ReadError what="Kite's margin for this idea" lastGood={lastGoodText(q.dataUpdatedAt)} onRetry={() => q.refetch()} /> : null}
    <Drawn v={v} />
  </>;
}
