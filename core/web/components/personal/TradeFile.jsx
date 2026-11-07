'use client';
// T-391 trade file; T-1402 (T-1394 spec 6.3): one trade's detail as the half-height cards of the one-layout template
// (Targets & stop, Now / Result and outcome, At the stop, Your plan and GTT, Fills and orders, Events, How the money is counted) and a one-line
// head (name, state, why, chart link F, Copy Kite symbol). Pure render from the Tracker payload, risk-day and config; the only write control is "Set my stop"
// (PC only), which records a stop for R and the outcome and places no order.
import Popover from '../ui/Popover';
import {DASH, IN, LEVELS_LABEL, displayNameOf, eventLabel, eventMessage, fmtHold, fmtInt, isNum, kiteExpiryLabel, outcomeLabel, sizingOf, sortedEvents, verdictOf} from '@/lib/personal-trades';
import {tradeRisk} from '@/lib/open-risk';
import {formatNumber} from '@/lib/ui-core/intl-cache.js';
import {ruleStopOn} from '@/lib/ui-core/plain-words.js';
import CopyKiteSymbol from './CopyKiteSymbol';
import PnlContractFigures from './PnlContractFigures';
import PullbackRead from './PullbackRead';
import {plainBasis} from './plain-basis';
import SetStopForm from './SetStopForm';
import TrackWithPlan from './TrackWithPlan';
import {adoptOffer, feedRowOf, tradeEvidence} from './trade-plan-link';
import levelReaders from '@/lib/position-levels.js';   // T-2513: an open leg's stop, trail and targets (one reader)
import {
  closedReview, entryStopOf, eventsOf, exitAfterStop, extendedOf, exitSourceOf, fillsTable, fmtTradeR, istDay, istHM, partialExit,
  physicalSettlementNote, rowChip, ruleLevels, shortIstDay, squareOffFact, stopMoves, stopReached, stopReachedText, stopSourceWord,
  isOption, timeState, unavailableText, checkWord, UNAVAILABLE, UNAVAILABLE_VALUE, UNKNOWN, UNKNOWN_VALUE,
  kitePositionLine, openedWords, atOpenText, atOpenBookTitle,
  bookedWords,
} from './model';
import {atStopWords, chaseLine, closedSentence, keyCards, openSentence, priceLadder, riskSentence, ruleTally, termsFor} from './plain';
import {LEARN, WHY} from './teaching';
import {positionPriceStatus} from './live-prices';
import {executionOf} from './execution';
import {istEventTime} from '@/lib/ist-format';
import {ContractLink} from '@/components/chart/quick-view-context';
import styles from './PersonalTrades.module.css';
import Loading from '@/components/ui/Loading';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import {exactMoney, fixed, sentenceMoney, signedNumber} from '@/lib/ui-core/money.js';
import {needsYouTier} from '@/lib/alert-view';
import {openWords} from '@/components/shell/market-panel.js';   // the one few-words reader of the implied open
import {GIFT_READ_LABEL, giftBookText, giftLegText} from './gift-read';

const tone = v => (!isNum(v) || Number(v) === 0 ? undefined : Number(v) > 0 ? 'up' : 'down');

export function Tag({tier, children}) {
  return <span className={styles.tag} data-tier={tier}>{children}</span>;
}

function KV({items}) {
  return <dl className={styles.kv}>
    {items.filter(Boolean).map(([k, v, t, title]) => <div key={k}><dt>{k}</dt><dd className={styles.num} data-tone={t} title={title}>{v}</dd></div>)}
  </dl>;
}

/** 9 Oct 2026: the long material of a step (bases, formulas, sources, UNAVAILABLE reasons) sits closed under "Details". */
export function Details({label = 'Details', children}) {
  return <details className={styles.details} data-testid="step-details">
    <summary>{label}</summary>
    <div className={styles.detailsBody}>{children}</div>
  </details>;
}

/** A rule level row: price, points FROM THE ENTRY (named, T-2225: "−19.10 pts" read as measured from a second stop), ₹/lot, trade R. */
export const levelRow = r => [r.label, `${fixed(r.value)} · ${isNum(r.pts) ? `${r.pts >= 0 ? '+' : '−'}${IN(Math.abs(r.pts))} pts${isNum(r.entry) ? ` from entry ${fixed(r.entry)}` : ''}` : 'pts ' + UNKNOWN} · ${isNum(r.perLot) ? `${exactMoney(r.perLot, {sign: true})}/lot` : `₹/lot ${UNKNOWN}`} · ${isNum(r.tradeR) ? fmtTradeR(r.tradeR) : `trade R ${UNKNOWN}`}`];

function RuleLevels({p}) {
  const lv = ruleLevels(p);
  if (!lv.available) return <p className={styles.note} data-testid="levels-unavailable">Rule levels: {unavailableText(lv.reason)}</p>;
  return <>
    <KV items={[...lv.rows.map(levelRow),
      lv.invalidation != null ? [ruleStopOn(lv.underlying), fixed(lv.invalidation)] : null]} />
    <p className={styles.note}>{LEVELS_LABEL}{lv.method ? ` · method ${lv.method}` : ''}{lv.configVersion ? ` · config ${lv.configVersion}` : ''}. Measured from the entry; trade R from the stop recorded at entry.</p>
  </>;
}

function Facts({p, day}) {
  const moves = stopMoves(p);
  const adds = eventsOf(p).filter(e => e.type === 'POSITION_ADDED');
  const facts = [
    ...moves.map(m => `Stop moved${m.from != null ? ` ${fixed(m.from)} →` : ' to'} ${fixed(m.to)} at ${istHM(m.at) || DASH} (${m.who}); trade R stays measured from the stop recorded at entry`),
    ...adds.map(e => `${istHM(e.at) || DASH} ${e.message || 'Added to the position'}`),
    isNum(day?.entries_today) ? `Trades today: ${fmtInt(day.entries_today)} (count only)` : null,
    isNum(day?.minutes_since_last_loss) ? `Last loss closed ${Math.round(Number(day.minutes_since_last_loss))} min ago` : null,
  ].filter(Boolean);
  if (!facts.length) return null;
  return <ul className={styles.facts} aria-label="Facts">{facts.map(f => <li key={f}>{f}</li>)}</ul>;
}

