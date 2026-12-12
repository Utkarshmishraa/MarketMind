'use client';

// Trades › Holdings: the Kite holdings, read-only (T-2590, owner 1 Nov 2026: the manual-holdings import, its imported list,
// the Insights and Portfolio summary cards that read only that list, and the per-holding analysis opened from it are
// deleted; Kite holdings show by themselves and nothing is held outside Kite).
import {DataTable, Chip} from '@/components/ui';
import { useMemo } from 'react';
import styles from './portfolio.module.css';
import {exactMoney, fixed} from '@/lib/ui-core/money.js';
import {holdingsAge, holdingsKpis, kiteFigures} from './holdings-template';
import {buildHoldingsView} from './holdings-view';
import {HOLDINGS_PAGE_HELP, HoldingsAtOpen, holdingsViewCards} from './holdings-cards.jsx';
import {holdingReviewCards} from './holding-review.jsx';
import {usePageHelpLines} from '@/components/ui/use-page-help';

import {mutualFundsCards} from './mutual-funds.jsx';
import {useNews} from '@/hooks/useNews';
import {mapStory} from '@/components/news/model';
import { brokerHoldingsState } from '@/lib/portfolio-broker';
import { useTrustedAppAccess } from '@/lib/app-access';
import { marketSession } from '@/lib/trading-window';
import { usePortfolio } from '@/hooks/usePortfolio';
import QuoteAge, {NoQuoteTimeNote} from './QuoteAge';
import { mapKiteHoldings, holdingValue, mergeSameStock } from './model';
import {PageLayout} from '@/components/ui';
import AccountSelector from '@/components/ui/AccountSelector';
import {accountTitle, useAccountChoice} from '@/lib/account-choice';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import {ContractLink} from '@/components/chart/quick-view-context';
import {useShellSession} from '@/lib/shell-session';
import {beforeOpenLine} from '@/lib/ui-core/empty-words';

// T-913: the session state comes from the one client session check (lib/trading-window marketSession over the schedule +
// holiday calendar of GET /api/ideas/config-context). An unknown session (schedule unreadable) counts as open.
export function isIndiaMarketOpen(config, now = Date.now()) {
  return marketSession(config, now).state !== 'closed';
}

const holdingNumber = value => holdingValue(value) == null ? '—' : fixed(holdingValue(value), 0);
const holdingRupees = value => holdingValue(value) == null ? '—' : exactMoney(value);

// The one table (components/ui DataTable, stacked on a phone): Kite's columns; `face` keeps Stock · Qty · Value · P&L.
function kiteColumns({showRupees, face, noQuoteTime, quoteTime, checkedAt, closed, preOpen = null}) {
  return [
    {key: 'instrument', header: 'INSTRUMENT', render: row => <><span data-testid="kite-holding-tile" />
      <ContractLink contract={{symbol: row.symbol || row.tradingsymbol, exchange: row.exchange || 'NSE', kind: 'EQUITY'}} data-testid="holding-quick-view">{row.symbol || row.tradingsymbol || 'Symbol not known'}</ContractLink>
      {showRupees && !face ? <small data-testid="kite-market-value" className={styles.sub}>Market value {holdingRupees(row.marketValue)}</small> : null}</>},
    {key: 'qty', header: 'QTY', render: row => <>{row.sharesText}
      {row.soldText ? <small className={styles.sub}>{row.soldText}</small> : null}
      {row.t1Visible ? <small className={styles.sub}>T1 {holdingNumber(row.t1Quantity)}</small> : null}
      {row.pledgedVisible ? <small className={styles.sub}>pledged {holdingNumber(row.pledgedQuantity)}</small> : null}</>},
    ...(showRupees && face ? [{key: 'value', header: 'VALUE', align: 'end', render: row => holdingRupees(row.marketValue)}] : []),
    ...(showRupees && !face ? [{key: 'avg', header: 'AVG COST', align: 'end', render: row => holdingRupees(row.avgPrice)},
      {key: 'ltp', header: 'LTP', align: 'end', render: row => <>{holdingRupees(row.ltp)}{noQuoteTime ? null : <QuoteAge
        at={quoteTime(row)} checkedAt={checkedAt} basis={row.priceBasis || row.price_basis} asOf={row.priceAsOf || row.price_as_of} closed={closed} />}</>}] : []),
    // T-3811 (live 17 Nov 08:25: SBIN "+0.00%" though it rose 0.97% on 16 Nov): before the open Kite's day change is
    // the new day's (nothing traded yet), so the column waits for the open instead of printing 0
    ...(!face ? [{key: 'day', header: 'DAY CHG%', align: 'end', render: row => (preOpen ? <span title={preOpen} data-testid="day-before-open">—</span>
      : <span data-dir={row.dayDirection} aria-label={row.dayChange !== null ? row.dayChangeAccessible : undefined}>{row.dayChangeText}</span>)}] : []),
    ...(showRupees ? [{key: 'pnl', header: 'P&L', align: 'end', render: row => <span data-dir={row.pnlDirection}>{row.pnl == null ? '—' : exactMoney(row.pnl, {sign: true})}</span>}] : []),
  ];
}

