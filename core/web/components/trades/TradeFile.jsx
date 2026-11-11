'use client';
// Owner 8 Nov 2026 (Trades rebuild): one trade's file. A closed trade: its journal (the trades service's whole leg, GET
// /api/trades/personal/closed/{id}, read once per selection and again only when its row changed): the figures, the rule
// checks, the fills and what happened. An open position: its row's figures with each one's line. Presentation only.
import {useQuery} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {QUERY_KEYS} from '@/hooks/query-core';
import {eventName, getPersonalTrade} from '@/lib/personal-trades';
import {plainLabel} from '@/lib/ui-core/plain-words.js';
import CopyKiteSymbol from '@/components/personal/CopyKiteSymbol';
import Help, {Word} from './Help';
import SetStopForm from './SetStopForm';
import {DASH, amount, changePct, heldText, keepText, price, qtyText, rMult, tone, whenText, wordTone} from './trades-words';
import styles from './Trades.module.css';
import TrackWithPlan from './TrackWithPlan';   // owner 9 Nov 2026: restored
import OpenFacts from './OpenFacts';   // owner 11 Nov 2026: the old file's targets, stop, plan, events and basis
import ExecutionBlock from './ExecutionBlock';   // owner 11 Nov 2026 round 2: a closed trade's execution facts
import {ContractLink} from '@/components/chart/quick-view-context';

/** The trade's name: a click opens its quick view (chart, price, your levels), as the old page's name did. */
function Name({row}) {
  const contract = row.symbol ? {tradingsymbol: row.symbol, exchange: row.exchange || null, positionId: row.id, label: row.name,
    underlying: row.underlying || null} : null;
  return <b data-testid="trade-name">{contract ? <ContractLink contract={contract}>{row.name}</ContractLink> : row.name}</b>;
}

/** The contract's underlying on the Charts page (a link: nothing is read here until you open it). */
function ChartLink({row}) {
  if (!row.underlying) return null;
  return <a className={styles.pill} href={`/chart?symbol=${encodeURIComponent(row.underlying)}`} data-chart-link="true"
    title={`Opens the ${row.underlying} chart`}>Chart</a>;
}

const CHECK_WORDS = {KEPT: 'kept', BROKEN: 'broken', 'N/A': 'not judged', UNAVAILABLE: 'not checked'};
const CHECK_TONES = {kept: 'ok', broken: 'crit'};

/** "3 kept · 1 broken · 1 not judged" (the old Result card's rule tally). */
export function ruleTally(checks) {
  const n = {};
  for (const c of checks || []) { const w = CHECK_WORDS[c.status] || 'not checked'; n[w] = (n[w] || 0) + 1; }
  return ['kept', 'broken', 'not judged', 'not checked'].filter(w => n[w]).map(w => `${n[w]} ${w}`).join(' · ');
}

function Facts({rows}) {
  return <dl className={styles.factRows} data-testid="trade-facts">
    {rows.map(([label, value, help, t]) => <div key={label}><dt>{label}</dt><dd className={styles.num} data-tone={t}>{value}<Help text={help} /></dd></div>)}
  </dl>;
}

export function OpenFile({row, now, onSetPlan}) {
  const n = row.now || {};
  return <div data-testid="open-file">
    <p className={styles.fileHead}><Name row={row} /> <Word word={row.word} tone={wordTone(row.word)} />
      {row.symbol ? <CopyKiteSymbol symbol={row.symbol} /> : null}<ChartLink row={row} /></p>
    <Facts rows={[
      ['P&L', `${amount(row.pnl)} (${changePct(row.pnl_pct)})`, row.pnl_help, tone(row.pnl)],
      ['Entry', price(row.entry), 'Your average buy price of the quantity still open.'],
      ['Now', `${price(n.price)} · ${n.word || DASH}${n.at ? ` ${whenText(n.at, now)}` : ''}`, n.help],
      ['Stop', price(row.stop), row.stop == null ? 'No stop is set for this position.' : 'The stop in force: yours, your GTT, or the rule stop.'],
      ['Target', price(row.target), 'The next target this position has not reached.'],
      ['Plan exit', row.plan_exit || DASH, row.plan_exit ? 'The time you set to exit.' : null],
      ['Quantity', qtyText(row), null],
      ['Held', heldText(row.opened_at, now), row.carried ? 'Carried from an earlier session.' : null],
      ['Keep gains', row.keep ? keepText(row.keep) : DASH, row.keep?.help || 'Nothing to keep yet: the stop is below your entry and no target is reached.'],
      ['Last alert', row.alert ? `${eventName(row.alert.type)} · ${whenText(row.alert.at, now)}` : DASH, row.alert?.help || null],
      ['GIFT NIFTY read', row.gift?.word || DASH, row.gift?.help || null],
    ]} />
    {row.help ? <p className="ui-state" data-testid="file-note">{row.help}</p> : null}
    <OpenFacts row={row} now={now} />
    {onSetPlan ? <SetStopForm key={row.id} row={row} onSave={onSetPlan} /> : null}
    {onSetPlan ? <TrackWithPlan positionId={row.id} /> : null}
  </div>;
}

