'use client';
// T-1601: the "Favoured side" KPI's drawer in the React Desk: the context line and its age (desk-model.js
// niftyContextCard), the NIFTY bias with the rule's contract, its truth checks and the Market Insight cross-check
// (desk-watch.js view, GET /desk/watch), the context details and why; T-2507: the day's NIFTY plan is a link to the
// Dashboard (its one home). Read-only context, not a signal: nothing here places an order, raises an alert or changes an idea.
import FactRows from '@/components/ui/FactRows';
import {factLabel, factValue} from '@/lib/ui-core/fact-format.js';
import {M, WATCH} from './desk-core';
import {useDeskLive} from './DeskLive';
import styles from './Review.module.css';

export const niftyFactRows = list => list.map(([k, v, tone], i) => ({key: `${k}-${i}`, label: factLabel(k), value: factValue(v), tone: tone === 'warn' ? 'act' : tone || 'calm'}));
export const niftyStatusFacts = list => list.map(row => ({...row, label: factLabel(row.label), value: factValue(row.value)}));
export const niftyAgeText = age => age ? (age.closed ? age.text : `${age.text} old${age.stale ? ` · ${factValue('STALE')}` : ''}`) : '';

function Bias({v}) {
  const b = v.bias, c = v.contract;
  return (
    <section data-testid="nifty-bias" data-state={b.state} data-tone={b.tone}>
      <h4>{b.text}{v.checks ? <span className={styles.note}>{` · ${WATCH.chipChecksText(v.checks)}`}</span> : null}</h4>
      {b.sub ? <p className={styles.note}>{b.sub}</p> : null}
      {v.indexNone ? <p className={styles.note} title={v.indexNone.title} data-testid="nifty-index-none">{v.indexNone.text}</p> : null}
      {c ? <div className={styles.contract} data-verified={String(c.verified)} data-testid="nifty-rule-contract">
        <p className={styles.note}>{c.line}</p>
        <p className={styles.note}>{c.risk}</p>
        <p className={styles.note}>{c.label}</p>
        {c.checks.length ? <><h4>Truth checks (fail closed)</h4><FactRows rows={niftyStatusFacts(c.checks.map((x, i) => ({key: `${x.name}-${i}`, label: `${x.name} ${x.status}`, value: x.detail, tone: x.tone === 'mute' ? 'calm' : x.tone})))} /></> : null}
        {c.insight ? <><h4>{c.insight.head}</h4><FactRows rows={niftyStatusFacts(c.insight.items.map((x, i) => ({key: `${x.name}-${i}`, label: `${x.name} ${x.status}`, value: x.text, tone: x.tone === 'mute' ? 'calm' : x.tone})))} /><p className={styles.note}>{c.insight.label}</p></> : null}
      </div> : null}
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
      {/* T-2507: the day's NIFTY plan lives on the Dashboard; the Desk places each idea against it (Against the plan) */}
      <p className={styles.note} data-testid="desk-nifty-plan-link"><a href="/dashboard">Today's NIFTY plan: see Dashboard ›</a></p>
      {card.detail ? <p className={styles.note}>{card.detail}</p> : null}
      {card.sections.map(s => <section key={s.id} data-section={s.id}><h4>{s.title}</h4>
        <FactRows rows={niftyFactRows(s.rows.map(([k, v, tone, labelTag]) => [k, labelTag ? `${labelTag}: ${v.slice(labelTag.length).replace(/^:\s*/, '')}` : v, tone]))} />
        {(s.notes || []).map((n, i) => <p key={i} className={styles.note}>{n}</p>)}</section>)}
      <p className={styles.note}>Read-only context. Single live source: Kite. Nothing here places an order, raises an alert or changes an idea.</p>
      {card.why ? <p className={styles.note}>{card.why}</p> : null}
    </div>
  );
}