/** Kite's read-only holding snapshot. UI spec HO7 (16 Nov: the table scrolled both ways inside its card, 887 / 538 px and
 *  sideways): `face` = the card's face, Stock · Qty · Value · P&L; the full table (avg cost, LTP, day change) is the
 *  card's drawer. */
export function KiteHoldingsTable({rows = [], showRupees = false, checkedAt = null, closed = false, face = false, preOpen = null}) {
  if (!Array.isArray(rows) || rows.length === 0) return null;
  const mappedRows = mapKiteHoldings(rows).valued;
  const quoteTime = row => row.priceAt || row.price_at || row.priceAsOf || row.price_as_of;
  // T-3044: no row has a quote time: one line above the table instead of the same words on every row (off-market each row keeps its last close)
  const noQuoteTime = showRupees && !closed && !mappedRows.some(quoteTime);
  return (
    <div className={styles.kiteCards} data-testid="kite-holding-tiles">
        {noQuoteTime ? <NoQuoteTimeNote checkedAt={checkedAt} /> : null}
        <div data-testid="kite-holdings-table"><DataTable columns={kiteColumns({showRupees, face, noQuoteTime, quoteTime, checkedAt, closed, preOpen})}
          rows={mappedRows.map((row, i) => ({...row, key: `${row.symbol || row.tradingsymbol || 'holding'}-${i}`}))} rowKey={r => r.key}
          label="Kite holdings from Kite" /></div>
    </div>
  );
}

