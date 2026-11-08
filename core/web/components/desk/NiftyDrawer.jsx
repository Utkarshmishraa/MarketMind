'use client';
// T-1601: the "Favoured side" KPI's drawer in the React Desk: the context line and its age (desk-model.js
// niftyContextCard), the NIFTY bias (desk-watch.js view, GET /desk/watch), the context details and why. Read-only context,
// not a signal: nothing here places an order, raises an alert or changes an idea.
import FactRows from '@/components/ui/FactRows';
import {factLabel, factValue} from '@/lib/ui-core/fact-format.js';
import {M, WATCH} from './desk-core';
import {useDeskLive} from './DeskLive';
import styles from './Review.module.css';

export const niftyFactRows = list => list.map(([k, v, tone], i) => ({key: `${k}-${i}`, label: factLabel(k), value: factValue(v), tone: tone === 'warn' ? 'act' : tone || 'calm'}));
export const niftyAgeText = age => age ? (age.closed ? age.text : `${age.text} old${age.stale ? ` · ${factValue('STALE')}` : ''}`) : '';

function Bias({v}) {
  const b = v.bias;
  return (
    <section data-testid="nifty-bias" data-state={b.state} data-tone={b.tone}>
      <h4>{b.text}</h4>
      {b.sub ? <p className={styles.note}>{b.sub}</p> : null}
      {b.why ? <p className={styles.note}>{b.why}</p> : null}
      <p className={styles.note}>{WATCH.WATCH_NOTE}</p>
    </section>
  );
}

export default function NiftyDrawer() {
  const live = useDeskLive();
  if (!live) return null;
  const {reads, desk, now} = live;
  const card = M.niftyContextCard(reads.niftyCtx, {now, receivedAt: reads.at.niftyCtx || null, error: reads.niftyCtxError, phase: desk.phase});
  const age = niftyAgeText(card.age);
  // T-1607: a failed refresh keeps the last answer, marked "last answer (refresh failed)" (desk-watch.js afterFailure)
  const watch = reads.err.watch ? (reads.watch ? WATCH.view(WATCH.afterFailure(reads.watch, reads.err.watch)) : WATCH.errorView(reads.err.watch)) : WATCH.view(reads.watch);
  return (
    <div className={styles.sec} data-testid="nifty-context" data-state={card.state}>
      <p data-testid="nifty-context-line" title={`${card.line}${card.detail ? ` · ${card.detail}` : ''} (read-only; context, not a signal)`}>
        {card.line}{age ? <span className={card.age.stale ? styles.stale : styles.note}>{` ${age}`}</span> : null}</p>
      {card.notice ? <p className={styles.banner}>{card.notice.text}</p> : null}
      <Bias v={watch} />
      {card.detail ? <p className={styles.note}>{card.detail}</p> : null}
      {card.sections.map(s => <section key={s.id} data-section={s.id}><h4>{s.title}</h4>
        <FactRows rows={niftyFactRows(s.rows.map(([k, v, tone, labelTag]) => [k, labelTag ? `${labelTag}: ${v.slice(labelTag.length).replace(/^:\s*/, '')}` : v, tone]))} />
        {(s.notes || []).map((n, i) => <p key={i} className={styles.note}>{n}</p>)}</section>)}
      <p className={styles.note}>Read-only context. Single live source: Kite. Nothing here places an order, raises an alert or changes an idea.</p>
      {card.why ? <p className={styles.note}>{card.why}</p> : null}
    </div>
  );
}
