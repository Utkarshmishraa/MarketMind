'use client';
// T-1223 / T-1403 P7 / T-2448 / T-2490 (owner 30 Oct 2026: "look at the screen and understand what has to be done ...
// club them, show similar details in the same places"), T-2507 (design 8.2): News › India and News › World on the
// one-layout template.
//   KPI strip   one tile per card, then freshness (./news-screens newsKpis): your trades and holdings, watchlist and ideas,
//               market-wide, newest, feed.
//   toolbar     one slim row over the cards (window, search, NSE-linked, the count, Refresh, Load more); no tall card. With
//               ?symbol= (the link other pages give) only that symbol's stories, with "Show all".
//   cards       one ROW PER SYMBOL (symbol, move today, why it touches you, story count, newest headline, time IST):
//               Your trades and holdings (act) · Watchlist and ideas (watch) · Market-wide (stories naming no stock) ·
//               Other stocks. A row opens the drawer with every story in full.
//   drawer      a symbol: move, why, quick view, every story; a story: headline, source, AI summary (labelled with its
//               provider), the source's own summary, India context, the original link.
// Index prices live in the market strip and the AI library figures on System › AI, so neither is repeated here.
// Container only: useNews pages (GET /api/news), the reads of your positions / holdings / watchlist / ideas other pages
// already make (one React Query key each), and one batched price read of your stocks in the news.
import {useEffect, useState, type ReactNode} from 'react';
import {useQueries, useQuery, useQueryClient} from '@tanstack/react-query';
import {AiLabel, PageLayout, useDrawer, type GridCard} from '@/components/ui';
import {getKiteHoldingsResult, getMarketNews} from '@/lib/api-client';
import {istDateTime, istDateTimeLong} from '@/lib/ist-format';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import AskAbout from '@/components/ask/AskAbout';
import {newsQuery} from '@/hooks/useNews';
import type {NewsPageBody} from '@/hooks/useNews';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import type {OpsBoard} from '@/hooks/useOpsBoard';
import {useHoldings} from '@/hooks/useHoldings';
import {kitePositionsQuery} from '@/hooks/usePersonalTrades';
import {fetchWatchlist} from '@/components/paper-ledger/outside-calls';
import {QUERY_KEYS, useDataset} from '@/hooks/query-core';
import {useShellSession} from '@/lib/shell-session';
import {layoutPhase} from '@/lib/poll-cadence';
import {plain, plainText} from '@/lib/plain-words';
import {ContractLink} from '@/components/chart/quick-view-context';
import {useAiStatus} from '../useAiStatus';
import {mapFeed, NEWS_PAGE_SIZE, rowTime, WINDOWS, type StoryView} from './model';
import {groupBySymbol, holdingSymbols, ideaSymbols, movePct, movesBySymbol, MOVE_UNAVAILABLE, positionSymbols, symbolsNeedingPrice,
  TIE_WORD, watchlistSymbols, type SymbolRow} from './priority';
import {newsCardPlan, newsKpis, ROWS_IN_CARD, type CardPlan} from './news-screens';
import {storiesOn} from '@/lib/story-match';
import {INDICES} from '@/components/chart/quick-contract';
import own from './News.module.css';
import {useAiHidden, withoutAiSummaries} from '@/lib/ai-visibility';

const selectAi = (board: OpsBoard) => board.ai;
const placeOf = (story: StoryView) => (story.india ? 'India effect' : story.region === 'IN' ? 'India' : story.region);
const toneOf = (pct: number | null) => (pct === null ? 'info' : pct > 0 ? 'up' : pct < 0 ? 'down' : 'info');

/** A stock's move today, coloured by direction with its sign (never colour alone); "move n/a" when unknown. */
export function Move({pct}: {pct: number | null}) {
  const t = movePct(pct);
  return t ? <span className={`ui-tone ${own.move}`} data-tone={toneOf(pct)} data-testid="news-move" title={`${t} today`}>{t}</span>
    : <span className={own.moveNa} data-testid="news-move" title={MOVE_UNAVAILABLE}>move n/a</span>;
}

