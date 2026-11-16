// T-2446: the cards of the long-term Holdings view (act now, watch, news, concentration), drawn from buildHoldingsView.
import {exactMoney, fixed} from '@/lib/ui-core/money.js';
import {NEEDS_A_LOOK_RULE} from './holdings-view';
import {holdingsAge} from './holdings-template';
import {safeHttpUrl} from '@/lib/safe-url';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import AskAbout from '@/components/ask/AskAbout';
import {atOpenBookTitle, atOpenText} from '@/lib/at-open-words';
import {openWords} from '@/components/shell/market-panel.js';   // the one few-words reader of the implied open
import styles from './portfolio.module.css';

const share = (v) => (typeof v === 'number' ? `${fixed(v, 1)}%` : '—');

/** T-2959: the holdings' expected change at the GIFT NIFTY implied open, as the Tracker served it (trades.at_open
 *  holdings_at_open; every figure is the server's, read by the Trades page's own readers): "open ~+0.6% · At open ≈
 *  +₹1,234", the sentence with the range and the beta notes as the tooltip. No estimate (status not OK): null, no line.
 *  Rupees hidden on a viewer host: the implied open only. RESEARCH, advisory only. */
export function holdingsAtOpenLine(block, {showRupees = false} = {}) {
  const lead = openWords(block);
  if (!lead) return null;
  const v = showRupees ? atOpenText(block) : null;
  return {text: [lead, v ? v.text : null].filter(Boolean).join(' · '), tone: v?.valued ? v.tone : undefined,
    title: showRupees ? atOpenBookTitle(block, {noun: 'holding'}) : `${lead} (GIFT NIFTY). Rupee values hidden on this host. Research estimate; advisory only.`};
}

export function HoldingsAtOpen({block, showRupees}) {
  const line = holdingsAtOpenLine(block, {showRupees});
  if (!line) return null;
  return <p className="ui-state" data-testid="holdings-at-open" data-tone={line.tone} title={line.title}>
    {line.text} <span className="ui-chip" data-tone="info">RESEARCH</span></p>;
}

/** Facts beside Needs a look, never advice: the largest share of the account's holdings value and the largest loss
 *  since bought (rupees hidden on a viewer host: the percent from cost instead). */
export function holdingsFactsLines(view, {showRupees = false} = {}) {
  const lines = [];
  const top = view.concentration?.largest;
  if (top) lines.push({id: 'largest', text: `Largest holding: ${top.symbol} · ${share(top.pct)} of your holdings value`});
  const loss = view.largestLoss;
  if (loss) {
    const amount = showRupees ? exactMoney(loss.pnl, {sign: true}) : typeof loss.pnlPct === 'number' ? `down ${fixed(Math.abs(loss.pnlPct), 1)}% from cost` : 'below your buy price';
    lines.push({id: 'loss', text: `Largest loss since bought: ${loss.symbol} · ${amount}`});
  } else if (view.holdings?.some((h) => typeof h.pnl === 'number')) lines.push({id: 'loss', text: 'No holding is below your buy price'});
  return lines;
}

/** "Sector known for 7 of 9 holdings" (the official NSE industry list; the rest are counted, never guessed). */
export function sectorCoverageText(view) {
  const c = view.sectorCoverage;
  return c && c.total ? `Sector known for ${c.known} of ${c.total} ${c.total === 1 ? 'holding' : 'holdings'}` : '';
}

