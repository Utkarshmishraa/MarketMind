'use client';
// Owner 11 Nov 2026 ("Trades used to show more information"), owner 12 Nov 2026 ("I want that box back; so much text on
// open position, make it look more informative"): the open trade file's figures, drawn from the open row's `file` block
// (core/trades/view_file.py: every figure is the trades service's). The Targets & stop card is the old price ladder
// (price-ladder.js) with the profit steps on its rungs; the money at the stop is a tile with a trade R bar; the plan,
// the time facts and the broker GTT are chips; the events and how the money is counted sit folded at the bottom. Every
// long sentence is behind its ?. Presentation only: nothing here places or changes an order.
import StatTile from '@/components/ui/StatTile';
import {gttWords} from '@/lib/plain-words';
import carry from '@/lib/carry-words';
import {eventName} from '@/lib/personal-trades';
import {istClock} from '@/lib/ist-format';
import {sentenceMoney, signedNumber} from '@/lib/ui-core/money.js';
import {priceLadder, rGauge} from './price-ladder';
import {DASH, price, whenText} from './trades-words';
import styles from './Trades.module.css';
import {Chip} from '@/components/ui';
import Icon from '@/components/ui/Icon';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
// the time facts send the MIS square-off as "HH:MM" (shared/contracts/option_facts.py) and the plan exit as an IST ISO time
const clockOf = v => (/^\d{2}:\d{2}$/.test(String(v || '')) ? String(v) : istClock(v));
// whole rupees, signed, in the narrow ladder (the paise are in the tiles)
const whole = v => (isNum(v) ? sentenceMoney(v, {sign: true}) : '');
const moneyTone = v => (!isNum(v) || Math.round(v) === 0 ? undefined : v > 0 ? 'up' : 'down');

function rungTitle(r, now) {
  if (r.missing) return `${r.label}: ${r.note}`;
  if (r.reachedAt) return `${r.label}: reached ${whenText(r.reachedAt, now)}`;
  if (r.moved) return `${r.label}: moved${isNum(r.moved.from) ? ` from ${price(r.moved.from)}` : ''} at ${whenText(r.moved.at, now)}${r.moved.who ? ` (${r.moved.who})` : ''}`;
  return r.kind === 'target' ? `${r.label}: still to come` : r.label;
}

/** The old Targets & stop card: the price ladder, highest first, and your stop moves under it. */
export function TargetsCard({row, now}) {
  const lad = priceLadder(row);
  const moves = Array.isArray(row.file?.stop_moves) ? row.file.stop_moves : [];
  // T-3933 (live 17 Nov: Net / lot filled for Target 1-3, empty for Target 4..12): the column is drawn when every
  // target on the ladder has its net per lot (the service's profit steps), never half filled; without it for some
  // target the column is left out
  const has = r => r.netPerLot != null;
  const targetRungs = lad.rungs.filter(r => r.kind === 'target' && !r.missing);
  const net = targetRungs.length ? targetRungs.every(has) : lad.rungs.some(has);
  const steps = lad.rungs.filter(r => r.kind === 'step');   // UI spec TO8: the per-lot milestones behind a fold
  const rung = r => <div key={r.key} role="row" className={styles.ladderRow} data-kind={r.kind} data-missing={r.missing ? 'true' : undefined}
    data-reached={r.reachedAt ? 'true' : undefined} data-testid={`ladder-${r.key}`} title={rungTitle(r, now)}>
    <span className={styles.rLabel} role="cell"><span className={styles.rung} aria-hidden="true" />{r.label}{isNum(r.onFuture) ? <small> on the future</small> : null}
      {r.reachedAt ? <small className={styles.reached} data-testid={`ladder-${r.key}-hit`}> <Icon name="check" size={12} /> reached {whenText(r.reachedAt, now)}</small> : null}</span>
    <span className={styles.num} role="cell">{isNum(r.onFuture) ? price(r.onFuture) : r.missing ? DASH : price(r.price)}</span>
    {lad.underlying ? <span className={styles.num} role="cell" data-testid={`ladder-${r.key}-under`}>{isNum(r.underlyingAt) ? r.underlyingAt.toFixed(1) : ''}</span> : null}
    <span className={styles.num} role="cell" data-tone={moneyTone(r.rupees)}>{whole(r.rupees)}</span>
    <span className={styles.num} role="cell" data-tone={moneyTone(r.perLot)} data-testid={`ladder-${r.key}-lot`}>{whole(r.perLot)}</span>
    {net ? <span className={styles.num} role="cell" data-tone={moneyTone(r.netPerLot)} data-testid={`ladder-${r.key}-net`}>{whole(r.netPerLot)}</span> : null}
  </div>;
  return <section className={styles.fileCard} data-testid="file-targets">
    <h4 className={styles.subHead}>Targets and stop</h4>
    <div className={styles.ladder} role="table" aria-label="Price ladder, highest first" data-testid="price-ladder"
      data-under={lad.underlying ? 'true' : undefined} data-net={net ? 'true' : undefined}>
      <div className={styles.ladderHead} role="row">
        <span role="columnheader">Level</span><span role="columnheader" title="Price per unit">Price</span>
        {lad.underlying ? <span role="columnheader" title={`${lad.underlying} level at which the price reaches this level${lad.underlyingLabel ? ` (${lad.underlyingLabel})` : ''}`}
          data-testid="ladder-under-head">{lad.underlying} at</span> : null}
        <span role="columnheader" title="The whole position, from your entry, before charges">Position</span>
        <span role="columnheader" title="One lot, from your entry, before charges">Per lot</span>
        {net ? <span role="columnheader" title="One lot, after the round-trip charges (the profit steps)">Net / lot</span> : null}
      </div>
      {lad.rungs.filter(r => r.kind !== 'step').map(rung)}
    </div>
    {steps.length ? <details data-testid="ladder-steps"><summary className={styles.dim}>Per-lot milestones ({steps.length})</summary>
      <div className={styles.ladder} role="table" aria-label="Per-lot milestones" data-under={lad.underlying ? 'true' : undefined} data-net={net ? 'true' : undefined}>
        {steps.map(rung)}</div></details> : null}
    {moves.length ? <ul className={styles.moves} aria-label="Stop moves">{moves.map((m, i) => <li key={`${m.at}-${i}`} data-testid="stop-move">
      Stop {isNum(m.from) ? `${price(m.from)} → ` : ''}<b className={styles.num}>{price(m.to)}</b> · {whenText(m.at, now)}{m.who ? ` · ${m.who}` : ''}</li>)}</ul> : null}
  </section>;
}