// ── main page ────────────────────────────────────────────────────────────────
export default function PortfolioPage({embedded = false}) {
  const portfolio = usePortfolio();
  // null until mounted, then true only on this PC: rupee values stay hidden until the browser is known to be local.
  const showRupees = useTrustedAppAccess();
  // T-913: the session schedule + holiday calendar (undefined while loading, null when unreadable)
  const marketOpen = isIndiaMarketOpen(portfolio.session.data);
  const lastSession = marketSession(portfolio.session.data).lastSession || null;   // the day the off-market prices are from
  // T-3419: the viewer's Kite account choice (A, B, Both; default B): A or B is that account's holdings alone (its card,
  // its tiles); Both is each account's own card side by side
  const [account] = useAccountChoice();
  const allGroups = Array.isArray(portfolio.kiteHoldings.data?.groups) ? portfolio.kiteHoldings.data.groups : [];
  const held = chosenHoldings(portfolio.kiteHoldings.data, account);
  // T-3911 (live 17 Nov: Both showed Account B's 5.98 L / 13 stocks under "Both"): Both adds every account's own rows,
  // named; one account not read means no Both total at all (its card says why, the other account's card still shows)
  const both = account === 'both' && Array.isArray(held?.groups) && held.groups.length > 1 ? bothAccountsHeadline(held.groups) : null;
  const broker = brokerHoldingsState(portfolio.kiteConnection.data, both || held);
  const shownRead = both || held;
  const kiteRows = shownRead?.ok && Array.isArray(shownRead.rows)
    ? shownRead.rows : [];
  const newsRead = useNews({windowHours: 72, offset: 0, limit: 60});   // T-2446: the News page's own cached read, filtered to what you hold

  const kite = shownRead?.ok ? kiteFigures(kiteRows) : null;
  const kiteAt = shownRead?.syncedAt || portfolio.kiteHoldings.dataUpdatedAt || null;
  const kiteReason = both && !both.ok ? both.detail : held && !held.ok ? broker.detail || broker.title
    : portfolio.kiteHoldings.isError ? 'Kite holdings could not be read' : null;
  // T-2560: a failed holdings read (no answer at all) is the shared error state with a Retry of this read only; Kite's own
  // "not connected" answer stays the card's plain unavailable state
  const readFailed = !held && portfolio.kiteHoldings.isError;
  const closed = !marketOpen;   // T-1811: the one session answer for the tiles, the cards and the rows
  const shellSession = useShellSession();   // T-2856: the shell's one session answer (before-the-open words)
  const preOpen = beforeOpenLine(shellSession, 'today’s price moves');   // T-3811: the day change column waits for the open
  const kiteCard = {id: 'kite', title: 'Kite holdings', ...holdingsAge(kite ? kiteAt : null, closed), w: 2,   // wide (spec 3.3 R3: a table): its 6 columns never fit one column (t1095)
    ...(kite || readFailed ? {} : {state: kiteReason ? 'na' : undefined, reason: kiteReason || undefined}),
    chip: <Chip tone={broker.tone === 'good' ? 'ok' : broker.tone === 'warn' ? 'act' : 'info'}>{kite ? 'read-only' : 'not read'}</Chip>,
    body: readFailed ? <ErrorState what="your Kite holdings" lastGood={null} onRetry={() => portfolio.kiteHoldings.refetch()}
      detail={portfolio.kiteHoldings.error?.message || 'no answer'} />
      : <KiteHoldingsBody rows={kiteRows} broker={broker} showRupees={showRupees} checkedAt={held?.syncedAt} closed={closed}
        atOpen={portfolio.atOpen.data} preOpen={preOpen} />};
  // T-3396: two Kite accounts: one holdings card per account (book first, a tracked one labelled), each with its own rows
  // and figures, never added together; the tiles and the view cards are the headline account's, named.
  const groups = Array.isArray(held?.groups) ? held.groups : null;
  const headline = groups ? held : null;
  const kiteCards = groups && !readFailed ? accountHoldingsCards(groups, {showRupees, closed, atOpen: portfolio.atOpen.data, headline, preOpen})
    : [kiteCard];
  const holdingsView = useMemo(() => buildHoldingsView({rows: kiteRows, stories: (newsRead.data?.items || []).map((x) => mapStory(x)), closed}), [kiteRows, newsRead.data, closed]);
  const newsState = {error: newsRead.error ? newsRead.error.message || 'no answer' : '', at: newsRead.dataUpdatedAt || null, retry: () => newsRead.refetch()};
  const viewCards = kite ? holdingsViewCards(holdingsView, {showRupees, kiteAt, closed, news: newsState}) : [];
  usePageHelpLines('holdings-apart', HOLDINGS_PAGE_HELP);
  // T-2507 C (design 8.2): Holdings value, Today, Total P&L, Needs a look; cash is the Desk's Size card
  const kpis = holdingsKpis({kite, kiteAt, kiteReason, broker, needsLook: kite ? holdingsView.needsLook.length : null, showRupees, closed, session: shellSession,
    scope: both ? BOTH_SCOPE : headline && groups.length > 1 ? accountTitle(headline) : null, parts: both?.parts || null, lastSession});   // UI spec HO9: the account once
  // T-3427: the holding review cards (owner only: shown where rupee values are shown), after the act-now / watch cards;
  // T-3911: A or B shows that account's review alone (B's choice drew an Account A section)
  const reviewAccounts = account !== 'both' && Array.isArray(held?.groups) && held.groups.length === 1 ? held.groups.map(g => g.account) : null;
  const reviewCards = showRupees ? holdingReviewCards(portfolio.review?.data, {session: shellSession, lastSession, only: reviewAccounts}) : [];
  // T-3584: Kite's mutual funds and SIPs, one card per account for the same account choice, after the stock holdings
  const fundCards = mutualFundsCards(portfolio.mutualFunds?.data, {showRupees, choice: account,
    pending: !portfolio.mutualFunds || portfolio.mutualFunds.isPending});
  const cards = [...viewCards, ...reviewCards, ...kiteCards, ...fundCards];   // act now / watch first (T-1473), the review, the Kite holdings table(s), then the funds
  // T-1648 (smoke of 387f5b60: Holdings CLS 0.347): the cards follow the Kite holdings (a card per holding goes first).
  // Until the Kite read has answered once (data or error), one loading card holds the grid; the cards are then drawn
  // once, at their settled places.
  const layoutKnown = Boolean(held || portfolio.kiteHoldings.isError);
  const Frame = embedded ? 'section' : 'main';   // owner 12 Dec 2026: Holdings under Strategies in the one Book tab
  const shownCards = layoutKnown ? cards : [{id: 'loading', title: 'Holdings',
    body: <p className="ui-state" role="status" data-testid="portfolio-cards-loading">Reading your Kite holdings…</p>}];
  return (
    <Frame className={styles.holdingsPage} data-testid="portfolio-page">
      {embedded ? null : <h1 className="ui-sr">Trades · Holdings</h1>}
      <PageLayout label="Trades · Holdings" kpis={kpis} cards={shownCards}
        top={allGroups.length > 1 ? <AccountSelector choices={allGroups} /> : null} />
    </Frame>
  );
}

