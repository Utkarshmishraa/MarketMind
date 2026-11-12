'use client';
// T-2524: the header's Status popover body (T-3410, owner 12 Nov 2026: what left the header row lives here, once): Prices
// and capture with the Kite stream (WS) line, Ready (System › Health), Open risk (Trades), the prices warning, and the
// session in full words. Loaded only when the popover opens (StatusChips), so the long teaching texts, the WS words and the
// stream read are not in the shell every page downloads first. Learn mode adds the teaching notes.
import Link from 'next/link';
import {wsView} from './ws-view';
import {useDataset} from '@/hooks/query-core';
import {OPEN_RISK_HREF} from '@/lib/open-risk';
import {WHY, phaseWhy, quoteWhy} from './teaching';
import styles from './Shell.module.css';

/** The Prices line with the Kite stream (WS) in words. T-1928: the WS state is read only while this line is shown (the
 *  shellStream dataset, polled while mounted), never on a page load: the read waited 3 s on every page whenever the
 *  collector rests. The last answer stays through a failed read. T-2523: while the board's header.data (the shell's health
 *  read) says capture RESTING the stream is not read at all: it rests, and says why at once; while that read is still on
 *  its way the stream waits for it. */
function DataWhy({data, learn, rest, boardPending}) {
  const q = useDataset('shellStream', {enabled: !rest && !boardPending});
  const ws = wsView(q.data ?? (q.isError ? null : undefined), rest);
  return (
    <span className={styles.popRow} data-chip="data" data-tone={data.tone}>
      <b>Prices</b><span className="ui-tone" data-tone={data.tone} data-testid="status-data">{data.text}</span>
      <span className={styles.popLine} data-chip="ws">{data.title}. {ws.title}.{learn ? ` ${WHY.data}` : ''}</span>
    </span>
  );
}

/** Why capture rests, from the board's header.data the shell reads (/api/shell/health), or null when it does not. */
const restOf = (status) => {
  const d = status?.operations?.header?.data;
  return d?.capture === 'RESTING' ? (d.capture_reason || 'the collector rests until the morning start') : null;
};

/** The popover's rows; `v` = the header's view (market-panel.js marketPanelView). */
export default function MarketWhy({v, status, learn}) {
  const ctx = status?.context || null;
  return (
    <>
      <DataWhy data={v.data} learn={learn} rest={restOf(status)} boardPending={status?.operationsPending === true} />
      <span className={styles.popRow} data-chip="ready" data-testid="market-why-ready" data-state={v.ready.state}>
        <b>Ready</b><Link href="/system" prefetch={false} className="ui-tone" data-tone={v.ready.tone}>{v.ready.state === 'pending' ? '…' : v.ready.word} ›</Link>
        <span className={styles.popLine}>{v.ready.title}</span>
      </span>
      <span className={styles.popRow} data-chip="risk" data-testid="market-open-risk" data-state={v.risk.state}>
        <b>Open risk</b><Link href={v.risk.href || OPEN_RISK_HREF} prefetch={false} className="ui-tone" data-tone={v.risk.tone}>{v.risk.text} ›</Link>
        {v.risk.title ? <span className={styles.popLine}>{v.risk.title}</span> : null}
      </span>
      {v.indices.warnTitle ? <span className={styles.popRow}><b>Index prices</b><span className={styles.popLine}>{v.indices.warnTitle}</span></span> : null}
      <span className={styles.popRow}><b>Session</b><span className={styles.popLine}>{v.session.title || v.session.text}{learn && v.session.phase ? ` ${phaseWhy(v.session.phase, ctx)}` : ''}</span></span>
      {learn ? <span className={styles.popRow}><b>Kite</b><span className={styles.popLine}>{WHY.kite} {quoteWhy(ctx?.staleSeconds ?? null)}</span></span> : null}
    </>
  );
}