const RISK_TONES = {at_risk: 'down', keeps: 'up'};

/** At the stop: the rupees at the stop in force (toned) and trade R now as a bar; the sentence is behind the ?. */
export function StopFigure({row}) {
  const r = row.risk;
  if (!r) return null;
  const g = rGauge(r.r_now);
  const value = isNum(r.value) ? sentenceMoney(-r.value, {sign: true}) : r.text;
  return <div data-testid="file-risk" data-state={r.state}><StatTile
    label={<span title={[r.text, r.help].filter(Boolean).join(' · ') || undefined}>At the stop, after charges</span>}
    value={<b data-tone={RISK_TONES[r.state] || 'act'} data-testid="risk-value">{value}</b>}
    sparkline={g ? <span className={styles.gauge} role="meter" aria-valuemin={-1} aria-valuemax={3} aria-valuenow={g.value} aria-label="Trade R now"
      data-testid="r-gauge" title="1 trade R = the loss down to the stop at entry">
      <span className={styles.gaugeBar}><span className={styles.gaugeFill} data-tone={g.tone} style={{width: `${g.fill}%`}} />
        <span className={styles.gaugeZero} style={{left: `${g.zero}%`}} /></span></span> : null}
    footnote={g ? `${signedNumber(g.value, 2, ' R')} now (1 R = your risk at entry)` : 'Trade R not known'} /></div>;
}

// UI spec TO1 (16 Nov): the broker GTT state in words, never the trades service's code (core/trades/personal_config.py
// broker_gtt_for: AVAILABLE, NO_MATCHING_ACTIVE_EXIT, UNAVAILABLE), through the one display-name map (gttWords). A read
// that did not answer (UNAVAILABLE) is a read state, not a GTT state: "GTT not read".
const triggerList = triggers => (Array.isArray(triggers) && triggers.length ? ` · triggers ${triggers.map(t => price(t?.trigger ?? t)).join(', ')}` : '');
/** Kite answered and holds no exit trigger for this position (status NO_MATCHING_ACTIVE_EXIT). A read that did not answer
 *  is not "no stop". The one rule of the Trades chip and Home's warning. */
export const noStopAtKite = gtt => Boolean(gtt) && String(gtt.status || '').toUpperCase() !== 'UNAVAILABLE'
  && !(Array.isArray(gtt.triggers) && gtt.triggers.length);