/** T-3419: the holdings answer for the viewer's account choice. A or B: that account's own read (its rows head the page
 *  and it is the one card); Both, a one-account machine, or a letter with no account here: the answer as read. */
export function chosenHoldings(data, choice) {
  const groups = Array.isArray(data?.groups) ? data.groups : null;
  if (!groups || choice === 'both') return data;
  const one = groups.find(g => g.letter === choice);
  return one ? {...one, groups: [one]} : data;
}

export const BOTH_SCOPE = 'Both accounts';

/** T-3911: the Both choice's headline read: every account's own rows added together, each row keeping its account, with
 *  each account's own figures in `parts` (what the total adds up). One account not read: no total (ok false, `detail`
 *  names it), never one account's figure under the Both label. The age is the oldest account's read. */
export function bothAccountsHeadline(groups = []) {
  const missing = groups.filter(g => !g?.ok);
  if (missing.length) {
    return {ok: false, rows: [], parts: null, syncedAt: '',
      detail: `${missing.map(accountTitle).join(' and ')} not read: no total of both accounts`};
  }
  // T-3811 (live 19 Nov: SHIPWAVES, held in both accounts, counted as two holdings): one row per stock in the Both read
  const rows = mergeSameStock(groups.flatMap(g => (g.rows || []).map(r => ({...r, accountId: r.accountId || g.account, accountLabel: r.accountLabel || g.label}))));
  const parts = groups.map(g => ({account: g.account, name: accountTitle(g), figures: kiteFigures(g.rows || [])}));
  const times = groups.map(g => g.syncedAt || '');
  const syncedAt = times.some(t => !t) ? '' : times.reduce((a, b) => (Date.parse(a) <= Date.parse(b) ? a : b));
  return {ok: true, rows, parts, syncedAt, detail: ''};
}

/** T-3396: one Kite holdings card per account, in the order served (the book first). Each card draws only its own
 *  account's rows and figures; an account not logged in says so and shows nothing else. */