/** The full text of one story (the drawer). */
export function StoryFull({story}: {story: StoryView}) {
  return <section className={own.full} data-story-full={story.key}>
    <p className={own.fullHead}>{story.url ? <a href={story.url} target="_blank" rel="noopener noreferrer">{story.title}</a> : story.title}</p>
    <p className={own.meta}><span title={story.publishedTitle}>{story.published}</span> · {story.attribution} · {placeOf(story)}</p>
    {story.symbols.length ? <p className={own.meta}>{story.symbols.map((sym) => <ContractLink key={sym} contract={{symbol: sym, exchange: 'NSE', kind: 'EQUITY'}} className="ui-chip"
      data-testid="news-symbol-chip" title={`${sym}: quick view (chart, price, levels)`}>{sym}</ContractLink>)}</p> : null}
    {story.ai ? <div className={own.ai} data-testid="news-ai-summary"><AiLabel model={story.ai.model} provider={story.ai.provider} /><p className={own.text}>{story.ai.text}</p></div> : null}
    <p className={own.text}><span className={own.label}>From the source:</span> {story.summary}</p>
    {story.context.map((c) => <p key={c.key} className={own.text}><span className={own.label}>{c.label}</span> {c.text}</p>)}
    <p className={own.meta}>{story.outlets}{story.url ? <> · <a href={story.url} target="_blank" rel="noopener noreferrer">Read the original</a></> : null}</p>
    {/* T-2458: ask about the story's first company (the one Ask panel, its facts and stored news) */}
    {story.symbols.length ? <p className={own.meta}><AskAbout symbol={story.symbols[0]} /></p> : null}
  </section>;
}

/** A symbol's drawer: its move, why it touches you, the quick view, every story about it. */
function SymbolDetail({row}: {row: SymbolRow}) {
  return <div className={own.detail} data-testid="news-symbol-detail" data-symbol={row.symbol}>
    <p className={own.facts}>
      {row.move.pct === null ? <span className={own.moveNa}>{MOVE_UNAVAILABLE}</span> : <><Move pct={row.move.pct} /> today</>}
      <span>· {row.why}</span>
      <span>· {row.stories.length} {row.stories.length === 1 ? 'story' : 'stories'}</span>
      <ContractLink contract={{symbol: row.symbol, exchange: 'NSE', kind: 'EQUITY'}} className="ui-btn" title={`${row.symbol}: quick view (chart, price, levels)`}>Chart and price</ContractLink>
    </p>
    {row.stories.map((s) => <StoryFull key={s.key} story={s} />)}
  </div>;
}

/** One row per symbol: symbol, move, tie, count, time; the newest headline on one line. Click: the drawer. */
export function SymbolRows({rows, now}: {rows: SymbolRow[]; now: number}) {
  const drawer = useDrawer();
  return <ul className={own.rows} data-testid="news-symbol-rows">
    {rows.map((row) => {
      const top = row.stories[0];
      return <li key={row.symbol}>
        <button type="button" className={own.row} data-testid="news-symbol-row" data-symbol={row.symbol} data-tie={row.tie}
          title={`${row.symbol}: ${row.why} · ${row.stories.length} ${row.stories.length === 1 ? 'story' : 'stories'}`}
          onClick={() => drawer.open({id: `news:symbol:${row.symbol}`, title: `${row.symbol} · ${TIE_WORD[row.tie]}`, body: <SymbolDetail row={row} />})}>
          <span className={own.line1}>
            <span className={own.sym}>{row.symbol}</span>
            <Move pct={row.move.pct} />
            {row.tie !== 'other' ? <span className="ui-chip" data-tone={row.tie === 'position' || row.tie === 'holding' ? 'act' : 'dec'}>{TIE_WORD[row.tie]}</span> : null}
            {row.india ? <span className="ui-chip" data-tone="info">India effect</span> : null}
            <span className={own.count}>{row.stories.length > 1 ? `${row.stories.length} stories` : ''}</span>
            <time className={own.time} dateTime={row.newestAt || undefined} title={top?.publishedTitle}>{rowTime(row.newestAt, now)}</time>
          </span>
          <span className={own.line2}>{top?.title}</span>
        </button>
      </li>;
    })}
  </ul>;
}