/** T-391.BE1 Kite fills table: each fill of the leg from the Tracker; the placeholder stays for older payloads. */
function FillsTable({p}) {
  const ft = fillsTable(p);
  if (!ft.available) return <p className={styles.note} data-testid="fills-unavailable">Kite fills table: {ft.text}.</p>;
  return <>
    <p className={styles.dim} data-testid="fills-count">{ft.text}</p>
    {ft.rows.length ? <table className={styles.table} data-testid="fills-table">
      <thead><tr><th>Time</th><th>Side</th><th>Qty</th><th>Price</th><th>Entry / exit</th><th>Trade id</th><th>Order id</th></tr></thead>
      <tbody>{ft.rows.map(r => <tr key={r.key}><td className={styles.num}>{r.time}</td><td>{r.side}</td><td className={styles.num}>{r.qty}</td>
        <td className={styles.num}>{r.price}</td><td>{r.effect}</td><td className={styles.num}>{r.tradeId}</td><td className={styles.num}>{r.orderId}</td></tr>)}</tbody>
    </table> : null}
  </>;
}

// T-2101: profit steps per lot from the Tracker (option_guide.profit_steps): the premium is exact (average, lot, charges),
// the underlying level is a delta approximation and says so
function ProfitSteps({p}) {
  const ps = p.profit_steps;
  if (!ps || !Array.isArray(ps.steps) || !ps.steps.length) return null;
  const under = p.underlying || 'Underlying';
  return <div data-testid="profit-steps">
    <p className={styles.note}>Profit steps per lot: premium needed (exact, after charges from your average) · {under} level ({ps.underlying_label || 'approx.'})</p>
    <ul className={styles.facts}>{ps.steps.map(s => <li key={s.label} data-testid={`profit-step-${s.kind === 'TARGET' ? s.label : s.rupees_per_lot}`}>
      {s.label}: premium ₹{fixed(s.premium)}{isNum(s.net_per_lot) ? ` · nets ${exactMoney(s.net_per_lot, {sign: true})} per lot` : ''}
      {isNum(s.underlying_approx) ? ` · ${under} ≈ ${formatNumber(s.underlying_approx, 'en-IN', {maximumFractionDigits: 1})}` : ''}
    </li>)}</ul>
    {ps.unavailable?.underlying ? <p className={styles.dim}>{under} levels: {UNAVAILABLE} ({ps.unavailable.underlying})</p> : null}
  </div>;
}

// T-2100: a carried option's time facts (the Tracker's time_facts.carry, in words by lib/carry-words.js): expiry and
// sessions left, the approximate time-decay holding cost per lot per day, and the overnight gap note
function CarryFacts({ts}) {
  const c = ts?.carry;
  if (!c) return null;
  return <ul className={styles.facts} data-testid="carry-facts">
    <li data-testid="carry-expiry">{c.expiry}</li>
    <li data-testid="carry-cost" title={c.costTitle || undefined}>{c.cost}</li>
    <li data-testid="carry-gap">{c.gap}</li>
  </ul>;
}

/** T-2764: the expected change at the GIFT NIFTY implied open (the Tracker's at_open), in few words (owner 5 Nov): a leg
 * (the Now card) or, with `total`, the book's block led by the implied open ("open ~+1.7% · approx · At open ≈ +₹X").
 * The basis, inputs and reasons are the tooltip; a leg that is not valued shows a muted "At open —". Advisory only. */
export function AtOpenLine({a, p, testId = 'at-open', total = false}) {
  const v = atOpenText(a, p);
  const lead = total ? openWords(a) : null;
  if (!v && !lead) return null;
  const text = [lead, v?.text && !(lead && !v.valued) ? v.text : null].filter(Boolean).join(' · ');
  return <p className={styles.note} data-testid={testId} data-tone={v?.valued ? v.tone : undefined} data-muted={v && !v.valued ? 'true' : undefined}
    title={(total ? atOpenBookTitle(a) : v?.title) || undefined}>
    {text} <Tag tier="info">RESEARCH</Tag></p>;
}

/** T-3217: the GIFT NIFTY read of the next open (trades/gift_read.py): for the book (`g`, with its held-back record and
 * time) or one leg (`r`: with or against it). Labelled a planning read; stale or missing says so and shows no direction. */
export function GiftReadLine({g, r, testId = 'gift-read'}) {
  const book = g ? giftBookText(g) : null;
  const legv = r ? giftLegText(r) : null;
  if (!book && !legv) return null;
  if (book) {
    return <div data-testid={testId} data-state={book.state}>
      <p className={styles.note}>{book.text} <Tag tier="info">{GIFT_READ_LABEL}</Tag></p>
      {book.record ? <p className={styles.dim} data-testid={`${testId}-record`}>{book.record} {book.note}</p> : null}
    </div>;
  }
  return <p className={styles.note} data-testid={testId} data-effect={legv.effect}>{legv.text} <Tag tier="info">{GIFT_READ_LABEL}</Tag></p>;
}