export function accountHoldingsCards(groups, {showRupees = false, closed = false, atOpen = null, headline = null, preOpen = null} = {}) {
  return groups.map((g, i) => {
    const name = accountTitle(g);
    const notLoggedIn = g.loggedIn === false;
    const kite = g.ok ? kiteFigures(g.rows || []) : null;
    const broker = notLoggedIn
      ? {tone: 'neutral', state: 'not-connected', title: `${name}: not logged in`, detail: g.detail || 'Log in to Kite from Settings to read its holdings.'}
      : brokerHoldingsState({connected: true}, g);
    const reason = g.ok ? undefined : notLoggedIn ? `${name}: not logged in to Kite` : broker.detail || broker.title;
    return {id: i === 0 ? 'kite' : `kite-${g.account}`, title: groups.length > 1 ? `Kite holdings · ${name}` : 'Kite holdings', ...holdingsAge(kite ? g.syncedAt || null : null, closed), w: 2,
      ...(kite ? {} : {state: 'na', reason}),
      chip: <Chip tone={broker.tone === 'good' ? 'ok' : broker.tone === 'warn' ? 'act' : 'info'}>{notLoggedIn ? 'not logged in' : kite ? 'read-only' : 'not read'}</Chip>,
      body: <div data-testid="kite-account-group" data-account={g.account} data-role={g.role}>
        {notLoggedIn ? <p className="ui-state" role="status" data-state="not-logged-in">{broker.title}. {broker.detail}</p>
          : <KiteHoldingsBody rows={g.rows || []} broker={broker} showRupees={showRupees} checkedAt={g.syncedAt} closed={closed}
            atOpen={headline && g.account === headline.account ? atOpen : null} face />}
      </div>,
      // UI spec HO7: every column (avg cost, LTP, day change) in the card's drawer
      ...(kite && kite.valued.length ? {detail: <KiteHoldingsTable rows={kite.valued} showRupees={showRupees} checkedAt={g.syncedAt} closed={closed} preOpen={preOpen} />} : {})};
  });
}

/** T-3396: Kite's "Holdings auction list" (GET /portfolio/holdings/auctions, per account). T-3400: the Kite Connect v3
 * portfolio docs (https://kite.trade/docs/connect/v3/portfolio/, retrieved 13 Nov 2026) say it lists the auctions
 * currently being held, showing only stocks you hold in your demat account: an auction running in a stock you hold,
 * not a claim that your holding is being auctioned. Said that way, as information. */
export function AuctionWarning({rows = [], closed = false}) {
  const held = rows.filter(r => r?.inAuction === true).map(r => r.symbol || r.tradingsymbol).filter(Boolean);
  if (!held.length) return null;
  return <p className="ui-state" role="status" data-tone="info" data-testid="holdings-auction"
    title="Kite's holdings auction list: auctions being held now, shown only for stocks in your demat account">
    {/* T-4274 (live 04:09: 'running now' on a closed market): off-market it is the last session's list */}
    {closed ? 'In the last session’s exchange auction list' : 'Exchange auction running now'} in stocks you hold (Kite&apos;s auction list): {held.join(', ')}</p>;
}

/** The Kite holdings card: the broker state in words, the allocation and the holdings table (read-only, from Kite). */
export function KiteHoldingsBody({rows = [], broker = null, showRupees = false, checkedAt = null, closed = false, atOpen = null, face = false, preOpen = null}) {
  const kite = kiteFigures(rows);
  // tall (the card spans the grid's height, T-1576: 'full'; three rows under the holding cards, T-1604: 'short'): the
  // allocation chart is larger and the parts share the height
  return <section aria-label="Kite holdings overview" className={styles.kiteBody}>
    {broker ? <p className="ui-state" role="status" data-state={broker.state} title={broker.detail}>{broker.title}{showRupees ? '' : ' · P&L values hidden on this host'}</p> : null}
    <AuctionWarning rows={rows} closed={closed} />
    {kite.valued.length ? <>
      {/* T-2959: the holdings' expected change at the GIFT NIFTY implied open (the Tracker's at_open; RESEARCH, advisory) */}
      <HoldingsAtOpen block={atOpen} showRupees={showRupees} />
      <KiteHoldingsTable rows={kite.valued} showRupees={showRupees} checkedAt={checkedAt} closed={closed} face={face} preOpen={preOpen} />
    </> : rows.length ? <EmptyState state="unavailable" title="Kite sent holdings without values"
        reason="No substitute values are shown. The table fills with Kite's next holdings read." />
      : <EmptyState title="No holdings in Kite" reason="Kite lists no shares in your demat account" />}
    <p className="ui-state">Bought today (CNC) and F&amp;O positions: <a href="/trades">Trades › Open</a></p>
  </section>;
}