/** One row per story that names no stock: headline on one line, then time, outlet. Click: the story in the drawer. */
export function StoryRows({stories, now}: {stories: StoryView[]; now: number}) {
  const drawer = useDrawer();
  return <ul className={own.rows} data-testid="news-story-rows">
    {stories.map((s) => <li key={s.key}>
      <button type="button" className={own.row} data-testid="news-story" data-region={s.region} title={s.title}
        onClick={() => drawer.open({id: `news:story:${s.key}`, title: s.outlet || 'Story', body: <StoryFull story={s} />})}>
        <span className={own.line2Strong}>{s.title}</span>
        <span className={own.line1}>
          <time className={own.timeLead} dateTime={s.publishedAt || undefined} title={s.publishedTitle}>{rowTime(s.publishedAt, now)}</time>
          <span className={own.src}>{s.outlet}</span>
          {s.ai ? <span className="ui-chip" data-tone="info" title="An AI summary is in the drawer, labelled with its provider">AI summary</span> : null}
        </span>
      </button>
    </li>)}
  </ul>;
}

/** The slim toolbar over the cards (owner: no tall "Find stories" card, no empty column under it). */
export function NewsToolbar({windowHours, onWindow, search, onSearch, linkedOnly, onLinked, count, onRefresh, refreshing, refreshDisabled, onMore, moreLabel, moreDisabled, error, focus = '', allHref = '/news'}: {
  windowHours: number; onWindow: (h: number) => void; search: string; onSearch: (s: string) => void; linkedOnly: boolean; onLinked: (v: boolean) => void;
  count: string; onRefresh: () => void; refreshing: boolean; refreshDisabled: boolean; onMore: () => void; moreLabel: string; moreDisabled: boolean; error: string;
  focus?: string; allHref?: string}) {
  return <div className={own.toolbar} role="search" aria-label="Find stories" data-testid="news-toolbar">
    {focus ? <span className="ui-chip" data-testid="news-focus">Only {focus} · <a href={allHref}>Show all</a></span> : null}
    <select value={windowHours} onChange={(e) => onWindow(Number(e.target.value))} aria-label="Publication window">
      {WINDOWS.map((w) => <option key={w.hours} value={w.hours}>{w.label}</option>)}
    </select>
    <input className={own.search} type="search" value={search} onChange={(e) => onSearch(e.target.value)} placeholder="Search headlines" aria-label="Search headlines" />
    <label className={own.check}><input type="checkbox" aria-label="Only stories linked to Indian stocks" checked={linkedOnly} onChange={(e) => onLinked(e.target.checked)} /> NSE-linked only</label>
    <span role="status" className={own.countLine} data-testid="news-count">{count}</span>
    <span className={own.actions}>
      <button type="button" className="ui-btn" disabled={refreshDisabled} onClick={onRefresh}>{refreshing ? 'Refreshing…' : 'Refresh'}</button>
      <button type="button" className="ui-btn" disabled={moreDisabled} onClick={onMore}>{moreLabel || 'Load more stories'}</button>
    </span>
    {error ? <ErrorState title="Could not refresh news sources" action={<button type="button" className="ui-btn" onClick={onRefresh}>Retry</button>} /> : null}
  </div>;
}

export interface NewsReadFailure {
  id: string;
  what: string;
  at?: number;
  hasData: boolean;
  retry: () => unknown;
}