function OpenTrade({p, ctx}) {
  const qty = isNum(p.quantity) ? Math.abs(Number(p.quantity)) : null;
  const lot = isNum(p.lot_size) ? Number(p.lot_size) : null;
  const ts = timeState(p, ctx.now, ctx.config);
  const partial = partialExit(p);
  const reached = stopReached(p, ctx.now);
  const lv = levelReaders.positionLevels(p);
  const t = lv.targets;
  const verdict = verdictOf(p);
  const stale = ctx.strip?.stale;
  const priceStatus = positionPriceStatus(p, ctx.priceQuote, ctx.now);
  const urgentTime = Boolean(ts) && needsYouTier(ts.tier);   // T-2592: lib/alert-view.js
  const timeLine = ts ? <p className={ts.tier === 'critical' ? styles.crit : ts.tier === 'action' ? styles.warn : styles.note} data-testid="time-state">
    {ts.word ? <b>{ts.word} · </b> : null}{ts.line}{ts.squareOffCharge ? ` · ${ts.squareOffCharge}` : ''}
  </p> : <p className={styles.note}>Time facts: {UNAVAILABLE} (your trade record sent no entry or exit times for this trade)</p>;
  return <>
    {stale ? <p className={styles.warn}>Prices are STALE (last Kite read {istHM(ctx.strip.lastSync)}): P&amp;L is as of then and stop alerts are paused.</p> : null}
    {reached ? <p className={styles.crit} data-testid="stop-reached">STOP REACHED: {stopReachedText(reached)}</p> : null}
    {urgentTime ? timeLine : null}
    {ts?.expiresToday ? <p className={styles.warn} data-testid="expires-today">EXPIRES TODAY{ts.expiryNote ? `: ${ts.expiryNote.replace(/^EXPIRES TODAY:\s*/, '')}` : ''}{physicalSettlementNote(p, ctx.config) ? ` · ${physicalSettlementNote(p, ctx.config)}` : ''}</p> : null}
    {partial ? <p className={styles.note} data-testid="partial-exit">{partial.text}{partial.chargesNote ? ` · ${partial.chargesNote}` : ''}</p> : null}
    <Details>
    <KV items={[
      ['Side · qty', `${p.side || DASH} ${qty != null ? fmtInt(qty) : DASH}${qty != null && lot ? ` (${fmtInt(qty / lot)} × ${fmtInt(lot)})` : ''}`],
      ['Average entry', `${fixed(p.avg_price)}`, undefined, p.avg_basis ? `Basis: ${plainBasis(p.avg_basis).text}` : undefined],
      [isOption(p) ? 'LTP (premium)' : 'LTP', `${fixed(p.ltp)}${stale ? ' (STALE)' : ''} · ${priceStatus.text}`, undefined, priceStatus.title || (ctx.strip?.lastSync ? `Kite read ${istHM(ctx.strip.lastSync)}` : undefined)],
      ['Open P&L', `${exactMoney(p.open_pnl, {sign: true})} · ${signedNumber(p.pnl_pct, 2, '%')}`, stale ? undefined : tone(p.open_pnl), plainBasis(p.open_pnl_basis || p.gross_since_entry_reason).text || undefined],
      bookedWords(p, ctx.strip?.view) ? ['Lots already sold', bookedWords(p, ctx.strip?.view), undefined, 'Booked from lots already sold; not in the open figure. Kite drops this from its book at its next reset.'] : null,
      ['Now', isNum(p.risk_now?.r_multiple_now) ? fmtTradeR(p.risk_now.r_multiple_now) : `trade R ${UNKNOWN} (no stop recorded at entry)`],
      ['Current stop', isNum(lv.stop) ? `${fixed(lv.stop)} · ${stopSourceWord(lv.source)}` : `${UNKNOWN_VALUE}: no stop set`],
      t[0] != null ? ['T1', `${fixed(t[0])}${qty != null && isNum(p.avg_price) ? ` · ${exactMoney((Number(t[0]) - Number(p.avg_price)) * qty * (p.side === 'SELL' ? -1 : 1), {sign: true})}` : ''}`] : null,
      t[1] != null ? ['T2', `${fixed(t[1])}${qty != null && isNum(p.avg_price) ? ` · ${exactMoney((Number(t[1]) - Number(p.avg_price)) * qty * (p.side === 'SELL' ? -1 : 1), {sign: true})}` : ''}`] : null,
    ]} />
    {urgentTime ? null : timeLine}
    <CarryFacts ts={ts} />
    {verdict ? <p className={styles.note} title={`Rule level state ${verdict.reason || verdict.action}: from the rule stop, trail and targets only`}>Rule levels state: {verdict.headline} <span className={styles.dim}>(why: {String(verdict.reason || verdict.action).replace(/_/g, ' ').toLowerCase()}; decision support, not advice)</span></p> : null}
    <Facts p={p} day={ctx.day} />
    <FillsTable p={p} />
    </Details>
  </>;
}

function ClosedTrade({p}) {
  return <Details>
    <KV items={[
      ['Entry', `${shortIstDay(p.entry_at) || DASH} ${istHM(p.entry_at) || DASH} @ ${fixed(p.entry_price)}`, undefined, p.entry_at_basis || undefined],
      ['Exit', `${shortIstDay(p.exit_at) || DASH} ${istHM(p.exit_at) || DASH} @ ${fixed(p.exit_price)}`, undefined, p.exit_price_basis || undefined],
      ['Qty', `${fmtInt(p.quantity)}${isNum(p.lots) ? ` (${fmtInt(p.lots)} lot${Number(p.lots) === 1 ? '' : 's'})` : ''}`],
      ['Hold', fmtHold(p.hold_minutes)],
      ['P&L (gross since entry)', exactMoney(p.gross_since_entry, {sign: true}), tone(p.gross_since_entry), p.gross_since_entry_basis || p.gross_since_entry_reason || undefined],
      exitSourceOf(p) ? ['Exit source', exitSourceOf(p).text, undefined, p.exit_source_basis || undefined] : null,
    ]} />
    {stopMoves(p).length ? <ul className={styles.facts}>{stopMoves(p).map(m => <li key={`${m.at}-${m.to}`}>Stop moved{m.from != null ? ` ${fixed(m.from)} →` : ' to'} {fixed(m.to)} at {istHM(m.at) || DASH} ({m.who}); trade R stays measured from the stop recorded at entry</li>)}</ul> : null}
    <FillsTable p={p} />
  </Details>;
}

/** T-977: how the orders met the book (placement to fill, limit vs the best bid / ask at placement, changes, cancelled
 *  attempts) and the Tracker's lesson line. Facts about execution from your own order history, not advice. */
function Execution({p}) {
  const ex = executionOf(p);
  if (!ex.available) return <p className={styles.note} data-testid="execution-unavailable">Execution facts: {UNAVAILABLE} ({ex.reason}).</p>;
  return <div data-testid="execution-facts">
    {ex.lesson ? <p className={styles.learnBox} data-testid="execution-lesson"><b>Exit:</b> {ex.lesson}</p> : null}
    {ex.entryLesson ? <p className={styles.note} data-testid="execution-entry-lesson"><b>Entry:</b> {ex.entryLesson}</p> : null}
    <Details label="Details: orders and the book at placement">
      {/* live 23 Oct: ten one-fact columns ran past the drawer's right edge (Price changes, Cancelled attempts and Contract
          volume cut off). Five columns, each fact on its own line, so the table fits the drawer and no figure is split. */}
      <table className={`${styles.table} ${styles.execTable}`} data-testid="execution-table" aria-label="Orders of this trade">
        <thead><tr><th>Order</th><th>Placed → filled</th><th>Limit and the book at placement</th><th>Changes</th><th>Contract volume</th></tr></thead>
        <tbody>{ex.rows.map(r => <tr key={r.key}><td>{r.role} · {r.order}</td>
          <td><span className={styles.num}>{r.placed}</span> → <span className={styles.num}>{r.filled}</span><span className={styles.cellLine}>waited {r.wait}</span></td>
          <td><span className={styles.num}>limit {r.limit}</span><span className={styles.cellLine}>{r.book}</span><span className={styles.cellLine}>{r.touch}</span></td>
          <td><span className={styles.cellLine}>price changes {r.changes}</span><span className={styles.cellLine}>{r.cancelled === 'none' ? 'no cancelled attempt' : r.cancelled}</span></td><td>{r.liquidity}</td></tr>)}</tbody>
      </table>
      <p className={styles.dim} title={plainBasis(ex.basis).title}>{plainBasis(ex.basis).text}</p>
    </Details>
  </div>;
}

