'use client';
// T-2507 / T-2509 W (design 8.1 / 8.2 Desk): the selected idea's Size card, "Money needed per lot": what 1 lot needs, what
// it risks to the stop, how many lots your cash (option buying) or margin (option selling, futures, shorts) covers and
// how many today's room allows. Limits only: the app never suggests or sets a size. Every figure is
// lib/desk-logic/size-view.js sizeView (the idea's server sizing, the one Kite cash reader, the served Room today); this
// file draws it. Margin is read for the SELECTED idea only (this card), through the server's Kite margin calculation
// (POST risk-budget/size under the Orchestrator API, through the Desk's one URL rule deskApi): a read of information;
// it places, modifies or cancels no order.
import {useQuery} from '@tanstack/react-query';
import FactRows from '@/components/ui/FactRows';
import ReadError from '@/components/ui/ReadError';
import {lastGoodText} from '@/lib/read-failure';
import {M, SIZE, deskApi} from './desk-core';
import styles from './Desk.module.css';

export const SIZE_PATH = '/risk-budget/size';   // under the Desk's API_BASE (lib/desk-logic/desk-sources.js)

/** The idea's segment facts for its margin read (segment-generic: kind and side from the idea, never assumed). */
export function sizeSubject(row) {
  const s = row?.src || {};
  const idea = (row?.kind === 'idea' ? row.idea : s.idea) || {};
  const lv = row?.kind === 'idea' ? M.levelsOfItem(s, row.idea) : {entry: idea.entry, stop: idea.stop, c: idea.contract};
  const c = lv.c || null, p = s.payload || {};
  const sd = M.ideaSideOf(s, {...idea, contract: c});
  return {option: sd.option, side: sd.side, exchange: c?.exchange || p.exchange || idea.exchange || s.exchange || null,
    tradingsymbol: c?.tradingsymbol || p.tradingsymbol || idea.tradingsymbol || s.tradingsymbol || null,
    lotSize: Number(c?.lot_size || s.liquidity?.lot_size || idea.lot_size) || null, entry: lv.entry, stop: lv.stop};
}

/** POST the size request; throws the server's words when it refuses. */
export async function readSizeMargin(body, post = fetch) {
  const response = await post(deskApi(SIZE_PATH), {method: 'POST', cache: 'no-store',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const out = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof out?.detail === 'string' ? out.detail : `HTTP ${response.status}`);
  return out;
}

function Drawn({v}) {
  return <div data-testid="size-card" data-margin={v.margin || undefined}>
    <FactRows rows={v.rows.map(r => ({key: r.key, label: r.label, value: r.value, tone: r.tone && r.tone !== 'mute' ? r.tone : 'calm'}))} label="Money needed per lot" />
    <p className={styles.label}>{v.note}</p>
  </div>;
}

/** Option selling, futures, shorts: the selected idea's margin read (one request per idea, kept a minute). */
function MarginSizeCard({request, sizing, budget, room}) {
  const q = useQuery({queryKey: ['orchestrator', SIZE_PATH, request], queryFn: () => readSizeMargin(request),
    staleTime: 60_000, retry: false, refetchOnWindowFocus: false});
  // T-2558: a failed margin read is the shared failed-read face with Retry for this read; the rows say "no answer"
  // (never the raw reason, an HTTP code or an exception name)
  const margin = {data: q.data ?? null, loading: q.isPending, error: q.error ? 'no answer' : ''};
  return <>
    {q.error ? <ReadError what="Kite's margin for this idea" lastGood={lastGoodText(q.dataUpdatedAt)} onRetry={() => q.refetch()} /> : null}
    <Drawn v={SIZE.sizeView(sizing, {budget, room, margin})} />
  </>;
}

export default function SizeCard({row, budget, room}) {
  const sizing = row?.src?.sizing || null;
  const request = sizing ? SIZE.marginRequest(sizeSubject(row)) : null;
  if (request) return <MarginSizeCard request={request} sizing={sizing} budget={budget} room={room} />;
  return <Drawn v={SIZE.sizeView(sizing, {budget, room})} />;
}