export function NewsReadError({failure}: {failure: NewsReadFailure}) {
  const lastGood = failure.hasData && failure.at ? istDateTimeLong(failure.at) : '';
  return <ErrorState title={`Could not read ${failure.what}`}
    message={lastGood ? `Last good data: ${lastGood} IST.` : 'No successful read is available yet.'}
    action={<button type="button" className="ui-btn" onClick={() => failure.retry()}>Retry</button>} />;
}

export function toCard(plan: CardPlan, now: number, failures: NewsReadFailure[] = []): GridCard {
  const card = plainNewsCard(plan, now);
  if (!failures.length) return card;
  return {...card, state: undefined, reason: undefined, urgency: 'act',
    body: <>{failures.map(failure => <NewsReadError key={failure.id} failure={failure} />)}{card.body}</>};
}

/** A card plan (./news-screens newsCardPlan) as a grid card: the first rows in the body, the rest under "more". */
function plainNewsCard(plan: CardPlan, now: number): GridCard {
  const head = {id: plan.id, title: plan.title, urgency: plan.urgency, count: plan.count};
  if (plan.state === 'na') return {...head, state: 'na', reason: plan.line};
  const extra = plan.footer ? <span data-testid="news-unread">{plan.footer}</span> : undefined;
  if (plan.rows?.length) {
    return {...head, footer: extra, body: <SymbolRows rows={plan.rows.slice(0, ROWS_IN_CARD)} now={now} />,
      full: plan.rows.length > ROWS_IN_CARD ? <SymbolRows rows={plan.rows.slice(ROWS_IN_CARD)} now={now} /> : undefined};
  }
  if (plan.stories?.length) {
    return {...head, body: <StoryRows stories={plan.stories.slice(0, ROWS_IN_CARD)} now={now} />,
      full: plan.stories.length > ROWS_IN_CARD ? <StoryRows stories={plan.stories.slice(ROWS_IN_CARD)} now={now} /> : undefined};
  }
  return {...head, footer: extra, body: <div data-testid="news-line"><EmptyState
    state={plan.line?.startsWith('Reading ') ? 'waiting' : plan.line?.includes('could not be read') ? 'unavailable' : 'none'}
    title={plan.line || 'No stories have been recorded yet.'}
    reason={plan.id === 'yours' ? 'Matching stories appear when the feed names one of your stocks.' : 'Stories appear as news sources publish and the feed records them.'} today /></div>};
}

