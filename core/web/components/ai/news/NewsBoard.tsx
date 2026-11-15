'use client';
// T-1223 / T-1403 P7 / T-2448 / T-2490 (owner 30 Oct 2026: "look at the screen and understand what has to be done ...
// club them, show similar details in the same places"), T-2507 (design 8.2): News › India and News › World on the
// one-layout template.
//   KPI strip   one tile per card, then freshness (./news-screens newsKpis): your trades and holdings, today's ideas,
//               market-wide, newest, feed.
//   toolbar     one slim row over the cards (window, search, NSE-linked, the count, Refresh, Load more); no tall card. With
//               ?symbol= (the link other pages give) only that symbol's stories, with "Show all".
//   cards       one ROW PER SYMBOL (symbol, move today, why it touches you, story count, newest headline, time IST):
//               Your trades and holdings (act) · Today's ideas (watch) · Market-wide (stories naming no stock) ·
//               Other stocks. A row opens the drawer with every story in full.
//   drawer      a symbol: move, why, quick view, every story; a story: headline, source, when it was captured, the source's
//               own text or a plain note that only the headline was captured, its briefing (T-3109: ./StoryBriefing, checked
//               AI summary, earlier stories, price since the first report, what it touches), India context, every outlet's
//               report with its link (T-3099).
// Index prices live in the market strip and the AI library figures on the AI page, so neither is repeated here.
// Container only: useNews pages (GET /api/news), the reads of your positions / holdings / ideas other pages
// already make (one React Query key each), and one batched price read of your stocks in the news.
import {useEffect, useState, type ReactNode} from 'react';
import {useQueries, useQuery, useQueryClient} from '@tanstack/react-query';
import {PageLayout, useDrawer, type GridCard} from '@/components/ui';
import {getMarketNews} from '@/lib/api-client';
import {istDateTime, istDateTimeLong} from '@/lib/ist-format';
import {safeHttpUrl} from '@/lib/safe-url';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import AskAbout from '@/components/ask/AskAbout';
import {newsQuery} from '@/hooks/useNews';
import type {NewsPageBody} from '@/hooks/useNews';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import type {OpsBoard} from '@/hooks/useOpsBoard';
import {useHoldings} from '@/hooks/useHoldings';
import {useMarketIndices} from '@/hooks/useMarketIndices';
import {QUERY_KEYS} from '@/hooks/query-core';
import {useShellSession} from '@/lib/shell-session';
import {layoutPhase} from '@/lib/poll-cadence';
import {plain, plainText} from '@/lib/plain-words';
import {ContractLink} from '@/components/chart/quick-view-context';
import {useAiStatus} from '../useAiStatus';
import {ACCEPTED_LAG, countLine, FIRST_OFFSETS, FIRST_PAGE_SIZE, mapFeed, pageLimit, rowTime, WINDOWS, type StoryView} from './model';
import {groupBySymbol, holdingLines, holdingsAbout, HOLDINGS_NEWS_HOURS, HOLDINGS_NEWS_LIMIT, movePct, moveFacts, MOVE_UNAVAILABLE, symbolsNeedingPrice, TIE_WORD, widelyReported, type HoldingsRead, type SymbolRow} from './priority';
import StoryBriefing from './StoryBriefing';
import {useNewsMine} from './useNewsMine';
import {newsCardPlan, newsKpis, ROWS_IN_CARD, type CardPlan} from './news-screens';
import {storiesOn} from '@/lib/story-match';
import {ALL_INDICES as INDICES} from '@/components/chart/quick-contract';   // T-3660: every recorded index
import own from './News.module.css';
import {useAiHidden, withoutAiSummaries} from '@/lib/ai-visibility';
import {filtersOn, MarkChips, NewsFilters, NO_FILTERS, StoryMarks, type FilterValues} from './NewsIntel';
import {newsState} from './intel';

const selectAi = (board: OpsBoard) => board.ai;
const placeOf = (story: StoryView) => (story.india ? 'India effect' : story.region === 'IN' ? 'India' : story.region);
const toneOf = (pct: number | null) => (pct === null ? 'info' : pct > 0 ? 'up' : pct < 0 ? 'down' : 'info');

/** A stock's move, coloured by direction with its sign (never colour alone), with the closed session it belongs to; "move
 *  n/a" only when unknown, with the reason on hover. */
