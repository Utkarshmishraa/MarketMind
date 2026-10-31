'use client';
// T-2524: the Market & status strip's details (the "?" or Learn mode): what each part means and where it comes from,
// with the Kite stream (WS) line. Loaded only when the details open (MarketPanel), so the long teaching texts, the WS
// words and the stream read are not in the shell every page downloads first.
import Link from 'next/link';
import {wsView} from './ws-view';
import {useDataset} from '@/hooks/query-core';
import {OPEN_RISK_HREF} from '@/lib/open-risk';
import {WHY, phaseWhy, quoteWhy} from './teaching';

/** The details' Data line with the Kite stream (WS) in words. T-1928: the WS state is read only while this line is
 *  shown (the shellStream dataset, polled while mounted), never on a page load: the read waited 3 s on every page
 *  whenever the collector rests. The last answer stays through a failed read. T-2523: while the board's header.data
 *  (the shell's health read) says capture RESTING the stream is not read at all: it rests, and says why at once; while
 *  that read is still on its way the stream waits for it. */
function DataWhy({title, learn, rest, boardPending}) {
  const q = useDataset('shellStream', {enabled: !rest && !boardPending});
  const ws = wsView(q.data ?? (q.isError ? null : undefined), rest);
  return <p data-chip="ws"><b>Data.</b> {title}. {ws.title}.{learn ? ` ${WHY.data}` : ''}</p>;
}

/** Why capture rests, from the board's header.data the shell reads (/api/shell/health), or null when it does not. */
const restOf = (status) => {
  const d = status?.operations?.header?.data;
  return d?.capture === 'RESTING' ? (d.capture_reason || 'the collector rests until the morning start') : null;
};

/** The details' lines; `v` = the strip's view (market-panel.js marketPanelView). */
export default function MarketWhy({v, status, learn}) {
  const ctx = status?.context || null;
  return (
    <>
      <p><b>Session.</b> {v.session.title || v.session.text}{learn && v.session.phase ? ` ${phaseWhy(v.session.phase, ctx)}` : ''}</p>
      <p><b>Kite.</b> {v.kite.full}.{learn ? ` ${WHY.kite} ${quoteWhy(ctx?.staleSeconds ?? null)}` : ''}</p>
      <DataWhy title={v.data.title} learn={learn} rest={restOf(status)} boardPending={status?.operationsPending === true} />
      <p data-testid="market-why-ready"><b>Ready.</b> <Link href="/system" prefetch={false}>{v.ready.title}</Link></p>
      <p><b>Open risk.</b> <Link href={OPEN_RISK_HREF} prefetch={false}>{v.risk.title || v.risk.text}</Link></p>
      {v.indices.warnTitle ? <p><b>Prices.</b> {v.indices.warnTitle}</p> : null}
    </>
  );
}