export default function NewsBoard({tab = 'india', symbol = ''}: {tab?: 'india' | 'world'; symbol?: string}) {
  const focus = symbol.trim().toUpperCase();
  const client = useQueryClient();
  const [now, setNow] = useState(() => Date.now());
  const [windowHours, setWindowHours] = useState<number>(72);
  const [offsets, setOffsets] = useState<number[]>([0]);
  const [linkedOnly, setLinkedOnly] = useState(tab === 'india' && !focus);   // India: stories matched to an NSE symbol (an index is rarely tagged)
  const [search, setSearch] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState('');

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 15_000);
    return () => clearInterval(timer);
  }, []);

  const pages = useQueries({queries: offsets.map((offset) => newsQuery({windowHours, offset, limit: NEWS_PAGE_SIZE}))});
  const closed = layoutPhase(useShellSession()) === 'closed';
  const ai = useOpsBoard(selectAi);
  const bodies = pages.map((p) => p.data as NewsPageBody | undefined);
  // T-1082: with the owner's demo switch on, no story carries its AI summary (nor its chip), and the feed tile says nothing about AI
  const aiHidden = useAiHidden();
  const fed = mapFeed(bodies, {region: tab === 'india' ? 'IN' : 'WORLD', linkedOnly, search}, now);
  const mapped = aiHidden ? withoutAiSummaries(fed) as typeof fed : fed;
  // T-2507: /news?symbol=X (the one story matcher, lib/story-match), an index also by its name ("NIFTY 50")
  const aliases = INDICES.filter((i) => i.symbol === focus).map((i) => i.label);
  const feed = focus ? {...mapped, stories: storiesOn(mapped.stories, focus, aliases) as StoryView[]} : mapped;
  if (focus) feed.matching = feed.stories.length;
  // T-1296: a slow AI status read is 'AI busy' with the age of the last good read, never 'AI is off'
  const aiState = useAiStatus(ai.data);
  const aiOff = !aiHidden && aiState.kind === 'off';
  const aiBusy = !aiHidden && aiState.kind === 'busy' ? aiState.text : '';
  const first = pages[0];
  const loadingMore = pages.some((p) => p.isFetching);

  const refresh = async () => {
    setRefreshing(true); setRefreshError('');
    try {
      await getMarketNews({windowHours, offset: 0, limit: NEWS_PAGE_SIZE, refresh: true});   // asks the server to re-read its feeds
      await client.invalidateQueries({queryKey: QUERY_KEYS.news({}).slice(0, 1)});
    } catch (error) {
      setRefreshError(error instanceof Error ? error.message : 'Refresh failed');
    } finally {
      setRefreshing(false);
    }
  };

  // your own symbols, from reads other pages already make (one React Query key each)
  const kitePositions = useQuery(kitePositionsQuery());
  const holdingsRead = useQuery({queryKey: QUERY_KEYS.portfolioKiteHoldings, queryFn: () => getKiteHoldingsResult(), staleTime: 60_000, refetchOnWindowFocus: false});
  const watchRead = useQuery({queryKey: QUERY_KEYS.outsideWatchlist(), queryFn: () => fetchWatchlist(fetch), staleTime: 30_000, retry: false, refetchOnWindowFocus: false});
  const ideasRead = useDataset('deskIdeas');
  const holdingRows = holdingsRead.data?.ok ? holdingsRead.data.rows : [];
  const reads = [['positions (Kite)', kitePositions.isError, kitePositions.isPending], ['holdings (Kite)', holdingsRead.isError || holdingsRead.data?.ok === false, holdingsRead.isPending],
    ['watchlist', watchRead.isError, watchRead.isPending], ['ideas', ideasRead.isError, ideasRead.isPending]] as const;
  const unread = reads.filter(([, bad]) => bad).map(([name]) => name);
  const mineState = reads.every(([, bad, pending]) => bad || pending) && reads.some(([, , pending]) => pending) ? 'loading' as const
    : unread.length === reads.length ? 'none' as const : 'ok' as const;
  const mine = {positions: positionSymbols(kitePositions.data), holdings: holdingSymbols(holdingRows),
    watchlist: watchlistSymbols(watchRead.data), ideas: ideaSymbols(ideasRead.data)};
  const heldMoves = movesBySymbol(holdingRows, null);
  const need = symbolsNeedingPrice(groupBySymbol(feed.stories, mine), heldMoves);
  const priceRead = useHoldings(need, need.length > 0, false);   // one batched read of your stocks in the news, never one per story
  const view = groupBySymbol(feed.stories, {...mine, moves: movesBySymbol(holdingRows, priceRead.data)});

  const kpis = newsKpis(bodies, {stories: feed.stories, view, mineState, aiOff, aiBusy, failed: first.isError, now, closed});
  const feedKpi = kpis.find((k) => k.id === 'feed');
  if (feedKpi) {
    (feedKpi as {detail?: ReactNode}).detail = <div data-testid="news-feed-state" data-ai={aiState.kind}>
      <p className={own.text}>{feed.status}</p>
      {feedKpi.outlets !== null && feedKpi.outlets !== undefined ? <p className={own.text}>{feedKpi.outlets} outlets answered the last read.</p> : null}
      {aiOff ? <p className={own.text}>AI is off: start it on System. These are the stored headlines; nothing new is summarised until AI starts.</p> : null}
      {aiBusy ? <p className={own.text}>{aiBusy}: AI is running and busy answering, so its status read was slow. Stories keep coming in; trading never waits on it.</p> : null}
      {feed.errors.length ? <><p className={own.text}>{feed.errors.length} source{feed.errors.length === 1 ? '' : 's'} failed in the last read:</p>
        <ul data-testid="news-failed-sources">{feed.errors.map((e, i) => <li key={`${e.source}-${i}`} data-failed-source={e.source}><strong>{e.source}</strong>: <span title={plain(e.error).title}>{plainText(e.error)}</span>{e.at ? <> · <span>{istDateTime(e.at)} IST</span></> : null}</li>)}</ul></> : <p className={own.text}>No source failed.</p>}
    </div>;
  }

  const plans = newsCardPlan(view, {status: first.isError ? 'error' : first.isPending ? 'loading' : 'ok',
    error: first.error instanceof Error ? first.error.message : '', loaded: feed.loaded, matching: feed.matching,
    refreshing: feed.refreshing, noSources: feed.noSources, mineState, unread});
  const busy = refreshing || feed.refreshing;
  const toolbar = <NewsToolbar windowHours={windowHours} onWindow={(h) => { setWindowHours(h); setOffsets([0]); }} search={search} onSearch={setSearch}
    linkedOnly={linkedOnly} onLinked={setLinkedOnly} count={first.isSuccess ? `${feed.matching} shown · ${feed.loaded} of ${feed.total} loaded` : 'Reading the news feed…'}
    onRefresh={refresh} refreshing={busy} refreshDisabled={first.isPending || busy}
    onMore={() => setOffsets((list) => (list.includes(feed.nextOffset) ? list : [...list, feed.nextOffset]))}
    moreLabel={loadingMore ? 'Loading…' : feed.hasMore ? 'Load more' : 'All loaded'} moreDisabled={loadingMore || !feed.hasMore} error={refreshError}
    focus={focus} allHref={tab === 'world' ? '/news?tab=world' : '/news'} />;
  const failedRead = (id: string, what: string, read: {data?: unknown; dataUpdatedAt: number; refetch: () => unknown}, hasData = Boolean(read.data)): NewsReadFailure =>
    ({id, what, at: read.dataUpdatedAt, hasData, retry: () => read.refetch()});
  const feedFailures = pages.flatMap((read, index) => read.isError ? [failedRead(`feed:${index}`, 'news stories', read)] : []);
  const personalFailures = [
    ...(kitePositions.isError ? [failedRead('positions', 'your positions', kitePositions)] : []),
    ...(holdingsRead.isError || holdingsRead.data?.ok === false ? [failedRead('holdings', 'your holdings', holdingsRead, Boolean(holdingsRead.data?.ok))] : []),
    ...(watchRead.isError ? [failedRead('watchlist', 'your watchlist', watchRead)] : []),
    ...(ideasRead.isError ? [failedRead('ideas', 'your saved ideas', ideasRead)] : []),
  ];
  const failuresFor = (plan: CardPlan) => [
    ...feedFailures,
    ...personalFailures.filter(failure => plan.id === 'yours' || plan.id === 'other'
      || (plan.id === 'mine' && ['positions', 'holdings'].includes(failure.id))
      || (plan.id === 'watch' && ['watchlist', 'ideas'].includes(failure.id))),
    ...(priceRead.isError && plan.rows?.some(row => need.includes(row.symbol)) ? [failedRead('prices', 'stock prices', priceRead)] : []),
  ];
  const label = tab === 'india' ? 'News · India' : 'News · World';
  return (
    <main className={own.screen} data-page="news" data-tab={tab}>
      <h1 className="ui-sr">{label}</h1>
      <PageLayout label={label} kpis={kpis} top={toolbar} fill cards={plans.map((p) => toCard(p, now, failuresFor(p)))} />
    </main>
  );
}