export function tradeFileQuery(id, rev) {
  return {queryKey: QUERY_KEYS.personalTrade(id || '', rev || ''), queryFn: () => getPersonalTrade(id, backendFetch),
    enabled: Boolean(id), retry: false, staleTime: Infinity, refetchOnWindowFocus: false};
}

export function ClosedFileView({row, item, error, now}) {
  if (error) return <p className="ui-state" data-tone="act" data-testid="trade-file-unreadable">The trade file could not be read: {error}</p>;
  if (!item) return <p className="ui-state" aria-busy="true" data-testid="trade-file-loading">Reading the trade file…</p>;
  const checks = Array.isArray(item.review?.checks) ? item.review.checks : [];
  const fills = Array.isArray(item.fills) ? item.fills : [];
  const events = Array.isArray(item.events) ? item.events : [];
  return <div data-testid="closed-file">
    <p className={styles.fileHead}><Name row={row} /> <Word word={row.word} tone={wordTone(row.word)} />
      {row.symbol ? <CopyKiteSymbol symbol={row.symbol} /> : null}<ChartLink row={row} /></p>
    <Facts rows={[
      ['Net', `${amount(item.net_since_entry)} (${changePct(row.pct)})`, item.net_since_entry_reason || 'After charges.', tone(item.net_since_entry)],
      ['Gross', amount(item.gross_since_entry), item.gross_since_entry_reason || 'Before charges, from your fills.'],
      ['Charges', amount(item.charges_since_entry == null ? null : -Math.abs(item.charges_since_entry)), item.charges_since_entry_reason || 'Brokerage, taxes and fees.'],
      ['R', rMult(row.r), 'Net result in units of the risk to the stop at entry.'],
      ['In', `${price(item.entry_price)} · ${whenText(item.entry_at, now)}`, null],
      ['Out', `${price(item.exit_price)} · ${whenText(item.exit_at, now)}`, item.exit_source ? plainLabel(item.exit_source) : null],
      ['Stop', price(item.stop), item.stop == null ? 'No stop was recorded for this trade.' : null],
      ['Quantity', item.quantity == null ? DASH : `${Math.abs(item.quantity)} qty`, null],
      ['Held', heldText(item.entry_at, Date.parse(item.exit_at || '')), null],
    ]} />
    {row.help ? <p className="ui-state" data-testid="file-note">{row.help}</p> : null}
    <h4 className={styles.subHead}>Rules</h4>
    {checks.length ? <p className="ui-state" data-testid="rule-tally">{ruleTally(checks)}</p> : null}
    {item.exit_slip?.text ? <p className="ui-state" data-tone="crit" data-testid="exit-slip">Stop slip: {item.exit_slip.text}</p> : null}
    {item.review?.learn ? <p className="ui-state" data-testid="to-learn"><b>To learn:</b> {item.review.learn} (from your own rules and fills, not advice)</p> : null}
    {checks.length ?<ul className={styles.list} data-testid="trade-checks">{checks.map(c => {
      const w = CHECK_WORDS[c.status] || 'not checked';
      return <li key={c.id}><span>{c.label}</span> <Word word={w} tone={CHECK_TONES[w]} /><Help text={c.detail} /></li>;
    })}</ul> : <p className="ui-state">No rule check recorded for this trade.</p>}
    <h4 className={styles.subHead}>Fills</h4>
    {fills.length ? <div className={styles.scroll}><table className={styles.table} data-testid="trade-fills"><thead><tr><th>Time</th><th>Side</th><th>Qty</th><th>Price</th></tr></thead>
      <tbody>{fills.map((f, i) => <tr key={f.trade_id || i}><td>{whenText(f.time, now)}</td><td>{String(f.side || '').toLowerCase()}</td>
        <td className={styles.num}>{f.qty ?? DASH}</td><td className={styles.num}>{price(f.price)}</td></tr>)}</tbody></table></div>
      : <p className="ui-state">Fills: {item.fills_reason || 'not kept for this trade'}.</p>}
    <h4 className={styles.subHead}>Execution</h4>
    <ExecutionBlock item={item} />
    {events.length ? <><h4 className={styles.subHead}>What happened</h4>
      <ul className={styles.list} data-testid="trade-events">{events.map((e, i) => {
        const type = typeof e === 'string' ? e : e?.type;
        return <li key={`${type}-${i}`}><span>{eventName(type)}</span>{e?.at ? <span className={styles.num}> {whenText(e.at, now)}</span> : null}</li>;
      })}</ul></> : null}
  </div>;
}

export function ClosedFile({row, now}) {
  const q = useQuery(tradeFileQuery(row.id, row.rev));
  return <ClosedFileView row={row} item={q.data || null} error={q.error ? (q.error).message || 'no answer' : ''} now={now} />;
}