function Review({p, ctx}) {
  const review = closedReview(p, ctx);
  const out = outcomeLabel(p);
  const after = exitAfterStop(p);
  const sq = squareOffFact(p, ctx.config);
  return <>
    <Execution p={p} />
    {out.noStop ?<p className={styles.warn}>No stop was recorded: {p.no_stop_reason || 'none was set while the trade was open'}. Trade R is never guessed.</p> : null}
    {p.exit_slip?.text ? <p className={styles.crit} data-testid="exit-slip">Stop slip: {IN(p.exit_slip.points)} pts · {exactMoney(p.exit_slip.rupees)}{isNum(p.exit_slip.of_trade_risk) ? ` · ${IN(p.exit_slip.of_trade_risk)} trade R` : ''} past the stop {fixed(p.exit_slip.stop)}</p> : null}
    {sq ? <p className={styles.warn} data-testid="square-off">{sq}</p> : null}
    <p className={styles.learnBox} data-testid="to-learn"><b>To learn:</b> {review.learn} <span className={styles.dim}>From your own rules and fills, not advice.</span></p>
    <Details label="Details: money, rule checks and sources">
    <KV items={[
      ['Gross since entry', exactMoney(p.gross_since_entry, {sign: true}), tone(p.gross_since_entry), p.gross_since_entry_basis || p.gross_since_entry_reason || undefined],
      ['Charges since entry', exactMoney(p.charges_since_entry), undefined, p.charges_since_entry_basis || p.charges_since_entry_reason || undefined],
      ['Net since entry', exactMoney(p.net_since_entry, {sign: true}), tone(p.net_since_entry), p.net_since_entry_basis || p.net_since_entry_reason || undefined],
      ['P&L today', exactMoney(p.pnl_today, {sign: true}), tone(p.pnl_today), p.pnl_today_basis || p.pnl_today_reason || undefined],
      ['Charges today', exactMoney(p.charges_today), undefined, p.charges_today_basis || p.charges_today_reason || undefined],
      ['Net today', exactMoney(p.net_today, {sign: true}), tone(p.net_today), p.net_today_basis || p.net_today_reason || undefined],
      ['trade R gross / net', `${isNum(p.r_gross) ? fmtTradeR(p.r_gross) : `trade R ${UNKNOWN}`} / ${isNum(p.r_net) ? fmtTradeR(p.r_net) : `trade R ${UNKNOWN}`}`, undefined, p.r_basis || undefined],
      ['Outcome', `${out.label}`, undefined, out.title],
      ['MAE / MFE', unavailableText('not recorded')],
      ['After the exit', unavailableText('price after the exit not recorded')],
    ]} />
    <p className={styles.dim} data-testid="pnl-contract-basis">Trade figures · since entry and today; basis and unknown reasons are attached to each figure.</p>
    {after ? <p className={styles.note}>{after}</p> : null}
    <table className={styles.table} aria-label="Rule checks">
      <thead><tr><th scope="col">Rule</th><th scope="col">Result</th><th scope="col">From</th></tr></thead>
      <tbody>{review.checks.map(ch => <tr key={ch.id} data-status={ch.status}><td>{ch.label}</td><td><Tag tier={ch.status === 'KEPT' ? 'ok' : ch.status === 'BROKEN' ? 'decide' : 'info'}>{checkWord(ch.status)}</Tag></td><td title={plainBasis(ch.detail).title}>{plainBasis(ch.detail).text}</td></tr>)}</tbody>
    </table>
    <p className={styles.dim}>MAE / MFE: how far the trade went against you at its worst and in your favour at its best, while it was open.</p>
    </Details>
  </>;
}

/** Step 4: the stop trade R uses (recorded at entry), the current stop, the money to the stop (lib/open-risk.js tradeRisk) and per lot in ₹ (facts, T-885). */
function Risk({p, ctx, open}) {
  const entry = entryStopOf(open ? p : {...p, exit_at: p.exit_at ?? null});
  const sizing = open ? sizingOf(p) : null;
  const risk = open ? tradeRisk(p) : null;
  const qty = isNum(p.quantity) ? Math.abs(Number(p.quantity)) : null, lot = isNum(p.lot_size) ? Number(p.lot_size) : null;
  return <>
    {open && !isNum(p.risk_now?.stop) ? <p className={styles.warn}>NO STOP: risk and trade R cannot be measured and no stop alert can fire.</p> : null}
    <Details>
    <KV items={[
      ['Stop recorded at entry (trade R uses this)', entry.stop != null ? `${fixed(entry.stop)} · ${stopSourceWord(entry.source)}${entry.at ? ` · ${istHM(entry.at)}` : ''}` : `${UNKNOWN_VALUE}: none recorded`],
      open ? ['Current stop', isNum(p.risk_now?.stop) ? `${fixed(p.risk_now.stop)} · ${stopSourceWord(p.risk_now.stop_source)}` : `${UNKNOWN_VALUE}: no stop set`] : null,
      open ? ['Money to the current stop', risk.state === 'unknown' ? `${UNKNOWN_VALUE}: ${plainBasis(risk.reason).text}` : risk.text, ['unknown', 'nostop'].includes(risk.state) ? 'act' : undefined,
        [risk.title, risk.entryCharges !== null ? `entry charges ${exactMoney(risk.entryCharges)}, exit charges ${exactMoney(risk.exitCharges)}, exit slippage ${exactMoney(risk.exitSlippage)}` : ''].filter(Boolean).join(': ')] : null,
      open ? ['Risk per lot (entry stop, gross)', sizing && isNum(sizing.oneLotRisk) ? exactMoney(sizing.oneLotRisk) : `${UNKNOWN_VALUE}: no stop recorded at entry`, undefined, sizing?.text || undefined] : null,
      open ? ['Lots held', qty != null && lot ? fmtInt(qty / lot) : DASH] : null,
    ]} />
    <p className={styles.note}>When both existed at entry, trade R uses the rule stop; otherwise your first stop. Risk now uses the farther stop from price, with entry and exit charges and exit slippage.</p>
    </Details>
  </>;
}

const NA_STEPS = (open, learn, p) => [
  `Alert · none: this is your trade, not a MarketMind alert (${unavailableText('your trade record sends no alert or idea link for personal legs')}). ${learn.alert || ''}`,
  `Evidence · not an idea. ${learn.evidence || ''}`,
  `Approval · your own trade. ${learn.approval || ''}`,
  ...(open && !p.user_plan ? ['Plan · none set. Add your stop to start plan alerts.'] : []),
  ...(open ? [`Outcome · written when it closes. ${learn.outcome || ''}`] : []),
];

