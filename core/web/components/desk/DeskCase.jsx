'use client';
// T-1574: the selected row's case header in React (the old Desk's compact ticket, T-1348 / T-1480): line 1 contract,
// side, status, horizon (the expiry) and at most two warnings (+n); T-2507: only the stop (with the loss at it) and how
// far the price is from it (entry, targets and the price now are the Trade levels card's); the advisory guard / chase
// sentences; line 2 the quote age, the Kite symbol with Copy, Open Kite (where YOU place the order), Quick view (the
// shell's one Contract quick view), why?, the Past results chip and the decision buttons.
// Every word is desk-view.js caseHead / ticketOf on desk-model.js caseSteps. Decision support only: the buttons record a
// decision through the same endpoints as the old Desk; nothing is ordered.
import {useState} from 'react';
import CopyKiteSymbol from '@/components/personal/CopyKiteSymbol';
import {M, contractOf} from './desk-core';
import {alertChartHref} from '@/lib/alert-chart-link';
import {hasChart, useDeskChartOpen} from './DeskChart';
import {Chip} from './DeskList';
import StepActions from './StepActions';
import styles from './Desk.module.css';

/** Part 9 (owner 4 Nov 2026: alerts open their chart): the selected row's Charts link through the one alert link
 *  (lib/alert-chart-link.js): its contract (or stock), strike, expiry, timeframe, the alert's day and time (centred and
 *  marked there) and the idea's levels. null when the row has no symbol or time. */
export function caseChartHref(row) {
  if (!row) return null;
  const src = row.src || {};
  const p = src.payload || {};
  const lv = row.kind === 'idea' ? M.levelsOfItem(src, row.idea) : null;
  const c = lv?.c || src.idea?.contract || p.contract || null;
  const at = src.event_at || src.received_at || (row.sortAt ? new Date(row.sortAt).toISOString() : null);
  return alertChartHref({symbol: c?.underlying || p.symbol || row.idea?.symbol || src.symbol || row.symbol, contract: c?.tradingsymbol || row.symbol,
    exchange: c?.exchange || row.exchange, strike: c?.strike, optionType: c?.option_type || c?.instrument_type, expiry: c?.expiry,
    timeframe: row.idea?.timeframe || p.timeframe, at, what: `${row.test ? 'TEST ' : ''}${String(p.event_type || 'alert')}`.toLowerCase(),
    entry: lv?.entry, stop: lv?.stop, t1: lv?.targets?.[0], t2: lv?.targets?.[1]});
}

/** T-2642 (owner mandate Part 4.1-4.2): the entry's confirmation block, stored with the idea at signal time: its summary
 *  (how many independent groups confirm), the entry trigger, one line per indicator group with its one verdict, what
 *  contradicts and which data was missing or stale. Words from lib/desk-logic/confirmation-view.js; information only. */
export function ConfirmationBlock({c}) {
  return (
    <details className={styles.note} data-testid="case-confirmation">
      <summary data-field="summary">{c.summary || 'Confirmation'}</summary>
      {c.trigger ? <p data-field="trigger">{c.trigger}</p> : null}
      {c.groups.length ? <ul aria-label="Indicator groups" data-field="groups">
        {c.groups.map(g => <li key={g.id} data-verdict={g.verdict}><Chip text={`${g.label}: ${g.word}`} tone={g.tone} title={g.text} /> {g.text}</li>)}
      </ul> : null}
      {c.contradictions.length ? <p data-field="contradictions">Against the card: {c.contradictions.join(' · ')}</p> : null}
      {c.missing.length ? <p data-field="missing">No data: {c.missing.join(' · ')}</p> : null}
      {c.stale.length ? <p data-field="stale">Stale: {c.stale.join(' · ')}</p> : null}
    </details>
  );
}