export function Move({pct, session = '', reason = ''}: {pct: number | null; session?: string; reason?: string}) {
  const t = movePct(pct);
  return t ? <span className={`ui-tone ${own.move}`} data-tone={toneOf(pct)} data-testid="news-move" title={`${t} ${session ? `on ${session}, the last session` : 'today'}`}>{t}{session ? ` · ${session}` : ''}</span>
    : <span className={own.moveNa} data-testid="news-move" title={reason || MOVE_UNAVAILABLE}>move n/a</span>;
}

/** T-3099: the honest line when the feeds gave no text: what exists, and where the rest is. */
export const HEADLINE_ONLY_NOTE = 'Headline only · this feed sends no article text · open the original';

/** The full text of one story (the drawer). */
export function StoryFull({story, briefing = null}: {story: StoryView; briefing?: 'open' | 'on-demand' | null}) {
  return <section className={own.full} data-story-full={story.key}>
    <p className={own.fullHead}>{story.url ? <a href={story.url} target="_blank" rel="noopener noreferrer">{story.title}</a> : story.title}</p>
    <p className={own.meta}><span title={story.publishedTitle}>{story.published}</span> · {story.attribution} · {placeOf(story)}</p>
    {/* T-3611 step 8: published vs first seen, the official / reported mark, category, impact, tone, its event */}
    <StoryMarks times={story.times} marks={story.marks} />
    {story.symbols.length ? <p className={own.meta}>{story.symbols.map((sym) => <ContractLink key={sym} contract={{symbol: sym, exchange: 'NSE', kind: 'EQUITY'}} className="ui-chip"
      data-testid="news-symbol-chip" title={`${sym}: quick view (chart, price, levels)`}>{sym}</ContractLink>)}</p> : null}
    {story.summary ? <p className={own.text}><span className={own.label}>From the source:</span> {story.summary}</p>
      : <p className={own.note} data-testid="news-headline-only">{HEADLINE_ONLY_NOTE}</p>}
    {briefing ? <StoryBriefing id={story.id} open={briefing === 'open'} /> : null}
    {story.context.map((c) => <p key={c.key} className={own.text}><span className={own.label}>{c.label}</span> {c.text}</p>)}
    {story.reports.length > 1 ? <ul className={own.reports} data-testid="news-reports" aria-label="Every outlet's report of this story">
      {story.reports.map((r) => {
        const href = safeHttpUrl(r.url);   // T-3115: every outside link through the one rule (T-2498)
        return <li key={r.key} data-testid="news-report">
          <p className={own.text}>{href ? <a href={href} target="_blank" rel="noopener noreferrer">{r.title}</a> : r.title}</p>
          <p className={own.meta}><span>{r.publisher || 'Publisher unavailable'}</span> · <span>{r.published}</span></p>
          {r.summary && r.summary !== story.summary ? <p className={own.text}>{r.summary}</p> : null}
        </li>;
      })}
    </ul> : null}
    {story.reportCount > story.reports.length && story.reports.length ? <p className={own.note}>{story.reportCount - story.reports.length} more reports of this story are stored.</p> : null}
    <p className={own.meta}>{story.outlets}{story.url ? <> · <a href={story.url} target="_blank" rel="noopener noreferrer">Read the original</a></> : null}</p>
    {story.captured ? <p className={own.note} data-testid="news-captured">{story.firstReported ? `First reported ${story.firstReported}. ` : ''}{story.captured}</p> : null}
    <p className={own.note} data-testid="news-lag-note">{ACCEPTED_LAG}</p>
    {/* T-2458: ask about the story's first company (the one Ask panel, its facts and stored news) */}
    {story.symbols.length ? <p className={own.meta}><AskAbout symbol={story.symbols[0]} /></p> : null}
  </section>;
}