/** The one-line head of the selected trade: name, where it is, its state chip, why, the chart link (F) and Copy Kite symbol.
 *  T-1479: the name is never cut, so the controls say less ("Why?", "Chart (F)"; their full names are their labels) and
 *  the state words shrink first; a name too long for one line wraps the head to a second line. */
export function TradeHead({row, ctx}) {
  if (!row) return <p className={styles.headEmpty} data-testid="trade-head">Select a trade on the left to see its cards.</p>;
  const p = row.p, open = row.kind === 'open';
  const chip = rowChip(row, ctx);
  const name = displayNameOf(p);
  const expiry = kiteExpiryLabel(p.expiry);
  const product = p.product ? String(p.product).toUpperCase() : null;
  const where = open ? (p.carried ? 'Open · carried' : 'Open now') : istDay(p.exit_at) === istDay(ctx.now) ? 'Closed today' : `Closed ${shortIstDay(p.exit_at) || DASH}`;
  // T-2513 (T-1896, was on the Desk's My trades row): how the open trade lines up with its linked alert, from the shell's feed
  const evidence = open ? tradeEvidence(feedRowOf(ctx.feed, p)) : null;
  return <div className={styles.head} data-testid="trade-head">
    <h2 className={styles.headName} title={name}><ContractLink contract={{...p, positionId: p.id, label: name}} data-testid="trade-head-quick-view">{name}</ContractLink></h2>
    <span className={styles.headKind} title={`${where}${product ? ` · ${product}` : ''}${expiry ? ` · expiry ${expiry}` : ''} · not linked to an idea`}>
      {where}{product ? <> · <Tag tier="info">{product}</Tag></> : ` · product ${UNKNOWN}`}{expiry ? ` · expiry ${expiry}` : ''}</span>
    <Tag tier={chip.tier}>{chip.word}</Tag>
    {evidence ? <span title={evidence.title} aria-label={`Trade evidence: ${evidence.word}. ${evidence.reason}`} data-testid="trade-evidence">
      <Tag tier="info">Evidence · {evidence.word}</Tag></span> : null}
    <Popover wrapClassName={styles.whyWrap} triggerClassName={styles.why} panelClassName={styles.whyText} trigger="Why?" label="Why am I seeing this?" width={520}>{WHY[chip.why] || ''}</Popover>
    <span className={styles.headActs}>
      {p.underlying ? <a className={styles.btn} href={`/chart?symbol=${encodeURIComponent(p.underlying)}`} target="_blank" rel="noreferrer"
        aria-keyshortcuts="F" data-chart-link="true" aria-label={`${p.underlying} chart (F)`} title={`Opens the ${p.underlying} Live chart page in a new tab; nothing is loaded here until you ask`}>Chart (F)</a> : null}
      <CopyKiteSymbol symbol={p.tradingsymbol} exchange={p.exchange} compact />
    </span>
  </div>;
}

// owner 5 Nov 2026 ("Trail moved 656.00" for a stop moved to 594.30, "Target 1 hit 585.05" for a target of 576.65): an
// event shows the LEVEL it is about (the target, the stop moved to, the stop hit) and, when different, what traded
export function eventLine(e) {
  // T-2794: the opened event says the entry the page uses (the trades service's average now), never the price that
  // traded when the position was first seen (that, and an average first recorded, are in its tooltip)
  if (e.type === 'PERSONAL_OPENED' && isNum(e.entry)) return `Opened · ${e.side} ${e.quantity} · average ₹${fixed(e.entry)}`;
  // T-2792: a held trade's levels followed the latest signal (or a looser signal stop was refused): the Tracker's line
  // owner 5 Nov 2026: "Targets extended 13:20 · T4 164.90 · ..." (the rule's extension after the last target)
  if (['LEVELS_UPDATED', 'SIGNAL_STOP_NOT_APPLIED', 'TARGETS_EXTENDED', 'PLAN_RESTARTED'].includes(e.type) && e.summary) return String(e.summary);
  // T-3194: a price through the stop that was not believed; the Tracker's whole reading is the line's tooltip
  if (e.type === 'STOP_PRICE_DOUBT') return `${String(e.message || '').includes('Read again') ? 'Opening price, read again' : 'Price not believable'}${isNum(e.price) ? ` · ${fixed(e.price)}` : ''}${isNum(e.level) ? ` against the stop ${fixed(e.level)}` : ''}`;
  if (e.type === 'TRAIL_MOVED' && isNum(e.level)) return `Stop trailed to ₹${fixed(e.level)}${isNum(e.price) ? ` (peak ₹${fixed(e.price)})` : ''}`;
  if (isNum(e.level)) return `${eventLabel(e)} · ${fixed(e.level)}${isNum(e.price) && Math.abs(Number(e.price) - Number(e.level)) > 1e-6 ? ` (traded ${fixed(e.price)})` : ''}`;
  return `${eventLabel(e)}${isNum(e.price) ? ` · ${fixed(e.price)}` : ''}`;
}

function EventsList({p, now}) {
  const events = eventsOf(p).length ? sortedEvents(eventsOf(p)) : null;
  if (events) return <ul className={styles.tl}>{events.map(e => <li key={`${e.type}-${e.at}`}><span className={styles.num}>{istEventTime(e.at, now) || DASH}</span><span title={eventMessage(e)}>{eventLine(e)}</span></li>)}</ul>;
  if (Array.isArray(p.events) && p.events.length) return <><ul className={styles.tl}>{p.events.map((e, i) => <li key={`${e}-${i}`}><span className={styles.num}>{DASH}</span><span>{eventLabel({type: e, retired: Array.isArray(p.retired_events) && p.retired_events.includes(e)})}</span></li>)}</ul><p className={styles.dim}>Event times are kept for today&apos;s legs only.</p></>;
  return <EmptyState title="No events recorded for this trade" reason="Stop moves, target hits and exits show here as your trade record records them." />;
}

// owner 5 Nov 2026 ("each fact once, in its home card"): an open leg's Now drawer adds only the price now (and the spot);
// the P&L is the card's big figure, entry, stop and targets are Targets & stop's, trade R is At the stop's (keyCards)
function KeyFigures({p, ctx, open}) {
  const cards = keyCards(p, {open, stale: ctx.strip?.stale, lastSync: ctx.strip?.lastSync, now: ctx.now});
  return <dl className={`${styles.cards} fit-grid`} aria-label="Key figures" data-testid="trade-key-figures">
    {cards.map(c => <div key={c.key} className={styles.cardK} data-unknown={c.unknown ? 'true' : undefined}>
      <dt>{c.label}</dt>
      <dd className={styles.num} data-tone={c.tone}>{c.tone === 'up' ? <span className={styles.srOnly}>up </span> : c.tone === 'down' ? <span className={styles.srOnly}>down </span> : null}{c.value}</dd>
      <dd className={styles.cardSub}>{c.sub}</dd>
      {c.spot ? <dd className={styles.cardSub} data-testid="underlying-spot" title={c.spot.title}>{c.spot.text}</dd> : null}
    </div>)}
  </dl>;
}

