'use client';
// T-3068: Backtest > Paper's top card, the session's paper trades as they run. Owner 12 Nov 2026 ("a bunch of lists with
// the profit section at the bottom. Can we have a better design?"): the result first as KPI tiles (day net after costs,
// won / lost, win %, best, worst), then one compact table per idea type, foldable: name, side, entry, exit, R, ₹ and
// the exit reason as a chip. A row's name opens its detail in the one popup (KPI tiles, why, a compact table). Every row
// and the card say "Paper: no order placed". Words: ./paper-today; figures: the server (GET /api/ideas/paper-today).
// T-3636 (owner 15 Nov 2026: 62 Breakout rows, mostly 'In a trade'): closed and open apart (open = its own Watch card),
// each group folded to its head with the first rows and 'Show all'; the page bar says "no order" once, not every row.
import Loading from '@/components/ui/Loading';
import {useState} from 'react';
import {Chip, DetailPanel, FactTiles, useDrawer} from '@/components/ui';
import {LAYOUT} from '@/lib/ui-layout';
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
      {key: 'entry', label: 'Signal entry', value: row.entryPrice, foot: row.entry},
      {key: 'exit', label: trade ? row.priceLabel : 'Exit', value: trade ? row.priceValue : row.exitPrice,
        foot: trade ? [row.priceBasis || 'no price', row.priceDay].filter(Boolean).join(' · ') : row.exit},
    ]}
    why={<><Chip tone="dec">{row.paper}</Chip> {row.status}</>}
    rows={[{label: 'Type', value: row.type}, {label: 'Side', value: row.side}, {label: 'Size', value: row.lot}, {label: 'Opened', value: row.carried},
      {label: 'Stop', value: row.stop}, {label: 'Next target', value: trade ? row.next : null}, {label: 'Price now', value: trade ? row.now : null},
      {label: 'P&L entry source', value: trade ? null : row.pnlEntrySource},
      {label: 'Exit reason', value: trade ? null : row.reason}, {label: 'Why this exit price', value: row.exitNote || null}]} />;
}

function TradeRow({row}) {
  const drawer = useDrawer();
  const reason = row.state === 'in_trade' ? 'In a trade' : row.reason;
  return <tr data-testid="paper-today-row" data-state={row.state} data-paper="yes" data-stale={row.stale ? 'yes' : undefined}>
    <th scope="row"><button type="button" className={own.name} title={`${row.name}: open its detail`}
      onClick={() => drawer.open({id: `paper-today:${row.id}`, title: row.name, state: <Chip tone="dec">Paper</Chip>, body: <RowDetail row={row} />})}>{row.name}</button></th>
    <td>{row.side}</td>
    <td>{row.entryPrice}</td>
    <td>{row.exitPrice}{row.exitNote ? <small className={own.dim} data-testid="paper-today-exit-note"> {row.exitNote}</small> : null}</td>
    <td data-tone={row.tone}>{row.r}</td>
    <td data-tone={row.tone}>{row.rupees}</td>
    <td><Chip tone={REASON_TONE[reason] || 'info'} data-testid="paper-today-reason">{reason}</Chip></td>
  </tr>;
}

/** One idea type's trades, folded to its head (trades, net, win %); open, it lists the first LAYOUT.lists.groupRows rows
 *  and 'Show all N' for the rest (T-3636: one group had 62 rows). */
export function Group({group}) {
  const [all, setAll] = useState(false);
  const max = LAYOUT.lists.groupRows;
  const rows = all ? group.rows : group.rows.slice(0, max);
  return <details className={own.group} data-testid="paper-today-group" data-family={group.key}>
    <summary><b>{group.title}</b> <span className={own.dim}>{group.count}</span> <span data-tone={group.tone}>{group.netText}</span>
      {group.win ? <span className={own.dim}>{group.win}</span> : null}</summary>
    <table className={own.table}>
      <thead><tr><th scope="col">Name</th><th scope="col">Side</th><th scope="col">Signal entry</th><th scope="col">Exit</th><th scope="col">R</th><th scope="col">₹</th><th scope="col">Why out</th></tr></thead>
      <tbody>{rows.map(r => <TradeRow key={r.key} row={r} />)}</tbody>
    </table>
    {group.rows.length > max && !all ? <button type="button" className="ui-btn" data-testid="paper-today-all" onClick={() => setAll(true)}>{`Show all ${group.rows.length}`}</button> : null}
  </details>;
}

/** T-3636: the page's two paper cards from one read: the closed trades (result first; the default) and, apart, what is
 *  open now and not booked (a Watch card: its count and net on the head, its groups folded). The page bar says once that
 *  no order is placed. */
export function usePaperTodayCards() {
  const read = usePaperToday();
  const ledger = usePaperLedger('LIVE');
  const label = simulationLabel('LIVE');
  if (read.error && !read.data) return [{id: 'paper-today', title: TODAY_TITLE, state: 'na', reason: `Paper trades unavailable: ${read.error?.message || 'Request failed'}`}];
  if (!read.data) return [{id: 'paper-today', title: TODAY_TITLE, w: 2, provenance: label, urgency: 'watch', calm: true, help: HELP, body: <Loading label="Loading paper trades…" lines={1} />}];
  const view = paperTodayView(read.data, {minN: ledger.data?.min_n ?? null});
  const closedCard = {id: 'paper-today', title: view.title, w: 2, provenance: label, urgency: 'info', calm: true, help: HELP,
    count: view.closed.length || null, asOf: view.asOf, staleAfterS: view.live ? 120 : undefined, closed: !view.live,
    body: <div data-testid="paper-today-card">
      <p className={own.line} data-testid="paper-today-summary">{view.counts}{String(view.heading || '').trim() ? <> · <span data-testid="paper-today-session">{view.heading}</span></> : null}</p>
      <FactTiles tiles={view.tiles} label="The day's result" testId="paper-today-tiles" />
      {view.state === 'empty' ? <p className={own.line} data-testid="paper-today-empty">{view.empty}</p> : null}
      <div data-testid="paper-today-trades">{view.groups.map(g => <Group key={g.key} group={g} />)}</div>
      {view.waiting ? <p className={own.line} data-testid="paper-today-waiting">{view.waiting}</p> : null}
    </div>,
    footer: 'One lot each, after costs',
    // the popup adds how the figures are made and what is left out, beside the card's tiles
    detail: <DetailPanel tiles={view.tiles} why={view.basis} label="Paper trades"
      rows={view.facts.map(([k, v]) => ({key: k, label: k, value: v})).concat(view.waiting ? [{key: 'waiting', label: 'Not traded', value: view.waiting}] : [])} />};
  if (!view.open) return [closedCard];
  const openCard = {id: 'paper-open', title: 'Open now, not booked', w: 1, provenance: label, urgency: 'watch', help: HELP,
    count: view.open.count, asOf: view.asOf, staleAfterS: view.live ? 120 : undefined, closed: !view.live,
    chip: <Chip tone={view.open.tone === 'loss' ? 'act' : 'info'} data-testid="paper-open-net">{view.open.text}</Chip>,
    body: <div data-testid="paper-open-card">{view.openGroups.map(g => <Group key={g.key} group={g} />)}</div>,
    footer: 'Not booked until it exits'};
  return [openCard, closedCard];
}
