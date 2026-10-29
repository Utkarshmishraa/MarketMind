'use client';
// T-1574: the selected row's case header in React (the old Desk's compact ticket, T-1348 / T-1480): line 1 contract,
// side, status, horizon and at most two warnings (+n), the levels inline with the act-now facts (stop, loss at the stop,
// distance), the advisory guard / chase sentences, line 2 the quote age, the Kite symbol with Copy, Open Kite (where YOU
// place the order), Quick view (the shell's one Contract quick view), why?, the measured edge and the decision buttons.
// T-2322: an option card adds one line placing its strike and underlying stop against today's OI walls (OptionWallsLine).
// Every word is desk-view.js caseHead / ticketOf on desk-model.js caseSteps. Decision support only: the buttons record a
// decision through the same endpoints as the old Desk; nothing is ordered.
import {useState} from 'react';
import CopyKiteSymbol from '@/components/personal/CopyKiteSymbol';
import {contractOf} from './desk-core';
import {hasChart, useDeskChartOpen} from './DeskChart';
import {Chip} from './DeskList';
import StepActions from './StepActions';
import OptionWallsLine from './OptionWallsLine';
import styles from './Desk.module.css';

export default function DeskCase({row, head, steps, readOnly, actions, test = false, onBack = null, now = Date.now(), staleAfterS = null, learn = false}) {
  const openChart = useDeskChartOpen(test);   // T-1601: the quick view, or the drawer chart for a TEST row / a row with no contract
  const [whyOpen, setWhyOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const decision = steps.find(s => s.id === 'decision');
  const qv = !row.test && !test ? contractOf(row) : null;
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
        {head.more.length ? <button type="button" className="ui-chip" data-tone="mute" data-testid="more-warnings" aria-expanded={moreOpen}
          title={head.more.map(n => (n.tip ? `${n.text}: ${n.tip}` : n.text)).join(' · ')} onClick={() => setMoreOpen(o => !o)}>+{head.more.length}</button> : null}
        {moreOpen ? head.more.map(w => <Chip key={w.text} text={w.text} tone={w.tone} title={w.tip} testid={w.testid} />) : null}
        {head.test ? <Chip text="TEST" tone="test" /> : null}
      </div>
      <ul className={styles.levels} aria-label="Levels" data-testid="case-levels">
        {head.cells.map((c, i) => (
          <li key={`${c.field}-${i}`} className={styles.lvl} data-field={c.field} data-kind={c.kind} data-state={c.state || undefined} title={c.title} aria-label={`${c.label} ${c.value}${c.sub ? ` ${c.sub}` : ''}`}>
            <span className={styles.lvlk}>{c.kind === 'stop' ? '◆ ' : c.kind === 'target' ? '┆ ' : ''}{c.label}</span>
            <span className={styles.lvlv} data-act={c.act?.value || undefined}>{c.value}</span>
            {c.keepSub && c.sub ? <span className={styles.lvls} data-act={c.act?.sub || undefined}>{c.sub}</span> : null}
          </li>
        ))}
      </ul>
      {head.paperNote ? <p className={styles.note} role="status" data-testid="paper-only-note">{head.paperNote}</p> : null}
      {head.guardNote ? <p className={styles.note} role="status" data-testid="guard-note"><strong>⚠ </strong>{head.guardNote} · <span className={styles.advisory}>{head.advisory}</span></p> : null}
      {head.chaseNote ? <p className={styles.note} role="status" data-testid="chase-note" data-tone={head.chaseNote.tone}>{head.chaseNote.tone === 'act' ? <strong>⚠ </strong> : null}{head.chaseNote.text} · <span className={styles.advisory}>{head.advisory}</span></p> : null}
      {/* T-2322: where an option's strike and underlying stop sit against today's OI walls (context only, lib/option-context.js) */}
      {test ? null : <OptionWallsLine row={row} now={now} staleAfterS={staleAfterS} learn={learn} />}
      <div className={styles.l2} data-testid="case-line2">
        {head.age.text ? <span className={styles.state} data-field="age" data-state={head.age.state} title={head.age.title || undefined}>{head.age.text}</span> : null}
        {readOnly ? <Chip text="READ-ONLY" tone="mute" title="This screen is read-only (phone or LAN): no acknowledge, snooze, approve or reject here; act on the desk PC." /> : null}
        {head.symbol ? <CopyKiteSymbol symbol={head.symbol} exchange={head.exchange} /> : null}
        {head.kite ? <a className="ui-btn" href="https://kite.zerodha.com/" target="_blank" rel="noopener noreferrer" aria-label="Open Kite (you place the order)"
          title="Opens Kite in a new tab, where YOU place the order. Nothing is pre-filled; MarketMind places no orders.">Open Kite</a> : null}
        {hasChart(row) ? <button type="button" className="ui-btn" data-quick-view="desk" title={qv ? 'Contract quick view in the app: chart, price, MIA and your levels (key F; Esc closes)' : 'Chart (key F), reference only: opens in the drawer; Esc closes it'}
          onClick={ev => { ev.stopPropagation(); openChart(row); }}>{qv ? 'Quick view' : 'Chart'}</button> : null}
        {head.why ? <button type="button" className="ui-btn" aria-expanded={whyOpen} title={head.why.label} aria-label={head.why.label} onClick={() => setWhyOpen(o => !o)}>why?</button> : null}
        {head.measured ? <Chip text={head.measured.text} tone={head.measured.tone} title={head.measured.tip} aria-label={head.measured.label} data-field="measured" data-verdict={head.measured.verdict} /> : null}
        {decision && decision.actions.length ? <span className={styles.decision} role="group" aria-label="Your decision (recorded only; nothing is ordered)" data-testid="case-decision">
          <span className={styles.state}>recorded only</span>
          <StepActions step={decision} row={row} actions={actions} />
        </span> : null}
      </div>
      {whyOpen && head.why ? <p className={styles.why} data-testid="why-text">{head.why.label}. {head.why.text}</p> : null}
    </section>
  );
}