/** A symbol's drawer: its move, why it touches you, the quick view, every story about it. */
function SymbolDetail({row}: {row: SymbolRow}) {
  return <div className={own.detail} data-testid="news-symbol-detail" data-symbol={row.symbol}>
    <p className={own.facts}>
      {row.move.pct === null ? <span className={own.moveNa}>{row.move.reason || MOVE_UNAVAILABLE}</span> : <><Move pct={row.move.pct} session={row.move.session} />{row.move.session ? '' : ' today'}</>}
      <span>· {row.why}</span>
      <span>· {row.stories.length} {row.stories.length === 1 ? 'story' : 'stories'}</span>
      <ContractLink contract={{symbol: row.symbol, exchange: 'NSE', kind: 'EQUITY'}} className="ui-btn" title={`${row.symbol}: quick view (chart, price, levels)`}>Chart and price</ContractLink>
    </p>
    {row.note ? <p className={own.note} data-testid="news-no-story-detail">{row.note}</p> : null}
    {/* T-3109: the newest story's briefing at once; the others when they are opened (30 stories never ask for 30 briefings) */}
    {row.stories.map((s, i) => <StoryFull key={s.key} story={s} briefing={i === 0 ? 'open' : 'on-demand'} />)}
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
            <Move pct={row.move.pct} session={row.move.session} reason={row.move.reason} />
            {row.tie !== 'other' ? <span className="ui-chip" data-tone={row.tie === 'position' || row.tie === 'holding' ? 'act' : 'dec'}>{TIE_WORD[row.tie]}</span> : null}
            {row.india ? <span className="ui-chip" data-tone="info">India effect</span> : null}
            {top ? <MarkChips marks={top.marks} /> : null}
            <span className={own.count}>{row.stories.length > 1 ? `${row.stories.length} stories` : ''}</span>
            {top ? <time className={own.time} dateTime={row.newestAt || undefined} title={top.publishedTitle}>{rowTime(row.newestAt, now)}</time> : null}
          </span>
          <span className={own.line2} data-testid={top ? undefined : 'news-no-story'}>{top ? top.title : row.note}</span>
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
        onClick={() => drawer.open({id: `news:story:${s.key}`, title: s.outlet || 'Story', body: <StoryFull story={s} briefing="open" />})}>
        <span className={own.line2Strong}>{s.title}</span>
        <span className={own.line1}>
          <time className={own.timeLead} dateTime={s.publishedAt || undefined} title={s.publishedTitle}>{rowTime(s.publishedAt, now)}</time>
          <span className={own.src}>{s.outlet}</span>
          {s.outletCount > 1 ? <span className="ui-chip" data-tone={widelyReported(s) ? 'act' : 'info'} data-testid="news-outlets" title={s.outlets}>{s.outletCount} outlets</span> : null}
          <MarkChips marks={s.marks} />
        </span>
        {s.summary ? <span className={own.lede} data-testid="news-lede">{s.summary}</span> : null}
      </button>
    </li>)}
  </ul>;
}

/** T-3660 (owner 16 Nov 2026): the index filter, one link per recorded index (lib/indices.js, the one list): the
 *  stories on that index (/news?symbol=ROOT, matched also by its names). The picked one is marked current. */
export function IndexFilter({focus = ''}: {focus?: string}) {
  return <nav className={own.indexFilter} aria-label="Stories on one index" data-testid="news-index-filter">
    {(INDICES as ReadonlyArray<{symbol: string; label: string}>).map((i) => (
      <a key={i.symbol} className="ui-chip" href={`/news?symbol=${encodeURIComponent(i.symbol)}`} data-index={i.symbol}
        aria-current={focus === i.symbol ? 'page' : undefined}>{i.label}</a>))}
  </nav>;
}

