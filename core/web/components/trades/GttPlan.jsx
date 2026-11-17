'use client';
// T-3420 (owner 12 Nov 2026 23:00): the system's SHADOW GTT plan beside your own. Every figure is the trades service's
// (core/trades/gtt_plan.py): the lot legs (one Kite two-leg OCO each: stop and one target), the plan's stop as it
// trails, what it would have done, and You vs system after charges. Presentation only: MarketMind places no GTT and
// no order; this block is a record of what the system WOULD have placed.
import {DASH, amount, price, tone, whenText} from './trades-words';
import Help from './Help';
import {istDateWeekday} from '@/lib/ist-format';
import styles from './Trades.module.css';
import {Chip} from '@/components/ui';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const STATE_WORDS = {OPEN: 'waiting', EXITED: 'exited', NOT_PLACED: 'not placed'};
const VS_TONES = {'system better': 'info', 'you better': 'ok', same: 'info', 'not known': 'act'};

/** One lot leg's state in words: "waiting", "target 120.50 at 10:05", "not placed". */
export function lotState(lot, now) {
  if (lot.state === 'EXITED' && lot.exit) return `${lot.exit.how === 'STOP' ? 'stop' : lot.target_name} ${price(lot.exit.price)} · ${whenText(lot.exit.at, now)}`;
  return STATE_WORDS[lot.state] || DASH;
}

/** Your own Kite GTTs on this leg, in a few words. */
export function yoursText(yours) {
  if (!yours || yours.word === 'not read') return 'not read';
  if (yours.word === 'none') return 'none set';
  const stops = (yours.stops || []).map(price).join(', ');
  const targets = (yours.targets || []).map(price).join(', ');
  return [stops ? `stop ${stops}` : '', targets ? `target ${targets}` : ''].filter(Boolean).join(' · ') || 'set';
}

/** "You vs system": exit price and net of each, and the difference (the service's figures). */
export function VsLine({vs}) {
  if (!vs) return null;
  if (vs.state !== 'ok') return <p className="ui-state" data-testid="gtt-vs">You vs system: not known<Help text={vs.help} /></p>;
  const you = vs.you || {}, sys = vs.system || {};
  return <dl className={styles.signals} data-testid="gtt-vs">
    <div><dt>You</dt><dd className={styles.num} data-testid="gtt-vs-you">{you.open ? 'open' : price(you.exit_price)} · <span data-tone={tone(you.net)}>{amount(you.net)}</span></dd></div>
    <div><dt>System</dt><dd className={styles.num} data-testid="gtt-vs-system">{price(sys.exit_price)} · <span data-tone={tone(sys.net)}>{amount(sys.net)}</span>
      {sys.open_lots ? <small className={styles.dim}> · {sys.open_lots} open</small> : null}</dd></div>
    <div><dt>Difference</dt><dd className={styles.num} data-testid="gtt-vs-diff"><span data-tone={tone(vs.difference)}>{amount(vs.difference)}</span>{' '}
      <Chip tone={VS_TONES[vs.word] || 'info'}>{vs.word}</Chip><Help text={vs.help} /></dd></div>
  </dl>;
}

/** The open trade file's "System GTT plan" block: lot legs, the stop now, your GTTs, You vs system, events folded. */
export function GttPlanBlock({plan, now}) {
  if (!plan) return null;
  const lots = Array.isArray(plan.lots) ? plan.lots : [];
  const events = Array.isArray(plan.events) ? plan.events : [];
  return <section className={styles.fileCard} data-testid="gtt-plan">
    <h4 className={styles.subHead}>System GTT plan <Chip tone="info">shadow</Chip><Help text={plan.label} /></h4>
    <dl className={styles.signals}>
      {/* T-3876: the shadow plan's own trail is named as such; the stop in force (the card's) stands beside it */}
      <div><dt>Shadow stop</dt><dd className={styles.num} data-testid="gtt-trail-stop">{price(plan.trail_stop)}
        {isNum(plan.initial_stop) && plan.initial_stop !== plan.trail_stop ? <small className={styles.dim}> from {price(plan.initial_stop)}</small> : null}</dd></div>
      {isNum(plan.stop_in_force) ? <div><dt>Your stop in force</dt><dd className={styles.num} data-testid="gtt-stop-in-force">{price(plan.stop_in_force)}</dd></div> : null}
      <div><dt>Your GTT</dt><dd data-testid="gtt-yours">{yoursText(plan.yours)}</dd></div>
    </dl>
    <table className={styles.table} data-testid="gtt-lots">
      <thead><tr><th scope="col">Leg</th><th scope="col">Qty</th><th scope="col">Stop</th><th scope="col">Target</th><th scope="col">State</th></tr></thead>
      <tbody>{lots.map(l => <tr key={l.n} data-state={l.state} title={l.reason || undefined}>
        <td>{l.target_name}{isNum(l.lots) && l.lots > 1 ? ` · ${l.lots} lots` : ''}</td><td className={styles.num}>{isNum(l.quantity) ? l.quantity : DASH}</td>
        <td className={styles.num}>{price(l.stop)}</td><td className={styles.num}>{price(l.target)}</td>
        <td>{lotState(l, now)}{l.exit ? <> · <span data-tone={tone(l.exit.net)}>{amount(l.exit.net)}</span></> : null}</td></tr>)}</tbody>
    </table>
    <VsLine vs={plan.vs} />
    {events.length ? <details data-testid="gtt-events"><summary className={styles.dim}>What the system would have done ({events.length})</summary>
      <ul className={styles.list}>{[...events].reverse().map((e, i) => <li key={`${e.at}-${i}`}>
        <span className={styles.num}>{whenText(e.at, now)}</span> {e.text}</li>)}</ul></details> : null}
  </section>;
}

/** History: "System GTT plan vs you", one row per day of closed trades that had a plan. */
export function GttDays({part}) {
  if (!part) return <p className="ui-state">Not read yet.</p>;
  if (part.state !== 'ok') return <p className="ui-state" data-tone="act">Could not be read<Help text={part.help || part.reason} /></p>;
  const days = Array.isArray(part.days) ? part.days : [];
  if (!days.length) return <p className="ui-state" data-testid="gtt-days-empty">No closed trade with a system plan yet.</p>;
  return <table className={styles.table} data-testid="gtt-days">
    <thead><tr><th scope="col">Day</th><th scope="col">Trades</th><th scope="col">You</th><th scope="col">System</th><th scope="col">Difference</th></tr></thead>
    <tbody>{days.map(d => <tr key={d.day} data-testid="gtt-day">
      <td>{istDateWeekday(`${d.day}T12:00:00+05:30`) || d.day}</td><td className={styles.num}>{d.legs}{d.unknown ? ` (${d.unknown} not known)` : ''}</td>
      <td className={styles.num} data-tone={tone(d.you)}>{amount(d.you)}</td>
      <td className={styles.num} data-tone={tone(d.system)}>{amount(d.system)}</td>
      <td className={styles.num}><span data-tone={tone(d.difference)}>{amount(d.difference)}</span> <Chip tone={VS_TONES[d.word] || 'info'}>{d.word}</Chip></td></tr>)}</tbody>
  </table>;
}
