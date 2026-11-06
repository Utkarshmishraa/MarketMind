'use client';
// T-3068: Backtest > Paper's top card, the session's paper trades as they run: a summary, then in a trade (urgency order,
// the server's) and closed rows; waiting ideas are one count. A row opens its detail in the one drawer. Every row and the
// card say "Paper: no order placed" and use the paper chip, never a position's look. Words: ./paper-today; figures: the
// server (GET /api/ideas/paper-today, polled like the page's other paper reads).
import {Chip, useDrawer} from '@/components/ui';
import {usePaperLedger, usePaperToday} from '@/hooks/usePaperLedger';
import {simulationLabel} from './model';
import {paperTodayView, TODAY_TITLE} from './paper-today';
import own from '@/components/backtesting/BacktestScreens.module.css';

const ROWS_IN_CARD = 8;
const HELP = 'Paper trades the system is following right now, with what each would make after costs. No order is placed; these are not your trades.';

function Facts({rows}) {
  return <dl className={own.tfacts}>{rows.filter(([, v]) => v).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>;
}

function RowDetail({row}) {
  const trade = row.state === 'in_trade';
  return <div data-testid="paper-today-detail">
    <p className={own.line}><Chip tone="dec">{row.paper}</Chip></p>
    <Facts rows={[['Status', row.status], ['Type', row.type], ['Side', row.side], ['Size', row.lot], ['Opened', row.carried], ['Entry', row.entry],
      ['Stop', row.stop], ['Next target', trade ? row.next : null], ['Price now', trade ? row.now : null], ['Priced at', trade ? row.priceBasis : null],
      ['Exit', trade ? null : row.exit], ['Reason', trade ? null : row.reason], [trade ? 'Open, not booked' : 'Result', row.result], ['Costs', row.costs]]} />
  </div>;
}

function TradeRow({row}) {
  const drawer = useDrawer();
  const trade = row.state === 'in_trade';
  return <li>
    <button type="button" className={own.trow} data-testid="paper-today-row" data-state={row.state} data-paper="yes" data-stale={row.stale ? 'yes' : undefined}
      title={`${row.name}: ${row.paper}. Open its detail`}
      onClick={() => drawer.open({id: `paper-today:${row.id}`, title: row.name, state: <Chip tone="dec">Paper</Chip>, body: <RowDetail row={row} />})}>
      <span className={own.thead}>
        <span className={own.name}>{row.name}</span>
        <span className={own.fig} data-tone={row.tone}>{row.result}</span>
      </span>
      <span className={own.dim}>{row.type} · {row.side}</span>
      <span className={own.dim}>{row.status}</span>
      <Facts rows={trade ? [['Entry', row.entry], ['Stop', row.stop], ['Next', row.next], ['Now', row.now]]
        : [['Entry', row.entry], ['Exit', row.exit], ['Reason', row.reason]]} />
      <span className={own.dim}>{row.paper}</span>
    </button>
  </li>;
}

const List = ({rows, label, testid}) => (rows.length ? <section aria-label={label} data-testid={testid}>
  <h3 className={own.sub}>{label}</h3>
  <ul className={own.rows}>{rows.map(r => <TradeRow key={r.key} row={r} />)}</ul>
</section> : null);

function Summary({view}) {
  return <div data-testid="paper-today-summary">
    <p className={own.line}><Chip tone="dec">{view.paper}</Chip> {view.counts}</p>
    {view.heading ? <p className={own.line} data-testid="paper-today-session">{view.heading}</p> : null}
    <dl className={own.tfacts}>{view.facts.map(([k, v, tone]) => <div key={k}><dt>{k}</dt><dd className={own.fig} data-tone={tone}>{v}</dd></div>)}</dl>
  </div>;
}

/** The card for the page's PageLayout. */
export function usePaperTodayCard() {
  const read = usePaperToday();
  const ledger = usePaperLedger('LIVE');
  const label = simulationLabel('LIVE');
  if (read.error && !read.data) return {id: 'paper-today', title: TODAY_TITLE, state: 'na', reason: `Paper trades unavailable: ${read.error?.message || 'Request failed'}`};
  if (!read.data) return {id: 'paper-today', title: TODAY_TITLE, w: 2, provenance: label, urgency: 'watch', calm: true, help: HELP, body: <p className="ui-state" role="status">Loading paper trades…</p>};
  const view = paperTodayView(read.data, {minN: ledger.data?.min_n ?? null});
  const tradeRows = view.inTrade.slice(0, ROWS_IN_CARD);
  const closedRows = view.closed.slice(0, Math.max(0, ROWS_IN_CARD - tradeRows.length));
  const moreTrade = view.inTrade.slice(tradeRows.length), moreClosed = view.closed.slice(closedRows.length);
  const waiting = view.waiting ? <p className={own.line} data-testid="paper-today-waiting">{view.waiting}</p> : null;
  return {id: 'paper-today', title: view.title, w: 2, provenance: label, urgency: 'watch', calm: !view.inTrade.length, help: HELP,
    count: view.inTrade.length + view.closed.length || null, asOf: view.asOf, staleAfterS: view.live ? 120 : undefined, closed: !view.live,
    body: <div data-testid="paper-today-card">
      <Summary view={view} />
      {view.state === 'empty' ? <p className={own.line} data-testid="paper-today-empty">{view.empty}</p> : null}
      <List rows={tradeRows} label="In a trade" testid="paper-today-open" />
      <List rows={closedRows} label="Closed" testid="paper-today-closed" />
      {waiting}
    </div>,
    full: moreTrade.length || moreClosed.length ? <>
      <List rows={moreTrade} label="More in a trade" testid="paper-today-open-more" />
      <List rows={moreClosed} label="More closed" testid="paper-today-closed-more" />
    </> : undefined,
    footer: 'One lot each, after costs',
    detail: <div>
      <Summary view={view} />
      <List rows={view.inTrade} label="In a trade" />
      <List rows={view.closed} label="Closed" />
      {waiting}
      <p className={own.line}>{view.basis}</p>
    </div>};
}