export default function DeskCase({row, head, steps, readOnly, actions, test = false, onBack = null}) {
  const openChart = useDeskChartOpen(test);   // T-1601: the quick view, or the drawer chart for a TEST row / a row with no contract
  const [whyOpen, setWhyOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const decision = steps.find(s => s.id === 'decision');
  const qv = !row.test && !test ? contractOf(row) : null;
  const chartHref = caseChartHref(row);
  return (
    <section className={styles.case} role="region" aria-label={`Selected: ${head.name}`} data-testid="desk-case" data-case={row.key}
      data-age={head.age.state} data-gone={head.gone || undefined} data-test={head.test || undefined}>
      <div className={styles.l1} data-testid="case-line1">
        {onBack ? <button type="button" className="ui-btn" data-testid="desk-phone-back" onClick={onBack}>‹ Back</button> : null}
        <h2 data-field="instrument">{head.name}</h2>
        {head.side ? <span className={styles.side} data-field="direction" data-side={head.side.side}>{head.side.glyph} <strong>{head.side.label}</strong></span>
          : <span data-field="direction">{head.direction}</span>}
        <Chip text={head.status.text} tone={head.status.tone} data-field="status" />
        {head.horizon ? <Chip text={head.horizon.text} tone={head.horizon.tone || 'mute'} title={head.horizon.tip} data-field="horizon" /> : null}
        {head.kind ? <span className={styles.state} data-field="kind">{head.kind}</span> : null}
        {head.naChip ? <Chip text={head.naChip.text} tone="mute" title={head.naChip.tip} testid="na-chip" /> : null}
        {head.warnings.map(w => <Chip key={w.text} text={w.text} tone={w.tone} title={w.tip} testid={w.testid} data-field="warning" />)}
        {head.more.length ? <button type="button" className="ui-chip" data-tone="mute" data-testid="more-warnings" aria-expanded={moreOpen} aria-label={`${moreOpen ? 'Hide' : 'Show'} ${head.more.length} more warnings`}
          title={head.more.map(n => (n.tip ? `${n.text}: ${n.tip}` : n.text)).join(' · ')} onClick={() => setMoreOpen(o => !o)}>+{head.more.length}</button> : null}
        {moreOpen ? head.more.map(w => <Chip key={w.text} text={w.text} tone={w.tone} title={w.tip} testid={w.testid} />) : null}
        {head.test ? <Chip text="TEST" tone="test" /> : null}
      </div>
      <ul className={styles.levels} aria-label="Stop" data-testid="case-levels">
        {head.cells.map((c, i) => (
          <li key={`${c.field}-${i}`} className={styles.lvl} data-field={c.field} data-kind={c.kind} data-state={c.state || undefined} title={c.title} aria-label={`${c.label} ${c.value}${c.sub ? ` ${c.sub}` : ''}`}>
            <span className={styles.lvlk}>{c.kind === 'stop' ? '◆ ' : c.kind === 'target' ? '┆ ' : ''}{c.label}</span>
            <span className={styles.lvlv} data-act={c.act?.value || undefined}>{c.value}</span>
            {c.keepSub && c.sub ? <span className={styles.lvls} data-act={c.act?.sub || undefined}>{c.sub}</span> : null}
          </li>
        ))}
      </ul>
      {head.paperNote ? <p className={styles.note} role="status" data-testid="paper-only-note">{head.paperNote}</p> : null}
      {head.guardNote ? <p className={styles.note} role="status" data-testid="guard-note"><strong aria-hidden="true">⚠ </strong>{head.guardNote} · <span className={styles.advisory}>{head.advisory}</span></p> : null}
      {head.chaseNote ? <p className={styles.note} role="status" data-testid="chase-note" data-tone={head.chaseNote.tone}>{head.chaseNote.tone === 'act' ? <strong aria-hidden="true">⚠ </strong> : null}{head.chaseNote.text} · <span className={styles.advisory}>{head.advisory}</span></p> : null}
      {head.confirmation ? <ConfirmationBlock c={head.confirmation} /> : null}
      <div className={styles.l2} data-testid="case-line2">
        {head.age.text ? <span className={styles.state} data-field="age" data-state={head.age.state} title={head.age.title || undefined}>{head.age.text}</span> : null}
        {readOnly ? <Chip text="READ-ONLY" tone="mute" title="This screen is read-only (phone or LAN): no acknowledge, snooze, approve or reject here; act on the desk PC." /> : null}
        {head.symbol ? <CopyKiteSymbol symbol={head.symbol} exchange={head.exchange} /> : null}
        {head.kite ? <a className="ui-btn" href="https://kite.zerodha.com/" target="_blank" rel="noopener noreferrer" aria-label="Open Kite (you place the order)"
          title="Opens Kite in a new tab, where YOU place the order. Nothing is pre-filled; MarketMind places no orders.">Open Kite</a> : null}
        {hasChart(row) ? <button type="button" className="ui-btn" data-quick-view="desk" title={qv ? 'Contract quick view in the app: chart, price, rule and your levels (key F; Esc closes)' : 'Chart (key F), reference only: opens in the drawer; Esc closes it'}
          onClick={ev => { ev.stopPropagation(); openChart(row); }}>{qv ? 'Quick view' : 'Chart'}</button> : null}
        {chartHref ? <a className="ui-btn" href={chartHref} data-testid="case-alert-chart" title="Opens Charts on this contract at the alert time (centred and marked), with the idea's levels">Chart at the alert ›</a> : null}
        {head.why ? <button type="button" className="ui-btn" aria-expanded={whyOpen} title={head.why.label} aria-label={head.why.label} onClick={() => setWhyOpen(o => !o)}>why?</button> : null}
        {head.past ? <Chip text={head.past.text} tone={head.past.tone} title={head.past.tip} aria-label={head.past.label} data-field="past-results" data-stale={head.past.stale || undefined} /> : null}
        {decision && decision.actions.length ? <span className={styles.decision} role="group" aria-label="Your decision (recorded only; nothing is ordered)" data-testid="case-decision">
          <span className={styles.state}>recorded only</span>
          <StepActions step={decision} row={row} actions={actions} />
        </span> : null}
      </div>
      {whyOpen && head.why ? <p className={styles.why} data-testid="why-text">{head.why.label}. {head.why.text}</p> : null}
    </section>
  );
}
