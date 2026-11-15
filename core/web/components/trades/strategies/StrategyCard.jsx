'use client';
// T-3527 (owner 14 Nov 2026, multi-leg strategies Phase 2): one strategy as a card of the Trades > Strategies view: its
// legs (BUY / SELL, CE / PE / FUT / EQ, strike, expiry, quantity), net debit or credit, max profit, max loss (Unlimited in
// words), breakevens, the combined P&L, the Greeks, Kite's margin calculation (never the max loss), the payoff chart and
// the stress table, with labels on modelled, stale and market-closed inputs. Unknown is shown as unknown with its
// reason. The owner may confirm a suggested grouping or dissolve a strategy: those change only how MarketMind groups
// your legs. There is no order control here: nothing on this card places, modifies or cancels an order.
import styles from './Strategies.module.css';
import PayoffChart from './PayoffChart';
import {RecoveryBody} from './RecoveryCard';   // owner 15 Nov 2026: chance to recover by expiry
import {breakevenWords, chargesWords, closedGreeksWords, greekRows, inputLabels, legFacts, marginWords, netWords, movePct, pnlWords, points, moneyOrWord, stressTable,
  whyUnknown} from './strategy-words';

const STRUCTURE = {LONG_CALL: 'long call', SHORT_CALL: 'short call', LONG_PUT: 'long put', SHORT_PUT: 'short put',
  LONG_FUTURE: 'long future', SHORT_FUTURE: 'short future', LONG_EQUITY: 'shares held', SHORT_EQUITY: 'shares sold'};

/** "long call + short call" from the service's structure ("LONG_CALL + SHORT_CALL"). */
export function structureWords(structure) {
  return String(structure || '').split(' + ').filter(Boolean).map(s => STRUCTURE[s] || s.toLowerCase().replace(/_/g, ' ')).join(' + ');
}

function Fact({label, value, note, testid}) {
  return <><dt>{label}</dt><dd data-testid={testid}><span className={styles.num}>{value}</span>{note ? <small>{note}</small> : null}</dd></>;
}

function Legs({legs}) {
  return <div className={styles.scroll}><table className={styles.table} data-testid="strategy-legs">
    <thead><tr><th scope="col">Side</th><th scope="col">Kind</th><th scope="col" className={styles.num}>Strike</th>
      <th scope="col">Expiry</th><th scope="col" className={styles.num}>Qty</th></tr></thead>
    <tbody>{legs.map(leg => { const f = legFacts(leg);
      return <tr key={leg.leg_key} title={f.symbol}><td>{f.side}</td><td>{f.kind}</td><td className={styles.num}>{f.strike}</td>
        <td>{f.expiry}</td><td className={styles.num}>{f.qty}</td></tr>; })}</tbody></table></div>;
}

function Stress({stress, math}) {
  const table = stressTable(stress);
  if (!table) return <p className={styles.dim} data-testid="stress-unknown">Stress: unknown ({whyUnknown(stress, math)}).</p>;
  return <details data-testid="strategy-stress"><summary className={styles.dim}>Stress: change of the modelled value for moves of the underlying</summary>
    <div className={styles.scroll}><table className={styles.table}>
      <thead><tr><th scope="col">Underlying</th>{table.shifts.map(s => <th key={s} scope="col" className={styles.num}>{points(s)}</th>)}</tr></thead>
      <tbody>{table.rows.map(r => <tr key={r.move}><td>{r.move === 0 ? 'as now' : movePct(r.move)}</td>
        {r.cells.map((c, i) => <td key={i} className={styles.num}>{moneyOrWord(c, {sign: true})}</td>)}</tr>)}</tbody></table></div>
    {stress.decay ? <p className={styles.dim}>One session of time decay at today&apos;s price: {moneyOrWord(stress.decay.change, {sign: true})}.</p> : null}
    {(stress.gaps || []).length ? <p className={styles.dim}>Overnight gap: {stress.gaps.map(g => `${movePct(g.gap_pct)} ${moneyOrWord(g.change, {sign: true})}`).join(' · ')}.</p> : null}
    <p className={styles.dim}>Modelled (Black-Scholes at each leg&apos;s implied volatility); a model, not a forecast.</p>
  </details>;
}

