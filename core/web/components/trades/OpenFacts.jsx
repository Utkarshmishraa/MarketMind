'use client';
// Owner 11 Nov 2026 ("Trades used to show more information"): the open trade file's cards of the old page (before the
// 8 Nov rebuild: TradeFile.jsx Targets & stop, At the stop, Your plan and GTT, Fills, Events, How the money is counted),
// drawn from the open row's `file` block (core/trades/view_file.py: every figure is the trades service's): the targets
// with the ones reached, your stop moves, the money at the stop and trade R now, the profit steps per lot, the carry
// facts, the time facts (plan exit, MIS square-off, expires today), the broker GTT, the product reconciliation, the
// state line and the events, and how the money is counted. Presentation only: nothing here places or changes an order.
import carry from '@/lib/carry-words';
import {eventName} from '@/lib/personal-trades';
import {amount, price, whenText} from './trades-words';
import styles from './Trades.module.css';

const isNum = v => typeof v === 'number' && Number.isFinite(v);

function Block({title, testid, children}) {
  return <section className={styles.listBlock} data-testid={testid}><h4 className={styles.subHead}>{title}</h4>{children}</section>;
}

export function TargetsBlock({row, now}) {
  const f = row.file || {};
  const targets = f.targets || [];
  const moves = f.stop_moves || [];
  if (!targets.length && !moves.length) return null;
  return <Block title="Targets and stop" testid="file-targets">
    {targets.length ? <ul className={styles.list}>{targets.map(t => <li key={t.n} data-hit={t.hit_at ? 'true' : undefined}>
      T{t.n} <b className={styles.num}>{price(t.price)}</b> {t.hit_at ? `· reached ${whenText(t.hit_at, now)}` : '· still to come'}</li>)}</ul> : null}
    {moves.map((m, i) => <p key={`${m.at}-${i}`} className="ui-state" data-testid="stop-move">
      Stop moved{isNum(m.from) ? ` ${price(m.from)} →` : ' to'} {price(m.to)} at {whenText(m.at, now)}{m.who ? ` (${m.who})` : ''}</p>)}
  </Block>;
}

export function RiskBlock({row}) {
  const r = row.risk;
  if (!r) return null;
  return <Block title="At the stop" testid="file-risk">
    <p className="ui-state" data-tone={r.state === 'at_risk' ? 'crit' : r.state === 'keeps' ? undefined : 'act'} data-testid="risk-sentence">
      {r.text}{r.help ? ` (${r.help})` : ''}</p>
    <p className="ui-state">{isNum(r.r_now) ? `Trade R now ${r.r_now > 0 ? '+' : ''}${r.r_now.toFixed(2)}` : 'Trade R not known'}
      {' · 1 trade R = the loss down to the stop at entry'}</p>
  </Block>;
}

export function StepsBlock({row}) {
  const ps = row.file?.profit_steps;
  if (!ps?.steps?.length) return null;
  return <Block title="Profit steps per lot" testid="profit-steps">
    <ul className={styles.list}>{ps.steps.map(s => <li key={s.label}>{s.label}: premium {price(s.premium)}
      {isNum(s.net_per_lot) ? ` · nets ${amount(s.net_per_lot)} per lot` : ''}
      {isNum(s.underlying_approx) ? ` · ${row.underlying || 'underlying'} ≈ ${s.underlying_approx.toFixed(1)}${ps.underlying_label ? ` (${ps.underlying_label})` : ''}` : ''}</li>)}</ul>
  </Block>;
}

export function PlanBlock({row}) {
  const t = row.file?.time || {};
  const words = carry.carryWords(t);
  const gtt = row.file?.gtt;
  const rec = row.file?.reconciliation;
  const lines = [
    t.expires_today ? `Expires today${t.expiry_note ? `: ${String(t.expiry_note).replace(/^EXPIRES TODAY:\s*/, '')}` : ''}` : '',
    t.mis_applies && t.mis_square_off_at ? `MIS square-off ${String(t.mis_square_off_at).slice(11, 16)}${t.auto_square_off_charge ? ` · ${t.auto_square_off_charge}` : ''}` : '',
    isNum(t.minutes_to_plan_exit) ? `Plan exit in ${Math.max(0, Math.round(t.minutes_to_plan_exit))} min` : '',
    gtt ? `Broker GTT: ${gtt.status || 'set'}${Array.isArray(gtt.triggers) && gtt.triggers.length ? ` · triggers ${gtt.triggers.map(price).join(', ')}` : ''}` : 'No broker GTT',
    rec ? `Product reconciled: ${rec.from_product} → ${rec.to_product}` : '',
    row.file?.partial ? `Partly sold: ${row.file.partial}` : '',
  ].filter(Boolean);
  return <Block title="Your plan and GTT" testid="file-plan">
    {words ? <ul className={styles.list} data-testid="carry-facts"><li>{words.expiry}</li><li title={words.costTitle || undefined}>{words.cost}</li>
      {words.gap ? <li>{words.gap}</li> : null}</ul> : null}
    {lines.map(l => <p key={l} className="ui-state">{l}</p>)}
  </Block>;
}

export function EventsBlock({row, now}) {
  const events = row.file?.events || [];
  return <Block title="Events" testid="file-events">
    {row.file?.state_line ? <p className="ui-state" data-testid="state-line">{row.file.state_line}</p> : null}
    {events.length ? <ul className={styles.list}>{[...events].reverse().map((e, i) => <li key={`${e.type}-${e.at}-${i}`}>
      <span className={styles.num}>{whenText(e.at, now)}</span> {e.summary || eventName(e.type)}{isNum(e.price) ? ` at ${price(e.price)}` : ''}</li>)}</ul>
      : <p className="ui-state">No event recorded yet.</p>}
  </Block>;
}

export function BasisBlock({row}) {
  return <Block title="How the money is counted" testid="file-basis">
    <ul className={styles.list}>
      <li>P&amp;L: your own Kite fills, first in first out</li>
      <li>Charges: estimated from the charge rate table</li>
      {row.booked ? <li data-testid="booked">{row.booked} (not in the open figure)</li> : null}
      {row.estimate ? <li data-testid="estimate">{row.estimate}</li> : null}
      <li>MarketMind never places, modifies or cancels an order</li>
    </ul>
  </Block>;
}

/** Every restored block of an open position's file, in the old order. */
export default function OpenFacts({row, now}) {
  return <div data-testid="open-facts">
    <TargetsBlock row={row} now={now} /><RiskBlock row={row} /><StepsBlock row={row} /><PlanBlock row={row} />
    <EventsBlock row={row} now={now} /><BasisBlock row={row} />
  </div>;
}