/** The broker GTT chip: {key, text, tone, help}. */
export function gttChip(gtt) {
  if (!gtt) return {key: 'gtt', text: 'No GTT', tone: 'info', help: 'No broker GTT is set for this position.'};
  const status = String(gtt.status || '').toUpperCase();
  if (status === 'UNAVAILABLE') return {key: 'gtt', text: 'GTT not read', tone: 'act', help: 'Kite GTTs could not be read just now.'};
  // owner 11 Dec 2026: a position with no stop at the broker stands out; the stop shown on the card is watched here only
  if (noStopAtKite(gtt)) return {key: 'gtt', text: 'No GTT at Kite', tone: 'act', help: `${gttWords('no_matching_active_exit')}. The stop shown here is watched by this app, which places no order.`};
  return {key: 'gtt', text: 'Kite GTT set', tone: 'ok', help: `${gttWords('matching_active_exit')}${triggerList(gtt.triggers)}`};
}

/** The plan, time facts and broker GTT as chips (each long note behind its ?). */
export function planChips(row) {
  // T-3400: an expired leg (its expiry day has ended) has no expiry, plan-exit or MIS clock left
  const t = row.expired ? {} : row.file?.time || {};
  const gtt = row.file?.gtt;
  const rec = row.file?.reconciliation;
  const words = carry.carryWords(t);
  const out = [];
  if (t.expires_today) out.push({key: 'expiry', text: 'Expires today', tone: 'act', help: t.expiry_note ? String(t.expiry_note).replace(/^EXPIRES TODAY:\s*/, '') : null});
  if (t.mis_applies && t.mis_square_off_at) out.push({key: 'mis', text: `MIS ${clockOf(t.mis_square_off_at)}`, tone: 'act',
    help: [`MIS square-off ${clockOf(t.mis_square_off_at)}`, t.auto_square_off_charge, t.mis_note].filter(Boolean).join(' · ')});
  if (isNum(t.minutes_to_plan_exit)) {
    const m = Math.max(0, Math.round(t.minutes_to_plan_exit));
    // T-3811 (live 17 Nov: "Plan exit in 417 min"): the clock time first; the wait in hours and minutes
    const wait = m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}`;
    out.push({key: 'plan-exit', text: t.plan_exit_at ? `Plan exit ${clockOf(t.plan_exit_at)} (in ${wait})` : `Plan exit in ${wait}`,
      tone: m <= 15 ? 'act' : 'info', help: t.plan_exit_at ? `Your plan exit at ${clockOf(t.plan_exit_at)}` : null});
  }
  out.push(gttChip(gtt));
  if (words) {
    out.push({key: 'carry-expiry', text: words.expiry, tone: 'info', help: null});
    out.push({key: 'carry-cost', text: 'Holding cost', tone: 'info', help: [words.cost, words.costTitle].filter(Boolean).join(' · ')});
    if (words.gap) out.push({key: 'carry-gap', text: 'Gap risk', tone: 'act', help: words.gap});
  }
  if (rec) out.push({key: 'reconciled', text: `${rec.from_product} → ${rec.to_product}`, tone: 'info', help: `Product reconciled: ${rec.from_product} → ${rec.to_product}`});
  if (row.file?.partial) out.push({key: 'partial', text: 'Partly sold', tone: 'info', help: `Partly sold: ${row.file.partial}`});
  return out;
}

export function PlanChips({row}) {
  const chips = planChips(row);
  return <ul className={styles.chips} aria-label="Plan and GTT" data-testid="file-plan">{chips.map(c => <li key={c.key} data-chip={c.key}>
    <Chip tone={c.tone} title={c.help || undefined}>{c.text}</Chip></li>)}</ul>;
}

/** Events and how the money is counted, folded at the bottom of the file. */
export function MoreDetails({row, now}) {
  const events = row.file?.events || [];
  return <details className={styles.listBlock} data-testid="file-more">
    <summary>Events and how the money is counted</summary>
    <section data-testid="file-events">
      <h4 className={styles.subHead}>Events</h4>
      {row.file?.state_line ? <p className="ui-state" data-testid="state-line">{row.file.state_line}</p> : null}
      {events.length ? <ul className={styles.list}>{[...events].reverse().map((e, i) => <li key={`${e.type}-${e.at}-${i}`}>
        <span className={styles.num}>{whenText(e.at, now)}</span> {e.summary || eventName(e.type)}{isNum(e.price) ? ` at ${price(e.price)}` : ''}</li>)}</ul>
        : <p className="ui-state">No event recorded yet.</p>}
    </section>
    <section data-testid="file-basis">
      <h4 className={styles.subHead}>How the money is counted</h4>
      <ul className={styles.list}>
        <li>P&amp;L: your own Kite fills, first in first out</li>
        <li>Charges: estimated from the charge rate table</li>
        {row.booked ? <li data-testid="booked">{row.booked} (not in the open figure)</li> : null}
        {row.estimate ? <li data-testid="estimate">{row.estimate}</li> : null}
        <li>MarketMind never places, modifies or cancels an order</li>
      </ul>
    </section>
  </details>;
}