/** The card's body. `kind` = confirmed | single | suggestion. `onConfirm` / `onDissolve` are given only to the owner. */
// T-3549 Part 4: what lies ahead (the trades service's forward view: sessions to expiry, the delivery window, holidays,
// official scheduled events up to the last expiry) in its own words, and what it does not check. Information only.
export function Ahead({forward}) {
  if (!forward || typeof forward !== 'object') return null;
  const lines = Array.isArray(forward.lines) ? forward.lines : [];
  return <div data-testid="strategy-ahead">
    <p className={styles.head}>Ahead</p>
    {forward.error ? <p className={styles.dim}>{forward.error}.</p> : null}
    {lines.length ? <ul className={styles.dim}>{lines.map((l, i) => <li key={i}>{l}</li>)}</ul> : null}
    {forward.not_covered ? <p className={styles.dim}>{forward.not_covered}.</p> : null}
  </div>;
}

// T-3611 step 6: the events around this strategy (the trades service's event risk: scheduled events to the nearest
// expiry with a modelled gap, past same-type moves, linked news since entry, what the market already moved), in the
// service's own words. Information only: never a block, never a reason to hold or exit.
export function EventRisk({risk}) {
  if (!risk || typeof risk !== 'object') return null;
  const lines = Array.isArray(risk.lines) ? risk.lines : [];
  const unread = Array.isArray(risk.unread) ? risk.unread : [];
  return <div data-testid="strategy-event-risk">
    <p className={styles.head}>Events</p>
    {risk.state !== 'ok' ? <p className={styles.dim}>Event check unavailable: {risk.reason || 'not read'}.</p> : null}
    {lines.length ? <ul className={styles.dim}>{lines.map((l, i) => <li key={i}>{l}</li>)}</ul> : null}
    {risk.state === 'ok' && unread.length ? <p className={styles.dim}>Not read: {unread.join('; ')}.</p> : null}
    {risk.note ? <p className={styles.dim}>{risk.note}</p> : null}
  </div>;
}

