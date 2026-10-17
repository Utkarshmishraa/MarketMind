'use client';
// T-391 trade file: one trade, one file, the same seven steps as the Orchestrator case file where they apply (N/A steps
// keep their place). Pure render from the Tracker payload, risk-day and config; the only write control is "Set my stop"
// (PC only), which records a stop for R and the outcome and places no order.
import {useState} from 'react';
import {
  DASH, LEVELS_LABEL, displayNameOf, eventLabel, fmtHold, fmtInt, fmtPct, fmtPrice, fmtRupees, isNum,
  kiteExpiryLabel, outcomeLabel, riskNowLine, sizingOf, sortedEvents, verdictOf,
} from '@/lib/personal-trades';
import CopyKiteSymbol from '../personal/CopyKiteSymbol';
import PnlContractFigures from '../personal/PnlContractFigures';
import SetStopForm from '../personal/SetStopForm';
import {
  closedReview, entryStopOf, eventsOf, exitAfterStop, exitSourceOf, fillsTable, fmtTradeR, istDay, istHM, partialExit,
  physicalSettlementNote, rowChip, ruleLevels, shortIstDay, squareOffFact, stopMoves, stopReached, stopReachedText, stopSourceWord,
  isOption, timeState, unavailableText, UNAVAILABLE, UNKNOWN,
  kitePositionLine,
} from './model';
import {closedSentence, keyCards, openSentence, priceLadder, riskSentence, ruleTally, termsFor} from './plain';
import {LEARN, WHY} from './teaching';
import {positionPriceStatus} from './live-prices';
import {executionOf} from './execution';
import {istEventTime} from '@/lib/ist-format';
import styles from './PersonalTradesV2.module.css';

const IN = v => Number(v).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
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

function Step({n, title, state, tag, learn, lead, children}) {
  return <section className={styles.step} data-state={state} aria-labelledby={`step-${n}`}>
    <div className={styles.stHead}>
      <span className={styles.stN} aria-hidden="true">{n}</span>
      <h3 id={`step-${n}`}>{title}</h3>
      {tag ? <Tag tier={tag[1]}>{tag[0]}</Tag> : null}
    </div>
    {lead ? <p className={styles.lead} data-testid="step-lead">{lead}</p> : null}
    {learn ? <p className={styles.learnLine}>{learn}</p> : null}
    {children}
  </section>;
}

const level = r => [r.label, `${fmtPrice(r.value)} · ${isNum(r.pts) ? `${r.pts >= 0 ? '+' : '−'}${IN(Math.abs(r.pts))} pts` : 'pts ' + UNKNOWN} · ${isNum(r.perLot) ? `${fmtRupees(r.perLot)}/lot` : `₹/lot ${UNKNOWN}`} · ${isNum(r.tradeR) ? fmtTradeR(r.tradeR) : `trade R ${UNKNOWN}`}`];

function RuleLevels({p}) {
  const lv = ruleLevels(p);
  if (!lv.available) return <p className={styles.note} data-testid="levels-unavailable">MIA rule levels: {unavailableText(lv.reason)}</p>;
  return <>
    <KV items={[...lv.rows.map(level),
      lv.invalidation != null ? [`${lv.underlying || 'Underlying'} invalidation`, fmtPrice(lv.invalidation)] : null]} />
    <p className={styles.note}>{LEVELS_LABEL}{lv.method ? ` · method ${lv.method}` : ''}{lv.configVersion ? ` · config ${lv.configVersion}` : ''}. Measured from the entry; trade R from the stop recorded at entry.</p>
  </>;
}

