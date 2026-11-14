'use client';
// T-3068: Backtest > Paper's top card, the session's paper trades as they run. Owner 12 Nov 2026 ("a bunch of lists with
// the profit section at the bottom. Can we have a better design?"): the result first as KPI tiles (day net after costs,
// won / lost, win %, best, worst), then one compact table per idea type, foldable: name, side, entry, exit, R, ₹ and
// the exit reason as a chip. A row's name opens its detail in the one popup (KPI tiles, why, a compact table). Every row
// and the card say "Paper: no order placed". Words: ./paper-today; figures: the server (GET /api/ideas/paper-today).
import {Chip, DetailPanel, FactTiles, useDrawer} from '@/components/ui';
import {usePaperLedger, usePaperToday} from '@/hooks/usePaperLedger';
import {simulationLabel} from './model';
import {paperTodayView, TODAY_TITLE} from './paper-today';
import own from './PaperToday.module.css';

const HELP = 'Paper trades followed now, result after costs · no order placed · not your trades';
const REASON_TONE = {'Target hit': 'ok', 'Stop hit': 'crit', 'Trailing stop hit': 'act'};

/** One trade in the popup: its result as tiles, what it is, then the rest in a table. */
export function RowDetail({row}) {
  const trade = row.state === 'in_trade';
  return <DetailPanel testId="paper-today-detail" label={row.name}
    tiles={[
      {key: 'rupees', label: trade ? 'Open, not booked' : 'Result', value: row.rupees, foot: row.costs || 'after costs', tone: row.tone},
      {key: 'r', label: 'R', value: row.r, foot: 'risk units'},
      {key: 'entry', label: 'Entry', value: row.entryPrice, foot: row.entry},
      {key: 'exit', label: trade ? row.priceLabel : 'Exit', value: trade ? row.priceValue : row.exitPrice,
        foot: trade ? [row.priceBasis || 'no price', row.priceDay].filter(Boolean).join(' · ') : row.exit},
    ]}
    why={<><Chip tone="dec">{row.paper}</Chip> {row.status}</>}
    rows={[{label: 'Type', value: row.type}, {label: 'Side', value: row.side}, {label: 'Size', value: row.lot}, {label: 'Opened', value: row.carried},
      {label: 'Stop', value: row.stop}, {label: 'Next target', value: trade ? row.next : null}, {label: 'Price now', value: trade ? row.now : null},
      {label: 'Exit reason', value: trade ? null : row.reason}]} />;
}

function TradeRow({row}) {
  const drawer = useDrawer();
  const reason = row.state === 'in_trade' ? 'In a trade' : row.reason;
  return <tr data-testid="paper-today-row" data-state={row.state} data-paper="yes" data-stale={row.stale ? 'yes' : undefined}>
    <th scope="row"><button type="button" className={own.name} title={`${row.name}: ${row.paper}. Open its detail`}
      onClick={() => drawer.open({id: `paper-today:${row.id}`, title: row.name, state: <Chip tone="dec">Paper</Chip>, body: <RowDetail row={row} />})}>{row.name}</button></th>
    <td>{row.side}</td>
    <td>{row.entryPrice}</td>
    <td>{row.exitPrice}</td>
    <td data-tone={row.tone}>{row.r}</td>
    <td data-tone={row.tone}>{row.rupees}</td>
    <td><span className="ui-chip" data-tone={REASON_TONE[reason] || 'info'} data-testid="paper-today-reason">{reason}</span></td>
  </tr>;
}

/** One idea type's trades, foldable; its head says the count and its day net. */
function Group({group}) {
  return <details className={own.group} open data-testid="paper-today-group" data-family={group.key}>
    <summary><b>{group.title}</b> <span className={own.dim}>{group.count}</span> <span data-tone={group.tone}>{group.netText}</span></summary>
    <table className={own.table}>
      <thead><tr><th scope="col">Name</th><th scope="col">Side</th><th scope="col">Entry</th><th scope="col">Exit</th><th scope="col">R</th><th scope="col">₹</th><th scope="col">Why out</th></tr></thead>
      <tbody>{group.rows.map(r => <TradeRow key={r.key} row={r} />)}</tbody>
    </table>
  </details>;
}

/** The card for the page's PageLayout. */
export function usePaperTodayCard() {
  const read = usePaperToday();
  const ledger = usePaperLedger('LIVE');
  const label = simulationLabel('LIVE');
  if (read.error && !read.data) return {id: 'paper-today', title: TODAY_TITLE, state: 'na', reason: `Paper trades unavailable: ${read.error?.message || 'Request failed'}`};
  if (!read.data) return {id: 'paper-today', title: TODAY_TITLE, w: 2, provenance: label, urgency: 'watch', calm: true, help: HELP, body: <p className="ui-state" role="status">Loading paper trades…</p>};
  const view = paperTodayView(read.data, {minN: ledger.data?.min_n ?? null});
  return {id: 'paper-today', title: view.title, w: 2, provenance: label, urgency: 'watch', calm: !view.inTrade.length, help: HELP,
    count: view.inTrade.length + view.closed.length || null, asOf: view.asOf, staleAfterS: view.live ? 120 : undefined, closed: !view.live,
    body: <div data-testid="paper-today-card">
      <p className={own.line} data-testid="paper-today-summary"><Chip tone="dec">{view.paper}</Chip> {view.counts}{view.heading ? <> · <span data-testid="paper-today-session">{view.heading}</span></> : null}</p>
      <FactTiles tiles={view.tiles} label="The day's result" testId="paper-today-tiles" />
      {view.state === 'empty' ? <p className={own.line} data-testid="paper-today-empty">{view.empty}</p> : null}
      <div data-testid="paper-today-trades">{view.groups.map(g => <Group key={g.key} group={g} />)}</div>
      {view.waiting ? <p className={own.line} data-testid="paper-today-waiting">{view.waiting}</p> : null}
    </div>,
    footer: 'One lot each, after costs',
    // the popup adds how the figures are made and what is left out, beside the card's tiles
    detail: <DetailPanel tiles={view.tiles} why={view.basis} label="Paper trades"
      rows={view.facts.map(([k, v]) => ({key: k, label: k, value: v})).concat(view.waiting ? [{key: 'waiting', label: 'Not traded', value: view.waiting}] : [])} />};
}