/** The slim toolbar over the cards (owner: no tall "Find stories" card, no empty column under it). */
export function NewsToolbar({windowHours, onWindow, search, onSearch, linkedOnly, onLinked, count, onRefresh, refreshing, refreshDisabled, onMore, moreLabel, moreDisabled, error, focus = '', allHref = '/news'}: {
  windowHours: number; onWindow: (h: number) => void; search: string; onSearch: (s: string) => void; linkedOnly: boolean; onLinked: (v: boolean) => void;
  count: string; onRefresh: () => void; refreshing: boolean; refreshDisabled: boolean; onMore: () => void; moreLabel: string; moreDisabled: boolean; error: string;
  focus?: string; allHref?: string}) {
  return <div className={own.toolbar} role="search" aria-label="Find stories" data-testid="news-toolbar">
    {focus ? <span className="ui-chip" data-testid="news-focus">Only {focus} · <a href={allHref}>Show all</a></span> : null}
    <IndexFilter focus={focus} />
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

type HoldingsAnswer = {ok?: boolean; loggedIn?: boolean; source?: string; syncedAt?: string} | undefined;

/** T-3637 (owner 15 Nov 2026): holdings served from the last good copy (Kite logged out, or the server's snapshot) say so
 *  with their time; a fresh read needs the Kite login. Null for a fresh read or no holdings answer. */
export function holdingsAgeNote(data: HoldingsAnswer): string | null {
  if (!data?.ok || (data.loggedIn !== false && data.source !== 'snapshot')) return null;
  const at = data.syncedAt ? istDateTimeLong(data.syncedAt) : '';
  return `Your holdings ${at ? `as of ${at} IST` : 'from the last good read'}${data.loggedIn === false ? ' · Kite login needed for a fresh read' : ''}`;
}

export function toCard(plan: CardPlan, now: number, failures: NewsReadFailure[] = [], note: string | null = null): GridCard {
  const plain = plainNewsCard(plan, now);
  const card = note ? {...plain, body: <><p className="ui-small" data-testid="news-holdings-age">{note}</p>{plain.body}</>} : plain;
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
  const [offsets, setOffsets] = useState<number[]>([...FIRST_OFFSETS]);
  // T-3099: every story by default; this box used to start ticked on India, which hid every story naming no stock (the
  // Market-wide card held only index stories) and cut 48 stories to 27
  const [linkedOnly, setLinkedOnly] = useState(false);
  const [search, setSearch] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState('');
  const [filters, setFilters] = useState<FilterValues>(NO_FILTERS);

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 15_000);
    return () => clearInterval(timer);
  }, []);

  // T-3099: the server filters by tab, link and symbol, so each page is a page of what this screen shows
  const region = tab === 'india' ? 'IN' as const : 'WORLD' as const;
  const aliases = (INDICES as ReadonlyArray<{symbol: string; label: string}>).filter((i) => i.symbol === focus).map((i) => i.label);
  const about = focus ? [focus, ...aliases].join(',') : '';
  const marked = {category: filters.category, severity: filters.severity, officialOnly: filters.officialOnly,
    source: filters.source.trim(), sector: filters.sector.trim()};
  const pages = useQueries({queries: offsets.map((offset) => newsQuery({windowHours, offset, limit: pageLimit(offset), region, linkedOnly, about, ...marked}))});
  const shellPhase = layoutPhase(useShellSession());
  const closed = shellPhase === 'closed';
  const ai = useOpsBoard(selectAi);
  const bodies = pages.map((p) => p.data as NewsPageBody | undefined);
  // T-1082: with the owner's demo switch on, no story carries its AI summary (nor its chip), and the feed tile says nothing about AI
  const aiHidden = useAiHidden();
  const fed = mapFeed(bodies, {region: tab === 'india' ? 'IN' : 'WORLD', linkedOnly, search}, now);
  const mapped = aiHidden ? withoutAiSummaries(fed) as typeof fed : fed;
  // T-2507: /news?symbol=X (the one story matcher, lib/story-match), an index also by its name ("NIFTY 50")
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
      await getMarketNews({windowHours, offset: 0, limit: FIRST_PAGE_SIZE, region, linkedOnly, about, ...marked, refresh: true});   // asks the server to re-read its feeds
      await client.invalidateQueries({queryKey: QUERY_KEYS.news({}).slice(0, 1)});
    } catch (error) {
      setRefreshError(error instanceof Error ? error.message : 'Refresh failed');
    } finally {
      setRefreshing(false);
    }
  };

  // your own symbols, from reads other pages already make (one React Query key each)
  const {kitePositions, holdingsRead, ideasRead, holdingRows, mine} = useNewsMine();
  const reads =[['positions (Kite)', kitePositions.isError, kitePositions.isPending], ['holdings (Kite)', holdingsRead.isError || holdingsRead.data?.ok === false, holdingsRead.isPending], ['ideas', ideasRead.isError, ideasRead.isPending]] as const;
  const unread = reads.filter(([, bad]) => bad).map(([name]) => name);
  const mineState = reads.every(([, bad, pending]) => bad || pending) && reads.some(([, , pending]) => pending) ? 'loading' as const
    : unread.length === reads.length ? 'none' as const : 'ok' as const;
  // Owner, 7 Nov 2026: one read of every symbol you hold or trade, whatever pages of the feed are loaded; its key does not
  // depend on the read order, the render or the page's window. A viewer who is not the owner has no such symbols (T-1981:
  // those reads are refused), so nothing is asked. A search or ?symbol= narrows the page to its own stories.
  const heldAbout = focus || search.trim() ? '' : holdingsAbout(mine);
  const heldRead = useQuery({...newsQuery({windowHours: HOLDINGS_NEWS_HOURS, offset: 0, limit: HOLDINGS_NEWS_LIMIT, region: 'ALL', about: heldAbout}), enabled: Boolean(heldAbout)});
  const heldBody = heldRead.data as NewsPageBody | undefined;
  const heldFed = mapFeed([heldBody], {}, now);
  const heldStories = [...(aiHidden ? withoutAiSummaries(heldFed) as typeof heldFed : heldFed).stories, ...feed.stories];
  const held: HoldingsRead = heldBody ? (heldBody.page?.hasMore ? 'cut' : 'ok') : heldRead.isError ? 'failed' : 'loading';
  // the move: Kite's holdings, the batched price read and the shell's index read (no read of its own), labelled off-market
  const indexRead = useMarketIndices(0, true);
  const heldMoves = moveFacts({holdingRows}).moves;
  const needView = groupBySymbol(feed.stories, mine);
  const need = symbolsNeedingPrice(heldAbout ? {...needView, mine: holdingLines(heldStories, mine, held)} : needView, heldMoves);
  const priceRead = useHoldings(need, need.length > 0, false);   // one batched read of your stocks, never one per story
  const moved = {...mine, ...moveFacts({holdingRows, prices: priceRead.data, asked: need, priceFailed: priceRead.isError, indices: indexRead.data, offMarket: shellPhase !== 'session'})};
  const grouped = groupBySymbol(feed.stories, moved);
  const view = heldAbout ? {...grouped, mine: holdingLines(heldStories, moved, held)} : grouped;

  const kpis = newsKpis(bodies, {stories: feed.stories, view, mineState, aiOff, aiBusy, failed: first.isError, now, closed});
  const feedKpi = kpis.find((k) => k.id === 'feed');
  if (feedKpi) {
    (feedKpi as {detail?: ReactNode}).detail = <div data-testid="news-feed-state" data-ai={aiState.kind}>
      <p className={own.text}>{feed.status}</p>
      <p className={own.text} data-testid="news-lag-note">{ACCEPTED_LAG}</p>
      {feedKpi.outlets !== null && feedKpi.outlets !== undefined ? <p className={own.text}>{feedKpi.outlets} outlets answered the last read.</p> : null}
      {aiOff ? <p className={own.text}>AI off · stored headlines only, no new summaries · start it on System</p> : null}
      {aiBusy ? <p className={own.text}>{aiBusy}: AI busy · status read slow · stories still arrive</p> : null}
      {feed.errors.length ? <><p className={own.text}>{feed.errors.length} source{feed.errors.length === 1 ? '' : 's'} failed in the last read:</p>
        <ul data-testid="news-failed-sources">{feed.errors.map((e, i) => <li key={`${e.source}-${i}`} data-failed-source={e.source}><strong>{e.source}</strong>: <span title={plain(e.error).title}>{plainText(e.error)}</span>{e.at ? <> · <span>{istDateTime(e.at)} IST</span></> : null}</li>)}</ul></> : <p className={own.text}>No source failed.</p>}
      {feed.officialSources.length ? <><p className={own.text}>Official sources (exchange, regulators, central banks, statistics) and the news index:</p>
        <ul data-testid="news-official-sources">{feed.officialSources.map((s) => <li key={s.id} data-source-state={s.state}><strong>{s.name}</strong>: {s.line}{s.lastItemAt ? <> · newest item {istDateTime(s.lastItemAt)} IST</> : null}{s.lastOkAt ? <> · last answer {istDateTime(s.lastOkAt)} IST</> : null}{s.about ? <><br /><span data-source-about>{s.about}</span></> : null}{s.errors.length > 1 ? <> · {s.errors.length} recent failures (newest: {plainText(s.errors[0])})</> : null}</li>)}</ul></> : null}
    </div>;
  }

  const plans = newsCardPlan(view, {status: first.isError ? 'error' : first.isPending ? 'loading' : 'ok',
    error: first.error instanceof Error ? first.error.message : '', loaded: feed.loaded, matching: feed.matching,
    refreshing: feed.refreshing, noSources: feed.noSources, mineState, unread});
  const busy = refreshing || feed.refreshing;
  const toolbar = <NewsToolbar windowHours={windowHours} onWindow={(h) => { setWindowHours(h); setOffsets([...FIRST_OFFSETS]); }} search={search} onSearch={setSearch}
    linkedOnly={linkedOnly} onLinked={(v) => { setLinkedOnly(v); setOffsets([...FIRST_OFFSETS]); }} count={first.isSuccess ? countLine(feed) : 'Reading the news feed…'}
    onRefresh={refresh} refreshing={busy} refreshDisabled={first.isPending || busy}
    onMore={() => setOffsets((list) => (list.includes(feed.nextOffset) ? list : [...list, feed.nextOffset]))}
    moreLabel={loadingMore ? 'Loading…' : feed.hasMore ? 'Load more' : 'All loaded'} moreDisabled={loadingMore || !feed.hasMore} error={refreshError}
    focus={focus} allHref={tab === 'world' ? '/news?tab=world' : '/news'} />;
  const failedRead = (id: string, what: string, read: {data?: unknown; dataUpdatedAt: number; refetch: () => unknown}, hasData = Boolean(read.data)): NewsReadFailure =>
    ({id, what, at: read.dataUpdatedAt, hasData, retry: () => read.refetch()});
  const feedFailures = pages.flatMap((read, index) => read.isError ? [failedRead(`feed:${index}`, 'news stories', read)] : []);
  const holdingsNote = holdingsAgeNote(holdingsRead.data as HoldingsAnswer);
  const personalFailures = [
    ...(kitePositions.isError ? [failedRead('positions', 'your positions', kitePositions)] : []),
    ...(holdingsRead.isError || holdingsRead.data?.ok === false ? [failedRead('holdings', 'your holdings', holdingsRead, Boolean(holdingsRead.data?.ok))] : []),
    ...(ideasRead.isError ? [failedRead('ideas', 'your saved ideas', ideasRead)] : []),
  ];
  const failuresFor = (plan: CardPlan) => [
    ...feedFailures,
    ...personalFailures.filter(failure => plan.id === 'yours' || plan.id === 'other'
      || (plan.id === 'mine' && ['positions', 'holdings'].includes(failure.id))
      || (plan.id === 'watch' && failure.id === 'ideas')),
    ...(priceRead.isError && plan.rows?.some(row => need.includes(row.symbol)) ? [failedRead('prices', 'stock prices', priceRead)] : []),
    ...(heldRead.isError && plan.id === 'mine' ? [failedRead('held-news', 'the stories on your stocks', heldRead)] : []),
  ];
  // T-3611 step 8: the one news state (no news found / available, source unavailable, stale, labels pending)
  const firstBody = bodies[0] as (NewsPageBody & {freshness?: {status?: string; source?: string; reason?: string; asOf?: string}}) | undefined;
  const state = newsState({error: first.isError ? (first.error instanceof Error ? first.error.message : 'read failed') : '',
    total: Number(firstBody?.total || 0), matching: feed.matching, items: bodies.flatMap((b) => (b?.items || []) as Array<{marks?: unknown}>),
    freshness: firstBody?.freshness || null, filtersOn: filtersOn(filters) || Boolean(search.trim()) || Boolean(focus)});
  const filterRow = <NewsFilters value={filters} onChange={(v) => { setFilters(v); setOffsets([...FIRST_OFFSETS]); }}
    state={first.isPending ? {id: 'ok', text: ''} : state} />;
  const top = <>{toolbar}{filterRow}</>;
  const label = tab === 'india' ? 'News · India' : 'News · World';
  return (
    <main className={own.screen} data-page="news" data-tab={tab}>
      <h1 className="ui-sr">{label}</h1>
      <PageLayout label={label} kpis={kpis} top={top} fill cards={plans.map((p) => toCard(p, now, failuresFor(p), ['yours', 'other', 'mine'].includes(p.id) ? holdingsNote : null))} />
    </main>
  );
}