// UI spec HO2 (16 Nov: one sentence per stock, "· total −₹13,017.15 · down 20.3% from cost, down 4.1% today, 3rd largest
// holding Ask about …"): the holdings to look at are one table (Stock · Today · Total · From cost · Size), biggest loss first.
export const HOLDING_COLUMNS = Object.freeze(['Stock', 'Today', 'Total', 'From cost', 'Size']);
const signedPct = v => (typeof v === 'number' && Number.isFinite(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${fixed(Math.abs(v), 1)}%` : '—');
const ordinalOf = n => (n ? `${n}${n % 100 >= 11 && n % 100 <= 13 ? 'th' : ({1: 'st', 2: 'nd', 3: 'rd'})[n % 10] || 'th'}` : '—');
/** The rows biggest loss first (a holding with no P&L last). */
export const byLoss = rows => [...rows].sort((a, b) => (typeof a.pnl === 'number' ? a.pnl : Infinity) - (typeof b.pnl === 'number' ? b.pnl : Infinity));

// WP-1: replace with the shared table component (DataTable, phone mode)
export function HoldingsTable({rows, showRupees, testid}) {
  return <div className={styles.tableWrap}><table className={styles.table} data-testid={testid}>
    <thead><tr>{HOLDING_COLUMNS.map(c => <th key={c} scope="col" className={c === 'Stock' ? undefined : styles.num}>{c}</th>)}</tr></thead>
    <tbody>{byLoss(rows).map(h => <tr key={h.symbol} data-testid="holding-line" data-symbol={h.symbol}>
      <th scope="row" data-label="Stock"><b>{h.symbol}</b> <AskAbout symbol={h.symbol} className="ui-chip" />{/* T-2458 */}</th>
      <td data-label="Today" className={styles.num}>{h.dayChangeText || '—'}</td>
      <td data-label="Total" className={styles.num}>{showRupees && h.pnl != null ? exactMoney(h.pnl, {sign: true}) : '—'}</td>
      <td data-label="From cost" className={styles.num}>{signedPct(h.pnlPct)}</td>
      <td data-label="Size" className={styles.num} title={h.sizeRank ? `${ordinalOf(h.sizeRank)} largest holding` : undefined}>{ordinalOf(h.sizeRank)}</td>
    </tr>)}</tbody>
  </table></div>;
}


export function holdingsViewCards(view, {showRupees, kiteAt, closed = false, news = null}) {
  if (!view.holdings.length) return [];
  const cards = [];
  const base = holdingsAge(kiteAt, closed);   // T-1811: the same age as the KPI tiles (closed off-market, never STALE)
  if (view.actNow.length) cards.push({id: 'act-now', title: 'Needs a look', ...base,
    chip: <span className="ui-chip" data-tone="act">{view.actNow.length}</span>,
    body: <><p className="ui-state" data-testid="holdings-rule">{NEEDS_A_LOOK_RULE}</p>
      <HoldingsTable rows={view.actNow} showRupees={showRupees} testid="holdings-act-now" /></>});
  const facts = holdingsFactsLines(view, {showRupees});
  if (facts.length) cards.push({id: 'hold-facts', title: 'Largest holding and loss', ...base,
    body: <ul className="ui-state" data-testid="holdings-facts">{facts.map((f) => <li key={f.id} data-fact={f.id}>{f.text}</li>)}</ul>});
  if (view.watch.length) cards.push({id: 'watch', title: 'Keep an eye on', ...base,
    body: <HoldingsTable rows={view.watch} showRupees={showRupees} testid="holdings-watch" />});
  // T-2560: the news read failed with nothing to show: say so with a Retry of the news read only (never "no news")
  const newsFailed = Boolean(news?.error) && !view.withNews.length;
  cards.push({id: 'hold-news', title: 'News on what you hold',
    body: newsFailed ? <ErrorState what="the news on what you hold" lastGood={news.at} onRetry={news.retry} detail={news.error} />
      : view.withNews.length
      ? <ul className="ui-state" data-testid="holdings-news">{view.withNews.flatMap((h) => h.news.slice(0, 2).map((n, i) => <li key={`${h.symbol}-${i}`}>
        <b>{h.symbol}</b> · {safeHttpUrl(n.url) ? <a href={safeHttpUrl(n.url)} target="_blank" rel="noopener noreferrer">{n.title}</a> : n.title}{n.published ? ` · ${n.published}` : ''}</li>))}</ul>
      : <div data-testid="holdings-news-none"><EmptyState title="No recent news on what you hold"
        reason="No story in 3 days names a stock you hold" /></div>});
  const {largest, topThreePct, perStock} = view.concentration;
  cards.push({id: 'concentration', title: 'Concentration and sectors', ...base,
    body: <div data-testid="holdings-concentration">
      {largest ? <p className="ui-state">Largest: {largest.symbol}, {share(largest.pct)} of the portfolio · top three {share(topThreePct)}</p>
        : <EmptyState state="waiting" what="Kite last prices" reason="Each holding's share of the portfolio needs its last price from Kite." />}
      <ul className="ui-state">{perStock.slice(0, 8).map((s) => <li key={s.symbol}>{s.symbol} {share(s.pct)}</li>)}</ul>
      {sectorCoverageText(view) ? <p className="ui-state" data-testid="holdings-sector-coverage">{sectorCoverageText(view)}</p> : null}
      {view.sectorsKnown ? <ul className="ui-state" data-testid="holdings-sectors">{view.sectors.map((s) => <li key={s.sector}>{s.sector} {share(s.pct)}</li>)}</ul> : null}
      {view.sectorNote ? <p className="ui-state" data-testid="holdings-sector-note">{view.sectorNote}</p> : null}
      {view.sectorSources?.length ? <p className="ui-state" data-testid="holdings-sector-source">Sectors: {view.sectorSources.join('; ')}</p> : null}
      {view.excluded > 0 ? <p className="ui-state" data-testid="holdings-excluded">{view.excluded} holding(s) left out: value unavailable</p> : null}
      <p className="ui-state">Shares only: you set your own limits (advisory).</p>
    </div>});
  cards.push({id: 'apart', title: 'Long-term holdings only',
    // T-2428: the link has its own line; inside the one-line state text its ellipsis cut it off the card
    body: <div data-testid="holdings-apart">
      <p className="ui-state">These are shares you hold in your demat account.</p>
      <p className="ui-state">Today&apos;s buys and F&amp;O positions are kept apart:</p>
      <p className="ui-state"><a href="/trades">Trades › Open</a></p>
    </div>});
  return cards;
}