function Facts({p, day}) {
  const moves = stopMoves(p);
  const adds = eventsOf(p).filter(e => e.type === 'POSITION_ADDED');
  const facts = [
    ...moves.map(m => `Stop moved${m.from != null ? ` ${fmtPrice(m.from)} →` : ' to'} ${fmtPrice(m.to)} at ${istHM(m.at) || DASH} (${m.who}); trade R stays measured from the stop recorded at entry`),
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

function OpenTrade({p, ctx}) {
  const qty = isNum(p.quantity) ? Math.abs(Number(p.quantity)) : null;
  const lot = isNum(p.lot_size) ? Number(p.lot_size) : null;
  const ts = timeState(p, ctx.now, ctx.config);
  const partial = partialExit(p);
  const reached = stopReached(p);
  const lv = p.levels || {};
  const t = Array.isArray(lv.targets) ? lv.targets : [];
  const verdict = verdictOf(p);
  const stale = ctx.strip?.stale;
  const priceStatus = positionPriceStatus(p, ctx.priceQuote, ctx.now);
  const urgentTime = ts && (ts.tier === 'critical' || ts.tier === 'action');
  const timeLine = ts ? <p className={ts.tier === 'critical' ? styles.crit : ts.tier === 'action' ? styles.warn : styles.note} data-testid="time-state">
    {ts.word ? <b>{ts.word} · </b> : null}{ts.line}{ts.squareOffCharge ? ` · ${ts.squareOffCharge}` : ''}
  </p> : <p className={styles.note}>Time facts: {UNAVAILABLE} (the Tracker sent no time_facts)</p>;
  return <>
    {stale ? <p className={styles.warn}>Prices are STALE (last Kite read {istHM(ctx.strip.lastSync)}): P&amp;L is as of then and stop alerts are paused.</p> : null}
    {reached ? <p className={styles.crit} data-testid="stop-reached">STOP REACHED: {stopReachedText(reached)}</p> : null}
    {urgentTime ? timeLine : null}
    {ts?.expiresToday ? <p className={styles.warn} data-testid="expires-today">EXPIRES TODAY{ts.expiryNote ? `: ${ts.expiryNote.replace(/^EXPIRES TODAY:\s*/, '')}` : ''}{physicalSettlementNote(p, ctx.config) ? ` · ${physicalSettlementNote(p, ctx.config)}` : ''}</p> : null}
    {partial ? <p className={styles.note} data-testid="partial-exit">{partial.text}{partial.chargesNote ? ` · ${partial.chargesNote}` : ''}</p> : null}
    <Details>
    <KV items={[
      ['Side · qty', `${p.side || DASH} ${qty != null ? fmtInt(qty) : DASH}${qty != null && lot ? ` (${fmtInt(qty / lot)} × ${fmtInt(lot)})` : ''}`],
      ['Average entry', `${fmtPrice(p.avg_price)}`, undefined, `Basis ${p.avg_basis || DASH}`],
      [isOption(p) ? 'LTP (premium)' : 'LTP', `${fmtPrice(p.ltp)}${stale ? ' (STALE)' : ''} · ${priceStatus.text}`, undefined, priceStatus.title || (ctx.strip?.lastSync ? `Kite read ${istHM(ctx.strip.lastSync)}` : undefined)],
      ['Open P&L (Tracker gross since entry)', `${fmtRupees(p.gross_since_entry)} · ${fmtPct(p.pnl_pct)}`, stale ? undefined : tone(p.gross_since_entry), p.gross_since_entry_basis || p.gross_since_entry_reason],
      ['Now', isNum(p.risk_now?.r_multiple_now) ? fmtTradeR(p.risk_now.r_multiple_now) : `trade R ${UNKNOWN} (no stop recorded at entry)`],
      ['Current stop', isNum(p.risk_now?.stop) ? `${fmtPrice(p.risk_now.stop)} · ${stopSourceWord(p.risk_now.stop_source)}` : `${UNKNOWN}: no stop set`],
      t[0] != null ? ['T1', `${fmtPrice(t[0])}${qty != null && isNum(p.avg_price) ? ` · ${fmtRupees((Number(t[0]) - Number(p.avg_price)) * qty * (p.side === 'SELL' ? -1 : 1))}` : ''}`] : null,
      t[1] != null ? ['T2', `${fmtPrice(t[1])}${qty != null && isNum(p.avg_price) ? ` · ${fmtRupees((Number(t[1]) - Number(p.avg_price)) * qty * (p.side === 'SELL' ? -1 : 1))}` : ''}`] : null,
    ]} />
    {urgentTime ? null : timeLine}
    {verdict ? <p className={styles.note} title={`Tracker rule state ${verdict.reason || verdict.action}: from the MIA rule stop, trail and targets only (R-083)`}>MIA rule levels state: {verdict.headline} <span className={styles.dim}>(why: {String(verdict.reason || verdict.action).replace(/_/g, ' ').toLowerCase()}; decision support, not advice)</span></p> : null}
    <Facts p={p} day={ctx.day} />
    <FillsTable p={p} />
    </Details>
  </>;
}

function ClosedTrade({p}) {
  return <Details>
    <KV items={[
      ['Entry', `${shortIstDay(p.entry_at) || DASH} ${istHM(p.entry_at) || DASH} @ ${fmtPrice(p.entry_price)}`, undefined, p.entry_at_basis || undefined],
      ['Exit', `${shortIstDay(p.exit_at) || DASH} ${istHM(p.exit_at) || DASH} @ ${fmtPrice(p.exit_price)}`, undefined, p.exit_price_basis || undefined],
      ['Qty', `${fmtInt(p.quantity)}${isNum(p.lots) ? ` (${fmtInt(p.lots)} lot${Number(p.lots) === 1 ? '' : 's'})` : ''}`],
      ['Hold', fmtHold(p.hold_minutes)],
      ['P&L (Tracker gross since entry)', fmtRupees(p.gross_since_entry), tone(p.gross_since_entry), p.gross_since_entry_basis || p.gross_since_entry_reason || undefined],
      exitSourceOf(p) ? ['Exit source', exitSourceOf(p).text, undefined, p.exit_source_basis || undefined] : null,
    ]} />
    {stopMoves(p).length ? <ul className={styles.facts}>{stopMoves(p).map(m => <li key={`${m.at}-${m.to}`}>Stop moved{m.from != null ? ` ${fmtPrice(m.from)} →` : ' to'} {fmtPrice(m.to)} at {istHM(m.at) || DASH} ({m.who}); trade R stays measured from the stop recorded at entry</li>)}</ul> : null}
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
      <table className={styles.table} data-testid="execution-table" aria-label="Orders of this trade">
        <thead><tr><th>Order</th><th>Placed</th><th>Filled</th><th>Waited</th><th>Limit</th><th>Book at placement</th><th>Limit vs book</th><th>Price changes</th><th>Cancelled attempts</th><th>Contract volume</th></tr></thead>
        <tbody>{ex.rows.map(r => <tr key={r.key}><td>{r.role} · {r.order}</td><td className={styles.num}>{r.placed}</td><td className={styles.num}>{r.filled}</td>
          <td className={styles.num}>{r.wait}</td><td className={styles.num}>{r.limit}</td><td>{r.book}</td><td>{r.touch}</td>
          <td className={styles.num}>{r.changes}</td><td>{r.cancelled}</td><td>{r.liquidity}</td></tr>)}</tbody>
      </table>
      <p className={styles.dim}>{ex.basis}</p>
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
    {out.noStop ?<p className={styles.warn}>NO_STOP_RECORDED: {p.no_stop_reason || 'no stop was recorded while it was open'}. trade R is never imputed.</p> : null}
    {p.exit_slip?.text ? <p className={styles.crit} data-testid="exit-slip">Stop slip: {IN(p.exit_slip.points)} pts · {fmtRupees(p.exit_slip.rupees, {signed: false})}{isNum(p.exit_slip.of_trade_risk) ? ` · ${IN(p.exit_slip.of_trade_risk)} trade R` : ''} past the stop {fmtPrice(p.exit_slip.stop)}</p> : null}
    {sq ? <p className={styles.warn} data-testid="square-off">{sq}</p> : null}
    <p className={styles.learnBox} data-testid="to-learn"><b>To learn:</b> {review.learn} <span className={styles.dim}>From your own rules and fills, not advice.</span></p>
    <Details label="Details: money, rule checks and sources">
    <KV items={[
      ['Gross since entry', fmtRupees(p.gross_since_entry), tone(p.gross_since_entry), p.gross_since_entry_basis || p.gross_since_entry_reason || undefined],
      ['Charges since entry', fmtRupees(p.charges_since_entry, {signed: false}), undefined, p.charges_since_entry_basis || p.charges_since_entry_reason || undefined],
      ['Net since entry', fmtRupees(p.net_since_entry), tone(p.net_since_entry), p.net_since_entry_basis || p.net_since_entry_reason || undefined],
      ['P&L today', fmtRupees(p.pnl_today), tone(p.pnl_today), p.pnl_today_basis || p.pnl_today_reason || undefined],
      ['Charges today', fmtRupees(p.charges_today, {signed: false}), undefined, p.charges_today_basis || p.charges_today_reason || undefined],
      ['Net today', fmtRupees(p.net_today), tone(p.net_today), p.net_today_basis || p.net_today_reason || undefined],
      ['trade R gross / net', `${isNum(p.r_gross) ? fmtTradeR(p.r_gross) : `trade R ${UNKNOWN}`} / ${isNum(p.r_net) ? fmtTradeR(p.r_net) : `trade R ${UNKNOWN}`}`, undefined, p.r_basis || undefined],
      ['Outcome', `${out.label}`, undefined, out.title],
      ['MAE / MFE', unavailableText('not recorded', 'T-391.BE4')],
      ['After the exit', unavailableText('price after the exit not recorded', 'T-391.BE4')],
    ]} />
    <p className={styles.dim} data-testid="pnl-contract-basis">Tracker P&amp;L contract · since entry and today; basis and unknown reasons are attached to each figure.</p>
    {after ? <p className={styles.note}>{after}</p> : null}
    <table className={styles.table} aria-label="Rule checks">
      <thead><tr><th scope="col">Rule</th><th scope="col">Result</th><th scope="col">From</th></tr></thead>
      <tbody>{review.checks.map(ch => <tr key={ch.id} data-status={ch.status}><td>{ch.label}</td><td><Tag tier={ch.status === 'KEPT' ? 'ok' : ch.status === 'BROKEN' ? 'decide' : 'info'}>{ch.status}</Tag></td><td>{ch.detail}</td></tr>)}</tbody>
    </table>
    <p className={styles.dim}>MAE / MFE: how far the trade went against you at its worst and in your favour at its best, while it was open.</p>
    </Details>
  </>;
}

/** Step 4: the stop trade R uses (recorded at entry), the current stop, risk now and per lot in ₹, Kite cash (facts, T-885). */
function Risk({p, ctx, open}) {
  const entry = entryStopOf(open ? p : {...p, exit_at: p.exit_at ?? null});
  const sizing = open ? sizingOf(p) : null;
  const risk = open ? riskNowLine(p) : null;
  const qty = isNum(p.quantity) ? Math.abs(Number(p.quantity)) : null, lot = isNum(p.lot_size) ? Number(p.lot_size) : null;
  return <>
    {open && !isNum(p.risk_now?.stop) ? <>
      <p className={styles.warn}>NO STOP: risk and trade R cannot be measured and no stop alert can fire.</p>
      <SetStopForm position={p} onSaved={ctx.onStopSaved} />
    </> : null}
    <Details>
    <KV items={[
      ['Stop recorded at entry (trade R uses this)', entry.stop != null ? `${fmtPrice(entry.stop)} · ${stopSourceWord(entry.source)}${entry.at ? ` · ${istHM(entry.at)}` : ''}` : `${UNKNOWN}: none recorded`],
      open ? ['Current stop', isNum(p.risk_now?.stop) ? `${fmtPrice(p.risk_now.stop)} · ${stopSourceWord(p.risk_now.stop_source)}` : `${UNKNOWN}: no stop set`] : null,
      open ? ['Risk at the current stop', risk.text, risk.unknown ? 'act' : undefined, risk.title] : null,
      open ? ['Risk per lot (entry stop, gross)', sizing && isNum(sizing.oneLotRisk) ? fmtRupees(sizing.oneLotRisk, {signed: false}) : `${UNKNOWN}: no stop recorded at entry`, undefined, sizing?.text || undefined] : null,
      open && ctx.strip?.cash ? ['Kite cash', ctx.strip.cash.text.replace(/^Kite cash /, ''), ctx.strip.cash.value === null ? 'act' : undefined] : null,
      open ? ['Lots held', qty != null && lot ? fmtInt(qty / lot) : DASH] : null,
    ]} />
    <p className={styles.note}>When both existed at entry, trade R uses the MIA rule stop (as the Tracker does); otherwise your first stop. Risk now uses the farther stop from price, with entry and exit charges and exit slippage (T-400).</p>
    </Details>
  </>;
}

/** The top of the file keeps the key figures and price ladder visible; the full summary stays available on demand. */
function Summary({p, ctx, open}) {
  const stale = ctx.strip?.stale, lastSync = ctx.strip?.lastSync;
  const sentence = open ? openSentence(p, {stale, lastSync}) : closedSentence(p);
  const risk = open ? riskSentence(p) : null;
  const cards = keyCards(p, {open, stale, lastSync, now: ctx.now});
  const ladder = priceLadder(p, {open});
  const terms = termsFor(p, {open});
  return <section className={styles.summary} aria-label="This trade in one look" data-testid="trade-summary">
    <button type="button" className={styles.summaryInfo} data-testid="trade-summary-info" aria-label="Trade summary" title={sentence}>Trade summary <span aria-hidden="true">ⓘ</span></button>
    {p.product_reconciliation ? <p className={styles.note} data-testid="product-reconciliation">Product reconciled: {p.product_reconciliation.from_product} → {p.product_reconciliation.to_product}. Average and P&amp;L use the original executed fills; the execution records are unchanged.</p> : null}
    {open && p.broker_gtt ? <p className={styles.note} data-testid="broker-gtt">Broker GTT: {(p.broker_gtt.triggers || []).length
      ? p.broker_gtt.triggers.map(t => `${String(t.label).replaceAll('_', ' ')} ${fmtPrice(t.trigger)} · limit ${fmtPrice(t.price)} · qty ${t.quantity}${t.covers_position ? '' : ' (partial quantity)'}`).join(' / ')
      : String(p.broker_gtt.status).replaceAll('_', ' ')}. Separate from MIA rule risk; execution is not guaranteed.</p> : null}
    {risk ? <p className={styles.riskLine} data-unknown={risk.unknown ? 'true' : undefined} data-testid="risk-sentence">{risk.text}</p> : null}
    <div className={styles.sumGrid}>
      <dl className={styles.cards} aria-label="Key figures">
        {cards.map(c => <div key={c.key} className={styles.cardK} data-unknown={c.unknown ? 'true' : undefined}>
          <dt>{c.label}</dt>
          <dd className={styles.num} data-tone={c.tone}>{c.tone === 'up' ? <span className={styles.srOnly}>up </span> : c.tone === 'down' ? <span className={styles.srOnly}>down </span> : null}{c.value}</dd>
          <dd className={styles.cardSub}>{c.sub}</dd>
          {c.spot ? <dd className={styles.cardSub} data-testid="underlying-spot" title={c.spot.title}>{c.spot.text}</dd> : null}
        </div>)}
      </dl>
      {ladder ? <div className={styles.ladder} aria-label="Price ladder, highest first" data-testid="price-ladder">
        <div className={styles.ladderHead}><span>Price ladder</span><span>{isOption(p) ? 'Premium ₹' : '₹ / unit'}</span><span title="The whole position, from your entry, before charges">Position ₹</span></div>
        <ol>
          {ladder.map(r => <li key={r.key} data-kind={r.kind} data-missing={r.missing ? 'true' : undefined} data-testid={`ladder-${r.key}`}>
            <span className={styles.rung} aria-hidden="true" />
            <span className={styles.rLabel} title={r.note}>{r.label}<small>{r.note}</small></span>
            <span className={styles.num}>{r.value}</span>
            <span className={styles.num} data-tone={r.tone}>{r.rupees ?? ''}</span>
          </li>)}
        </ol>
        <p className={styles.dim}>Position ₹: the whole position from your entry, before charges.{isOption(p) ? ' Prices are the option premium; invalidation is the underlying.' : ''}</p>
      </div> : null}
      <dl className={styles.terms} aria-label="What these words mean">
        {terms.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
      </dl>
    </div>
    <Details label="P&L contract bases">
      <PnlContractFigures items={p} testid="pnl-contract" />
      <PnlContractFigures items={p} scope="today" testid="pnl-contract-today" />
    </Details>
  </section>;
}

export default function TradeFile({row, ctx}) {
  const [why, setWhy] = useState(false);
  if (!row) return <section className={styles.file} aria-label="Trade file"><p className={styles.empty}>Select a trade on the left to open its file.</p></section>;
  const p = row.p, open = row.kind === 'open';
  const chip = rowChip(row, ctx);
  const learn = ctx.learn ? LEARN : {};
  const name = displayNameOf(p);
  const expiry = kiteExpiryLabel(p.expiry);
  const product = p.product ? String(p.product).toUpperCase() : null;
  const events = eventsOf(p).length ? sortedEvents(eventsOf(p)) : null;
  // one plain sentence per step (9 Oct 2026); the figures behind each sit under its Details
  const lv = ruleLevels(p);
  const lvStop = lv.rows.find(r => r.key === 'stop'), lvT1 = lv.rows.find(r => r.key === 't1');
  const levelsLead = lv.available ? `MIA's rule stop is ₹${fmtPrice(lvStop?.value)}${lvT1 ? ` and its first target ₹${fmtPrice(lvT1.value)}` : ''}, measured from your entry (decision support, not advice).`
    : `MIA rule levels are ${UNAVAILABLE} for this trade (the reason is under Details).`;
  const entryStop = entryStopOf(open ? p : {...p, exit_at: p.exit_at ?? null});
  const riskLead = entryStop.stop != null ? `Your stop at entry was ₹${fmtPrice(entryStop.stop)} (${stopSourceWord(entryStop.source)}). A loss down to the stop is 1 trade R: the risk you planned.`
    : `No stop was recorded at entry, so trade R is ${UNKNOWN}.`;
  const qtyAbs = isNum(p.quantity) ? Math.abs(Number(p.quantity)) : null;
  // T-796: this leg's figures are MIA's (lots still open, FIFO); Kite's own position figures follow when read.
  const kiteLine = open ? kitePositionLine(ctx?.kite, p) : null;
  const tradeLead = open ? `Open lots (FIFO from your fills): ${p.side || DASH} ${qtyAbs != null ? fmtInt(qtyAbs) : DASH} at an average ₹${fmtPrice(p.avg_price)}${p.opened_at ? `, opened ${istHM(p.opened_at)}` : p.carried ? ', carried from an earlier session' : ''}.${kiteLine ? ` ${kiteLine}` : ''}`
    : `In at ${istHM(p.entry_at) || DASH}, out at ${istHM(p.exit_at) || DASH}${isNum(p.hold_minutes) ? ` (held ${fmtHold(p.hold_minutes)})` : ''}${exitSourceOf(p) ? ` · ${exitSourceOf(p).text}` : ''}.`;
  return <section className={styles.file} aria-label="Trade file" data-testid="trade-file">
    <div className={styles.fileHead}>
      <div>
        <h2 title={name}>{name}</h2>
        <div className={styles.kind}>
          {open ? (p.carried ? 'Open · carried from an earlier session' : 'Open now') : istDay(p.exit_at) === istDay(ctx.now) ? 'Closed today' : `Closed ${shortIstDay(p.exit_at) || DASH}`}
          {product ? <> · <Tag tier="info">{product}</Tag></> : <> · product {UNKNOWN}</>}
          {expiry ? ` · expiry ${expiry}` : ''} · not linked to an MIA idea
        </div>
      </div>
      <Tag tier={chip.tier}>{chip.word}</Tag>
      <button type="button" className={styles.why} aria-expanded={why} onClick={() => setWhy(v => !v)}>Why am I seeing this?</button>
      <div className={styles.acts}>
        {p.underlying ? <a className={styles.btn} href={`/chart?symbol=${encodeURIComponent(p.underlying)}`} target="_blank" rel="noreferrer"
          aria-keyshortcuts="F" data-chart-link="true" title="Opens the Live chart page in a new tab; nothing is loaded here until you ask">Open {p.underlying} chart (F)</a> : null}
        <CopyKiteSymbol symbol={p.tradingsymbol} exchange={p.exchange} />
      </div>
    </div>
    {why ? <p className={styles.whyText} role="note">{WHY[chip.why] || ''}</p> : null}
    <div className={styles.body} data-testid="trade-file-body">
      <Summary p={p} ctx={ctx} open={open} />
      {/* T-855 (owner 16 Oct: the trade file wasted space on N/A boxes and a near-empty side column): steps with nothing to
          show for a trade of your own are ONE row of chips (the full sentence on hover); the boxes that carry figures share
          the full width, with the events (and the charges) as boxes of the same grid. */}
      <ul className={styles.naRow} data-testid="na-steps" aria-label="Steps that do not apply to this trade">
        <li className={styles.naChip} title={`No MIA alert link on this trade: ${unavailableText('the Tracker sends no alert or idea link for personal legs', 'T-391.3')}. ${learn.alert || ''}`}><span className={styles.stN} aria-hidden="true">1</span> Alert · none, you took it yourself</li>
        <li className={styles.naChip} title={`Evidence exists for an Orchestrator idea only; this trade is not linked to one. ${learn.evidence || ''}`}><span className={styles.stN} aria-hidden="true">3</span> Evidence · not an MIA idea</li>
        <li className={styles.naChip} title={`No Orchestrator approval: a trade of your own. ${learn.approval || ''}`}><span className={styles.stN} aria-hidden="true">5</span> Approval · your own trade</li>
        {open ? <li className={styles.naChip} title={`The review is written from your fills and rules when the trade closes. ${learn.outcome || ''}`}><span className={styles.stN} aria-hidden="true">7</span> Outcome · written when it closes</li> : null}
      </ul>
      <div className={styles.flow} data-testid="trade-flow">
        <Step n={2} title="MIA rule levels for this position (not an idea)" learn={learn.idea} lead={levelsLead}>
          <Details><RuleLevels p={p} /></Details>
        </Step>
        <Step n={4} title="Risk and size" state={open && !isNum(p.risk_now?.stop) ? 'warn' : undefined} learn={learn.risk} lead={riskLead}>
          <Risk p={p} ctx={ctx} open={open} />
        </Step>
        <Step n={6} title="My trade" state={open && stopReached(p) ? 'now' : undefined} learn={learn.trade} lead={tradeLead}>
          {open ? <OpenTrade p={p} ctx={ctx} /> : <ClosedTrade p={p} />}
        </Step>
        {open ? null : <Step n={7} title="Outcome and what to learn" learn={learn.outcome} lead={ruleTally(closedReview(p, ctx).checks)}>
          <Review p={p} ctx={ctx} />
        </Step>}
        <section className={styles.step} data-testid="trade-events">
          <h3>Events of this trade</h3>
          {events ? <ul className={styles.tl}>{events.map(e => <li key={`${e.type}-${e.at}`}><span className={styles.num}>{istEventTime(e.at, ctx.now) || DASH}</span><span title={e.message}>{eventLabel(e)}{isNum(e.price) ? ` · ${fmtPrice(e.price)}` : ''}</span></li>)}</ul>
            : Array.isArray(p.events) && p.events.length ? <><ul className={styles.tl}>{p.events.map((e, i) => <li key={`${e}-${i}`}><span className={styles.num}>{DASH}</span><span>{eventLabel({type: e, retired: Array.isArray(p.retired_events) && p.retired_events.includes(e)})}</span></li>)}</ul><p className={styles.dim}>Event times are kept for today&apos;s legs only.</p></>
              : <p className={styles.dim}>No events recorded.</p>}
        </section>
        {!open ? <section className={styles.step}>
          <h3>Charges</h3>
          <pre className={styles.pre}>{fmtRupees(p.charges_since_entry, {signed: false})} · {p.charges_since_entry_basis || `UNAVAILABLE: ${p.charges_since_entry_reason || 'Tracker did not send charges_since_entry'}`}</pre>
        </section> : null}
      </div>
      <p className={styles.dim}>Decision support only: MIA never places, modifies or cancels an order.</p>
    </div>
  </section>;
}