export function StrategyBody({strategy, kind = 'confirmed', onConfirm = null, onDissolve = null, busy = false, error = ''}) {
  const math = strategy?.math || {};
  const payoff = math.payoff || {};
  const exact = payoff.state === 'ok';
  const pnl = pnlWords(strategy);
  const margin = marginWords(math.margin);
  const charges = chargesWords(math.charges);
  const labels = inputLabels(math);
  const legs = Array.isArray(strategy?.legs) ? strategy.legs : [];
  const closed = closedGreeksWords(math.mark);
  return <div className={styles.scope} data-testid="strategy-card" data-kind={kind}>
    <p className={styles.dim}>{structureWords(strategy?.structure)}{strategy?.underlying ? ` on ${strategy.underlying}` : ''}
      {strategy?.source && strategy.source !== 'PERSONAL' ? ` · ${strategy.source === 'IDEA' ? 'an idea' : 'paper'}, not your trade` : ''}</p>
    {labels.length ? <div className={styles.labels} data-testid="strategy-labels">{labels.map(l =>
      <span key={l.key} className="ui-chip" data-tone={l.tone} data-label={l.key}>{l.words}</span>)}</div> : null}
    <Legs legs={legs} />
    {math.state === 'unavailable' ? <p className={styles.dim} data-testid="strategy-unknown">Figures unknown: {math.reason}.</p> : null}
    <dl className={styles.facts}>
      <Fact label="Net premium" value={netWords(payoff)} testid="strategy-net" />
      <Fact label="Max profit" value={moneyOrWord(payoff.max_profit)} testid="strategy-max-profit" note={exact ? 'at expiry' : whyUnknown(payoff, math)} />
      <Fact label="Max loss" value={moneyOrWord(payoff.max_loss)} testid="strategy-max-loss"
        note={payoff.max_loss === 'UNLIMITED' ? 'the loss keeps growing as the price rises' : exact ? 'at expiry' : whyUnknown(payoff, math)} />
      <Fact label="Breakeven" value={breakevenWords(payoff)} testid="strategy-breakevens" note={exact ? 'at expiry' : null} />
      <Fact label="Combined P&L" value={pnl.value} note={pnl.note} testid="strategy-pnl" />
      <Fact label="Margin" value={margin.value} note={margin.note} testid="strategy-margin" />
      {math.charges ? <Fact label="Charges" value={charges.value} note={charges.note} testid="strategy-charges" /> : null}
    </dl>
    {math.margin?.note ? <p className={styles.dim} data-testid="margin-note">{math.margin.note}.</p> : null}
    <p className={styles.head}>Greeks{math.mark?.greeks_label ? ` · ${String(math.mark.greeks_label).toLowerCase()}` : ''}</p>
    <dl className={styles.facts} data-testid="strategy-greeks">
      {greekRows(math.mark).map(g => <Fact key={g.key} label={g.label} value={g.value} />)}
    </dl>
    {math.mark?.state === 'ok' && math.mark.quality === 'MISSING' ? <p className={styles.dim} data-testid="greeks-unknown">
      Greeks unknown: {whyUnknown(math.mark, math)}.</p> : null}
    {closed ? <p className={styles.dim} data-testid="greeks-closed">{closed}</p> : null}
    <p className={styles.head}>Payoff at expiry</p>
    <PayoffChart curve={math.curve} breakevens={exact ? payoff.breakevens : []} spot={closed ? null : math.mark?.underlying?.price ?? null} />
    <Stress stress={math.stress} math={math} />
    {kind !== 'suggestion' ? <RecoveryBody recovery={math.recovery} name={strategy?.underlying} /> : null}
    <Ahead forward={strategy?.forward} />
    <EventRisk risk={math.event_risk} />
    {onConfirm || onDissolve ? <div className={styles.actions}>
      {onConfirm ? <button type="button" className={styles.button} disabled={busy} data-testid="strategy-confirm"
        onClick={() => onConfirm(strategy)}>Group these legs as one strategy</button> : null}
      {onDissolve ? <button type="button" className={styles.button} disabled={busy} data-testid="strategy-dissolve"
        onClick={() => onDissolve(strategy)}>Ungroup (legs stay as they are)</button> : null}
      <span className={styles.dim}>Changes only how MarketMind groups your legs; nothing is sent to Kite.</span>
    </div> : null}
    {error ? <p className={styles.dim} role="alert" data-testid="strategy-error">{error}</p> : null}
  </div>;
}

const TITLE = {confirmed: 'Strategy', single: 'Single leg', suggestion: 'Suggested grouping'};

/** The view's cards, in reading order: suggestions waiting for you (watch), your strategies, then single legs (info). */
export function strategyCards(workbench, {onConfirm = null, onDissolve = null, busyId = null, errors = {}} = {}) {
  const card = (s, kind, id) => ({id, title: `${TITLE[kind]}: ${structureWords(s.structure) || 'legs'}`,
    urgency: kind === 'suggestion' ? 'watch' : 'info', asOf: workbench?.as_of || null,
    chip: s.underlying ? <span className="ui-chip">{s.underlying}</span> : null,
    body: <StrategyBody strategy={s} kind={kind} busy={busyId === id} error={errors[id] || ''}
      onConfirm={kind === 'suggestion' && onConfirm ? () => onConfirm(s, id) : null}
      onDissolve={kind === 'confirmed' && onDissolve ? () => onDissolve(s, id) : null} />});
  return [
    ...(workbench?.suggestions || []).map(s => card(s, 'suggestion', s.suggestion_id)),
    ...(workbench?.strategies || []).map(s => card(s, 'confirmed', s.strategy_id)),
    ...(workbench?.single_legs || []).map(s => card(s, 'single', s.strategy_id)),
  ];
}