// whole rupees in the ladder, signed, the ₹ said once in the header (the paise are in the drawer's figures), so every
// level is one short line in the narrow card (T-1472)
const wholeRupees = v => (isNum(v) ? `${Number(v) > 0 ? '+' : Number(v) < 0 ? '−' : ''}${formatNumber(Math.round(Math.abs(Number(v))), 'en-IN')}` : '');

function Ladder({p, open, now}) {
  const ladder = priceLadder(p, {open, now});
  // owner 5 Nov 2026: the underlying level at which the premium reaches each level (modelled), its own column named
  // after the leg's underlying (NIFTY, BANKNIFTY, a stock); absent when it could not be modelled
  const under = open && isOption(p) && Array.isArray(p.underlying_at?.levels) && p.underlying_at.levels.length ? p.underlying_at : null;
  if (!ladder) return <p className={styles.note}>Price ladder: fewer than three prices of this trade are known.</p>;
  // T-1472 (owner 23 Oct: "no scroll in targets card"): one line per level (its note is the tooltip), with the rupees
  // from your entry for the whole position and for one lot. T-1537: one unit per column; the invalidation is an
  // underlying level (index points or a share price), so it sits in its own section under its own unit, never under
  // the premium header
  const rung = r => <li key={r.key} data-kind={r.kind} data-missing={r.missing ? 'true' : undefined} data-testid={`ladder-${r.key}`} title={`${r.label}: ${r.note}`}>
    <span className={styles.rung} aria-hidden="true" />
    <span className={styles.rLabel}>{r.label}{r.hit ? <small className={styles.dim} data-testid={`ladder-${r.key}-hit`}> · {r.hit}</small> : null}</span>
    {r.kind === 'invalid' ? <span className={`${styles.num} ${styles.spanNums}`}>{r.value}</span> : <>
      <span className={styles.num}>{r.value}</span>
      {under ? <span className={styles.num} data-testid={`ladder-${r.key}-under`}>{isNum(r.underlyingAt) ? fixed(r.underlyingAt) : ''}</span> : null}
      <span className={styles.num} data-tone={r.tone}>{wholeRupees(r.rupeesN)}</span>
      <span className={styles.num} data-tone={r.tone} data-testid={`ladder-${r.key}-lot`}>{wholeRupees(r.perLotN)}</span>
    </>}
  </li>;
  const invalid = ladder.find(r => r.kind === 'invalid');
  return <div className={styles.ladder} aria-label="Price ladder, highest first" data-testid="price-ladder" data-under={under ? 'true' : undefined}>
    <div className={styles.ladderHead}><span>{isOption(p) ? 'Level · premium ₹' : 'Level · ₹'}</span><span title={isOption(p) ? 'The option premium, per unit' : 'Price per unit'}>Price</span>{under ? <span title={`${under.name} level at which the premium reaches this level: ${under.label}, ${under.basis || ''}`} data-testid="ladder-under-head">{`${under.name} at`}</span> : null}<span title="The whole position, from your entry, before charges and slippage">Position · before charges</span><span title="Rupees per lot (one exchange lot), from your entry, before charges">Per lot</span></div>
    <ol data-testid="ladder-premium">{ladder.filter(r => r.kind !== 'invalid').map(rung)}</ol>
    {invalid ? <>
      <div className={`${styles.ladderHead} ${styles.ladderUnder}`} data-testid="ladder-underlying-head"><span title={invalid.note}>{`${invalid.underlying} level · ${invalid.unit}`}</span></div>
      <ol data-testid="ladder-underlying">{rung(invalid)}</ol>
    </> : null}
  </div>;
}

/**
 * The selected trade as template cards (T-1394 3.3: half-height; "more" grows a card or opens the drawer; the title
 * opens the drawer). Every fact of the old seven-step file is in one of them; nothing is computed here.
 */
/** T-2559: while the trades and positions are being read (no trade to select yet) the trade's cards show their titles and
 *  the shared loading skeleton (an open trade's cards, the usual first selection), never a blank box. */
export const PENDING_TRADE_CARDS = Object.freeze([['targets', 'Targets & stop'], ['now', 'Now'], ['stop', 'At the stop'], ['plan', 'Your plan and GTT'],
  ['trade', 'Fills and orders'], ['events', 'Events'], ['basis', 'How the money is counted']]);
export function pendingTradeCards() {
  return PENDING_TRADE_CARDS.map(([id, title]) => ({id, title, body: <Loading label={`Loading ${title}`} lines={2} />}));
}

