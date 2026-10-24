'use client';
// T-1399 (T-1394 section 2.1; owner 22 Oct ~20:15 "I should be able to see indices prices always on screens ... remove
// repetitive display of the same ... centralised common details to one place so it's visible all the time like alerts"):
// the Market & status panel at the top of the right rail, on every page, never scrolling: session + time left, SHADOW ·
// Kite · data age, the open-risk line (never a P&L figure; click -> Trades) and NIFTY 50, BANK NIFTY, FIN NIFTY, MIDCAP and
// India VIX (last, change %, direction cue, age) from the shell's ONE /api/market/indices poll. The clock is in the
// header, not repeated here. "?" opens the full words of each part (mode, Kite, Kite stream, data source, system health).
import Link from 'next/link';
import {useRef, useState} from 'react';
import {useDismiss} from '../ui/Popover';
import {marketPanelView} from './market-panel';
import LiveValue from '../dashboard/LiveValue';
import {systemHealthLine, systemPillText} from './system-health';
import {WHY, phaseWhy, quoteWhy} from './teaching';
import styles from './Shell.module.css';

const HEALTH_TONE = {ok: 'ok', action: 'act', critical: 'crit', info: 'info'};

export default function MarketPanel({status, now, risk, learn = false}) {
  const v = marketPanelView(status, now, risk);
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const sys = systemHealthLine(status, now);
  const details = open || learn;
  const whyButton = useRef(null), whyPanel = useRef(null);
  useDismiss(open, () => setOpen(false), [whyButton, whyPanel], whyButton);   // the shared popover behaviour
  const ctx = status?.context || null;
  return (
    // one warning line at most (Kite logged out explains stale prices too); the rows tighten to make room, so the panel
    // keeps its height and the Alert box under it never moves
    <section className={styles.mkt} ref={ref} data-testid="market-panel" data-state={v.indices.state} aria-label="Market and status"
      data-warn={v.status.kite.loggedOut || v.indices.warn ? 'true' : undefined}>
      <div className={styles.mktHead}>
        <span className="ui-chip" data-tone={v.session.tone} data-chip="phase" data-phase={v.session.id} title={v.session.title}>{v.session.text}</span>
        {/* the platform health, always visible (the old footer's System pill, owner 23 Oct: no feature removed); opens System */}
        <Link href="/system" prefetch={false} className={`ui-chip ${styles.sys}`} data-chip="system" data-tone={HEALTH_TONE[sys.tone] || 'info'}
          data-short={sys.short} title={sys.text} aria-label={`${sys.text}: open System`}>
          {/* T-1616: a new mark is a new text node (key), so "…" -> "OK" re-centred in the fixed pill is not a layout shift */}
          <span key={systemPillText(sys.short)}>{systemPillText(sys.short)}</span></Link>
      </div>
      <div className={styles.mktStatus} data-testid="market-status">
        {/* fixed slots, so a word that changes length (Kite …, Kite OK; Data 2 s, Data 12 s) never moves its neighbours */}
        <span className={styles.slotMode} data-chip="mode" title={v.status.mode.full}>{v.status.mode.text}</span>
        <span className={`${styles.slotKite} ui-tone`} data-chip="kite" data-tone={v.status.kite.tone} data-long={v.status.kite.long ? 'true' : undefined} title={v.status.kite.full}>{v.status.kite.text}</span>
        <span className={`${styles.slotData} ui-tone`} data-chip="data" data-tone={v.status.data.tone} title={v.status.data.full}>{v.status.data.text}</span>
        <button type="button" ref={whyButton} className={`ui-q ${styles.why}`} data-control="status-why" aria-expanded={details} aria-controls="market-why"
          aria-label="What these mean (mode, Kite, data, stream, system)" onClick={() => setOpen((x) => !x)}>?</button>
      </div>
      <Link href="/personal-trades" prefetch={false} className={styles.mktRisk} data-testid="market-open-risk" data-state={v.risk.state}
        data-tone={v.risk.tone} title={v.risk.title || v.risk.text}>{v.risk.text}</Link>
      <table className={styles.mktTable} data-testid="market-indices" aria-label="Index prices">
        <colgroup><col className={styles.cName} /><col className={styles.cLast} /><col className={styles.cChg} /><col className={styles.cAge} /></colgroup>
        <tbody>
          {v.indices.rows.map((r) => (
            <tr key={r.name} data-index={r.name} data-age-state={r.ageState} title={r.title || undefined}>
              <th scope="row">{r.name}</th>
              {/* a new price cues up / down for 400 ms (the Dashboard tiles' tick, T-584); T-1616: each value in a .cell span (no shift when it gains a digit) */}
              <LiveValue as="td" className={styles.num} value={r.lastValue}><span className={styles.cell}>{r.last}</span></LiveValue>
              <td className={`${styles.num} ui-tone`} data-tone={r.tone}><span className={styles.cell}>{r.change}</span></td>
              <td className={styles.age} data-age-tone={r.ageTone} title={r.ageTitle || undefined}><span className={styles.cell}>{r.age}</span></td>
            </tr>
          ))}
        </tbody>
      </table>
      {v.indices.warn && !v.status.kite.loggedOut ? <p className={styles.mktWarn} role="status" data-testid="market-warn" title={v.indices.warnTitle}>{v.indices.warn}</p> : null}
      {v.status.kite.loggedOut ? <p className={styles.mktWarn} data-tone="crit" role="status" data-testid="kite-warn"
        title="Kite logged out: prices stop updating. Log in on System › Kite (the live PC only).">
        Log in to Kite: <Link href="/system?view=settings" prefetch={false}>System › Kite</Link></p> : null}
      {details ? (
        <div id="market-why" ref={whyPanel} className={styles.mktWhy} role="note" data-testid="market-why">
          <p><b>Mode.</b> {v.status.mode.full}. {WHY.mode}</p>
          <p><b>Kite.</b> {v.status.kite.full}. {learn ? `${WHY.kite} ${quoteWhy(ctx?.staleSeconds ?? null)}` : ''}</p>
          <p data-chip="ws"><b>Kite stream.</b> {v.status.ws.title}</p>
          <p><b>Data.</b> {v.status.data.full || 'All data families read from Kite.'}{learn ? ` ${WHY.data}` : ''}</p>
          <p data-testid="market-why-system"><b>System.</b> <Link href="/system" prefetch={false}>{sys.text}</Link></p>
          {learn && v.session.phase ? <p><b>Session.</b> {phaseWhy(v.session.phase, ctx)}</p> : null}
        </div>
      ) : null}
    </section>
  );
}