export function tradeCards(row, ctx) {
  if (!row) return [];
  const p = row.p, open = row.kind === 'open';
  // T-2241: a closed leg of the lean list (view=list) shows its cards once its whole file (execution, fills, full review,
  // levels, charges) is read from the per-trade route; until then one card says so (or why it failed), never a card
  // drawn from the list facts as if the rest were missing
  if (!open && p?.view === 'list') {
    return [{id: 'file', title: 'Trade file', body: ctx?.tradeFileError
      ? <div data-testid="trade-file-error"><ErrorState what="this trade's file" onRetry={ctx.tradeFileRetry} detail={ctx.tradeFileError} /></div>
      : <Loading label="Reading this trade's file" />}];
  }
  const learn = ctx.learn ? LEARN : {};
  const stale = ctx.strip?.stale;
  const at = ctx.strip?.lastSync || null;
  const age = open && at ? {asOf: at, staleAfterS: ctx.config?.staleSeconds || 60, closed: Boolean(ctx.strip?.marketClosed)} : {};
  const qtyAbs = isNum(p.quantity) ? Math.abs(Number(p.quantity)) : null;
  const lot = isNum(p.lot_size) ? Number(p.lot_size) : null;
  const reached = open ? stopReached(p, ctx.now) : null;
  const ts = open ? timeState(p, ctx.now, ctx.config) : null;
  const partial = open ? partialExit(p) : null;
  const verdict = open ? verdictOf(p) : null;
  const risk = open ? riskSentence(p) : null;
  const entryStop = entryStopOf(open ? p : {...p, exit_at: p.exit_at ?? null});
  const lv = ruleLevels(p);
  // owner 5 Nov 2026: the lead names the next target not yet reached (a recorded TARGET_n_HIT is reached)
  const reachedN = open ? Number(p.level_hits?.targets_hit) || 0 : 0;
  const lvNext = lv.rows.find(r => /^t\d+$/.test(r.key) && Number(r.key.slice(1)) > reachedN);
  // owner 5 Nov 2026 13:05: the next target may be the rule's extension after the last target (named, with its
  // distance); a next target the price passed after a recorded stop hit is no target to come (the plan ended there)
  const lvExt = open ? extendedOf(p) : null;
  // owner 5 Nov 2026 13:45: held past the rule stop, the rule plan restarted (no stop hit since the restart)
  const restartAt = open && p.level_hits?.restart && !p.level_hits?.stop ? istHM(p.level_hits.restart.at) : null;
  const restartWords = restartAt ? `Past rule stop, plan restarted ${restartAt}: ` : '';
  const nextN = lvNext ? Number(lvNext.key.slice(1)) : null;
  const sgn = String(p.side || '').toUpperCase() === 'SELL' ? -1 : 1;
  const passedAfterStop = Boolean(lvNext && open && p.level_hits?.stop && isNum(p.ltp) && sgn * (Number(p.ltp) - lvNext.value) >= 0);
  const nextWords = !lvNext ? null
    : passedAfterStop ? `, T${nextN} ₹${fixed(lvNext.value)} passed after the stop was hit (the rule's plan ended at the stop)`
      : lvExt && nextN >= lvExt.from
        ? `, next target T${nextN} ₹${fixed(lvNext.value)} · ${lvExt.label}${isNum(p.ltp) ? ` · ₹${fixed(Math.abs(lvNext.value - Number(p.ltp)))} away` : ''}`
        : `, ${reachedN ? 'next' : 'first'} target ₹${fixed(lvNext.value)}`;
  const kiteLine = open ? kitePositionLine(ctx?.kite, p) : null;
  const sentence = open ? openSentence(p, {stale, lastSync: at}) : closedSentence(p);
  const money = open ? p.open_pnl : isNum(p.net_since_entry) ? p.net_since_entry : p.gross_since_entry;
  const gtt = p.broker_gtt;
  const gttOn = open && gtt && (gtt.triggers || []).length;
  // T-1472 (owner 23 Oct): "Targets & stop" and the result card share the first row (the first two cards; targets
  // declares the two rows its levels need), and the targets card never scrolls: every level is in its body; the rule detail is the drawer
  const targetsBody = <div className={styles.levels}><p className={styles.note} data-testid="levels-lead" title={lvExt?.title}>{lv.available ? `${restartWords}${lv.stopText}${nextWords || (reachedN ? `, targets reached up to T${reachedN}` : '')} (decision support, not advice).`
    : `Rule levels are ${UNAVAILABLE} for this trade.`}</p>{open && lv.available && p.levels?.source?.text
    ? <p className={styles.dim} data-testid="levels-source">Levels {p.levels.source.text}.</p> : null}<Ladder p={p} open={open} now={ctx.now} /></div>;
  const resultBody = <div data-testid="trade-summary">
    {/* owner 5 Nov: the open card's sentence repeated the price and average the tables show: it is the tooltip now */}
    <p className={styles.big} data-tone={stale ? undefined : tone(money)} title={open ? sentence : undefined}>{sentenceMoney(money, {sign: true})}<small> {open ? 'before charges' : isNum(p.net_since_entry) ? 'net after charges' : 'gross'}</small></p>
    {open ? <AtOpenLine a={p.at_open} p={p} /> : <p className={`${styles.lead} ${styles.clamp2}`} title={sentence} data-testid="trade-sentence">{sentence}</p>}
    {open ? <GiftReadLine r={p.gift_read} testId="leg-gift-read" /> : null}
    {stale ? <p className={styles.warn}>Prices are STALE (last Kite read {istHM(at)}): P&amp;L is as of then and stop alerts are paused.</p> : null}
    {reached ? <p className={styles.crit} data-testid="stop-reached">STOP REACHED: {stopReachedText(reached)}</p> : null}
    {/* a closed trade's outcome (rule tally) is part of its result card; the full review is that card's drawer */}
    {open ? null : <p className={styles.note} data-testid="rule-tally">{ruleTally(closedReview(p, ctx).checks)}</p>}
    {!open && chaseLine(closedReview(p, ctx).checks) ? <p className={styles.dim} data-testid="chase-line">{chaseLine(closedReview(p, ctx).checks)}</p> : null}
  </div>;
  return [
    // two rows beside the list in two columns (1366: the 4-row grid keeps every card on screen); three in three columns
    // (1673 and wider), where the ladder fills its column instead of leaving the cells below it empty
    {id: 'targets', title: 'Targets & stop', body: targetsBody,
      detail: <>{targetsBody}{open ? <ProfitSteps p={p} /> : null}<RuleLevels p={p} />{learn.idea ? <p className={styles.learnLine}>{learn.idea}</p> : null}</>},
    {id: 'now', title: open ? 'Now' : 'Result and outcome', ...age, body: resultBody,
      detail: <>{resultBody}<KeyFigures p={p} ctx={ctx} open={open} />{open ? null : <Review p={p} ctx={ctx} />}</>},
    {id: 'stop', title: 'At the stop', chip: open && !isNum(p.risk_now?.stop) ? <Tag tier="act">NO STOP</Tag> : null,
      body: <>
        {/* owner 5 Nov: the stop prices are Targets & stop's; this card keeps the rupee outcome and trade R (the sentence is the tooltip) */}
        {risk ? <p className={styles.riskLine} data-unknown={risk.unknown ? 'true' : undefined} data-testid="risk-sentence" title={plainBasis(risk.text).text}>{atStopWords(p, risk)}</p> : null}
        <p className={styles.lead} data-testid="step-lead" title={entryStop.stop != null ? 'A loss down to the stop at entry is 1 trade R: the risk you planned' : undefined}>{open ? (isNum(p.risk_now?.r_multiple_now) ? `Trade R now ${fmtTradeR(p.risk_now.r_multiple_now).replace(' trade R', '')}` : `Trade R ${UNKNOWN_VALUE}`) : entryStop.stop != null ? '1 trade R = the loss down to the stop at entry' : `Trade R ${UNKNOWN_VALUE}: no stop at entry`}</p>
        {open ? <SetStopForm position={p} onSave={ctx.onSetPlan} /> : null}
        {learn.risk ? <p className={styles.learnLine}>{learn.risk}</p> : null}
      </>,
      full: <Risk p={p} ctx={{...ctx, hideSetStop: true}} open={open} />},
    // a closed trade's plan card held only its stop at entry (also in "At the stop"): it is shown only when it has a fact of
    // its own (product reconciled), so a closed trade's cards fit the grid without hiding one behind More (T-1472)
    ...(open || p.product_reconciliation ? [{id: 'plan', title: 'Your plan and GTT', chip: open && gtt ? <Tag tier={gttOn ? 'ok' : 'info'}>{gttOn ? 'GTT ON' : 'NO GTT'}</Tag> : null,
      body: <>
        {open ? <TrackWithPlan key={p.id} offer={adoptOffer(feedRowOf(ctx.feed, p), p)} onAdopt={ctx.onAdoptPlan} /> : null}
        {open && gtt ? <p className={styles.note} data-testid="broker-gtt">Broker GTT: {(gtt.triggers || []).length
          ? gtt.triggers.map(t => `${String(t.label).replaceAll('_', ' ')} ${fixed(t.trigger)} · limit ${fixed(t.price)} · qty ${t.quantity}${t.covers_position ? '' : ' (partial quantity)'}`).join(' / ')
          : String(gtt.status).replaceAll('_', ' ')}. Separate from rule risk; execution is not guaranteed.</p> : null}
        {ts ? <p className={ts.tier === 'critical' ? styles.crit : ts.tier === 'action' ? styles.warn : styles.note} data-testid="time-state">{ts.word ? <b>{ts.word} · </b> : null}{ts.line}{ts.squareOffCharge ? ` · ${ts.squareOffCharge}` : ''}</p>
          : open ? <p className={styles.note}>Time facts: {UNAVAILABLE} (your trade record sent no entry or exit times for this trade)</p> : null}
        <CarryFacts ts={ts} />
        {ts?.expiresToday ? <p className={styles.warn} data-testid="expires-today">EXPIRES TODAY{ts.expiryNote ? `: ${ts.expiryNote.replace(/^EXPIRES TODAY:\s*/, '')}` : ''}{physicalSettlementNote(p, ctx.config) ? ` · ${physicalSettlementNote(p, ctx.config)}` : ''}</p> : null}
        {partial ? <p className={styles.note} data-testid="partial-exit">{partial.text}{partial.chargesNote ? ` · ${partial.chargesNote}` : ''}</p> : null}
        {p.product_reconciliation ? <p className={styles.note} data-testid="product-reconciliation">Product reconciled: {p.product_reconciliation.from_product} → {p.product_reconciliation.to_product}. Average and P&amp;L use the original executed fills; the execution records are unchanged.</p> : null}
        {!open ? <p className={styles.note}>{entryStop.stop != null ? `Stop at entry ₹${fixed(entryStop.stop)} (${stopSourceWord(entryStop.source)}).` : `No stop was recorded at entry, so trade R is ${UNKNOWN}.`}</p> : null}
      </>,
      full: verdict ? <p className={styles.note} title={`Rule level state ${verdict.reason || verdict.action}: from the rule stop, trail and targets only`}>Rule levels state: {verdict.headline} <span className={styles.dim}>(why: {String(verdict.reason || verdict.action).replace(/_/g, ' ').toLowerCase()}; decision support, not advice)</span></p> : null}] : []),
    {id: 'trade', title: 'Fills and orders',
      body: <p className={styles.lead} data-testid="trade-lead">{open ? `Open lots (from your fills, oldest lots sold first): ${p.side || DASH} ${qtyAbs != null ? fmtInt(qtyAbs) : DASH}${qtyAbs != null && lot ? ` (${fmtInt(qtyAbs / lot)} × ${fmtInt(lot)})` : ''} at an average ₹${fixed(p.avg_price)}${openedWords(p, ctx.now) ? `, ${openedWords(p, ctx.now)}` : ''}.${kiteLine ? ` ${kiteLine}` : ''}`
        : `In at ${istHM(p.entry_at) || DASH}, out at ${istHM(p.exit_at) || DASH}${isNum(p.hold_minutes) ? ` (held ${fmtHold(p.hold_minutes)})` : ''}${exitSourceOf(p) ? ` · ${exitSourceOf(p).text}` : ''}.`}</p>,
      full: <>{open ? <OpenTrade p={p} ctx={ctx} /> : <ClosedTrade p={p} />}{learn.trade ? <p className={styles.learnLine}>{learn.trade}</p> : null}</>},
    // owner 7 Nov 2026: one in-place panel per held position, labelled AI (PullbackRead.jsx)
    ...(open ? [{id: 'pullback', title: 'Pullback read', chip: <Tag tier="info">AI</Tag>, body: <PullbackRead positionId={p.id} />}] : []),
    {id: 'events', title: 'Events', body: <div data-testid="trade-events"><EventsList p={p} now={ctx.now} /></div>},
    {id: 'basis', title: 'How the money is counted',
      // short facts in the card; the whole explanation (contract figures, terms, steps that do not apply, the page's
      // glossary) is the drawer only, so this card never needs a scrollbar (it hid 1,917 px when grown)
      body: <ul className={styles.facts} data-testid="basis-short">
        <li>P&amp;L: your own Kite fills, first in first out</li>
        <li>Charges: estimated from the charge rate table</li>
        <li>MarketMind never places, modifies or cancels an order</li>
      </ul>,
      detail: <>
        <p className={styles.note}>Profit and loss come from your own Kite fills, first in first out. Charges are estimated from the charge rate table. MarketMind never places, modifies or cancels an order.</p>
        <p className={styles.note}>Net is gross minus charges. Gross stays before charges until the trade closes.</p>
        <Details label="More">
          <PnlContractFigures items={p} testid="pnl-contract" />
          <PnlContractFigures items={p} scope="today" testid="pnl-contract-today" dayWords={ctx?.strip?.view?.is_today === false ? ctx.strip.view.words : null} />
          {!open ? <p className={styles.note} data-testid="charges-line" title={plainBasis(p.charges_since_entry_basis).title}>Charges: {exactMoney(p.charges_since_entry)} · {plainBasis(p.charges_since_entry_basis).text || `${UNAVAILABLE_VALUE}: ${plainBasis(p.charges_since_entry_reason).text || 'Your trade record did not send charges_since_entry'}`}</p> : null}
          <dl className={styles.terms} aria-label="What these words mean">{termsFor(p, {open}).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
          <ul className={styles.naRow} data-testid="na-steps" aria-label="Steps that do not apply to this trade">{NA_STEPS(open, learn, p).map(t => <li key={t} className={styles.naChip}>{t}</li>)}</ul>
        </Details>
      </>},
  ];
}
