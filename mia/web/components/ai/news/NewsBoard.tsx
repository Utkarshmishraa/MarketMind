'use client';
// T-1223 (owner 22 Oct): News, the base for AI over stored news (RAG). T-1403 P7 (T-1394 section 6.6): News › India and
// News › World on the one-layout template (what the AI knows is the Knowledge tab, components/ai/AiScreens). Container
// only: useNews pages (GET /api/news) and the board's AI slice (useOpsBoard) -> ./model (stories) + ./news-screens (KPIs)
// -> PageLayout. One story per card, newest first, the two newest India-effect stories pinned first; the window, search,
// NSE-linked filter, refresh and Load more sit in the first card ("Find stories"). While AI is off the stored headlines
// still show and the Feed KPI says so. Feed errors are in the Feed KPI's drawer; knowledge counts are on Knowledge.
import {useEffect, useLayoutEffect, useRef, useState, type ReactNode} from 'react';
import {useQueries, useQueryClient} from '@tanstack/react-query';
import {Chip, PageLayout, useDrawer, type GridCard} from '@/components/ui';
import {getMarketNews} from '@/lib/api-client';
import {istDateTime} from '@/lib/ist-format';
import {newsQuery} from '@/hooks/useNews';
import type {NewsPageBody} from '@/hooks/useNews';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import type {OpsBoard} from '@/hooks/useOpsBoard';
import {QUERY_KEYS} from '@/hooks/query-core';
import {useShellSession} from '@/lib/shell-session';
import {layoutPhase} from '@/lib/poll-cadence';
import {mapFeed, NEWS_PAGE_SIZE, WINDOWS} from './model';
import type {StoryView} from './model';
import {newsKpis} from './news-screens';
import {useAiStatus} from '../useAiStatus';
import styles from '../AiBoard.module.css';
import own from './News.module.css';
import {plain, plainText} from '@/lib/plain-words';
import {ContractLink} from '@/components/chart/quick-view-context';

const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect;

const selectAi = (board: OpsBoard) => board.ai;

const ROW_PX = 62;      // one story row: headline on up to 2 lines + one meta line (own.storyRow)
const PER_CARD = 8;     // stories a card lists (the rest of the window goes to the next card; a card shows as many as fit)

/** the story's place (drawer): India effect, India or its region; its stocks are chips, never a text prefix (T-1485) */
const placeOf = (story: StoryView) => (story.india ? 'India effect' : story.region === 'IN' ? 'India' : story.region);

/** T-1475 / T-1485: one chip per matched NSE symbol, each opens the Contract quick view. */
function SymbolChips({story}: {story: StoryView}) {
  return story.symbols.length ? <span className={own.rowSyms}>{story.symbols.map((sym) => <ContractLink key={sym} contract={{symbol: sym, exchange: 'NSE', kind: 'EQUITY'}} className="ui-chip" data-testid="news-symbol-chip"
    title={`${sym}: quick view (chart, price, levels)`}>{sym}</ContractLink>)}</span> : null;
}

/** The full text of one story (the drawer): headline, outlets, summary, India context, original link, time. */
function StoryFull({story}: {story: StoryView}) {
  const headline: ReactNode = story.url
    ? <a className={styles.storyLink} href={story.url} target="_blank" rel="noopener noreferrer">{story.title}</a> : story.title;
  return <section className={styles.story} data-story-full={story.key}>
    <p className={own.headline}>{headline}</p>
    <p className={styles.storyMeta}>{story.published} · {story.attribution} · {placeOf(story)}</p>
    {story.symbols.length ? <p className={styles.storyMeta}><SymbolChips story={story} /></p> : null}
    <p className={styles.storyMeta}>{story.outlets}</p>
    <p className={own.text}>{story.summary}</p>
    {story.context.map((c) => <p key={c.key} className={own.text}><strong>{c.label}</strong> {c.text}</p>)}
    {story.url ? <a className={styles.sourceLink} href={story.url} target="_blank" rel="noopener noreferrer">Read original source</a> : null}
  </section>;
}

/**
 * Compact story rows (owner 23 Oct: "story cards are far too big and show only half the info"): headline on up to two
 * lines, source and time on one line, a symbol chip. A card lists as many rows as fit its body; no inner scroll: the rest
 * is one "+n more" line that opens the card's drawer, which holds every story in full.
 */
export function StoryList({id, title, stories, detail}: {id: string; title: string; stories: Array<{story: StoryView; pinned: boolean}>; detail: ReactNode}) {
  const ref = useRef<HTMLDivElement>(null);
  const drawer = useDrawer();
  const [fit, setFit] = useState(stories.length);
  useIsoLayoutEffect(() => {
    const body = ref.current?.parentElement;
    if (!body) return undefined;
    const read = () => {
      const avail = body.clientHeight - 10;
      const all = Math.floor(avail / ROW_PX);
      setFit(all >= stories.length ? stories.length : Math.max(1, Math.floor((avail - 24) / ROW_PX)));
    };
    read();
    const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(read) : null;
    ro?.observe(body);
    return () => ro?.disconnect();
  }, [stories.length]);
  const shown = stories.slice(0, fit);
  const open = () => drawer.open({id: `card:${id}`, title, body: detail});
  return <div ref={ref} className={own.storyList} data-testid="news-story-list" data-shown={shown.length} data-total={stories.length}>
    {shown.map(({story, pinned}) => (
      <article key={story.key} className={own.storyRow} data-testid="news-story" data-region={story.region}>
        <p className={own.rowHead}>
          {story.url ? <a className={styles.storyLink} href={story.url} target="_blank" rel="noopener noreferrer" title={story.title}>{story.title}</a> : story.title}
        </p>
        {/* T-1485 (design review 23 Oct): headline first, then time and outlet, then the stock chips; no tag text as the title */}
        <p className={own.rowMeta} data-testid="news-story-meta">
          <time className={own.rowTime} title={story.publishedTitle} dateTime={story.publishedAt || undefined}>{story.published}</time>
          <span className={own.rowSrc} title={story.attribution}>{story.outlet}</span>
          {/* a pinned row sits in the card titled Pinned, so it carries no chip of its own: its date keeps the room */}
          {!pinned && story.india ? <span className="ui-chip" data-tone="info">India effect</span> : null}
          <SymbolChips story={story} />
        </p>
      </article>
    ))}
    {shown.length < stories.length
      ? <button type="button" className={`ui-btn ${own.rowMore}`} data-testid="news-more" onClick={open}>+{stories.length - shown.length} more · open all</button> : null}
  </div>;
}

/** Cards of compact rows: the pinned stories first, then the rest in chunks of PER_CARD. */
function storyCards(pinned: StoryView[], rest: StoryView[]): GridCard[] {
  const make = (id: string, title: string, list: Array<{story: StoryView; pinned: boolean}>): GridCard => {
    const detail = <>{list.map(({story}) => <StoryFull key={story.key} story={story} />)}</>;
    return {id, title, h: 2, body: <StoryList id={id} title={title} stories={list} detail={detail} />, detail};
  };
  const cards: GridCard[] = [];
  if (pinned.length) cards.push(make('stories-pinned', `Pinned · ${pinned.length}`, pinned.map((story) => ({story, pinned: true}))));
  for (let i = 0; i < rest.length; i += PER_CARD) {
    const chunk = rest.slice(i, i + PER_CARD);
    cards.push(make(`stories-${i / PER_CARD + 1}`, `Stories ${i + 1}–${i + chunk.length}`, chunk.map((story) => ({story, pinned: false}))));
  }
  return cards;
}

export default function NewsBoard({tab = 'india'}: {tab?: 'india' | 'world'}) {
  const client = useQueryClient();
  const [now, setNow] = useState(() => Date.now());
  const [windowHours, setWindowHours] = useState<number>(72);
  const [offsets, setOffsets] = useState<number[]>([0]);
  const [linkedOnly, setLinkedOnly] = useState(tab === 'india');   // the old default: India stories matched to an NSE symbol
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
  const feed = mapFeed(bodies, {region: tab === 'india' ? 'IN' : 'WORLD', linkedOnly, search});
  // T-1296: a slow AI status read is 'AI busy' with the age of the last good read, never 'AI is off'
  const aiState = useAiStatus(ai.data);
  const aiOff = aiState.kind === 'off';
  const aiBusy = aiState.kind === 'busy' ? aiState.text : '';
  const first = pages[0];
  const loadingMore = pages.some((p) => p.isFetching);

  const chooseWindow = (hours: number) => { setWindowHours(hours); setOffsets([0]); };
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

  const kpis = newsKpis(bodies, {tab, aiOff, aiBusy, failed: first.isError, now, closed});
  const feedKpi = kpis.find((k) => k.id === 'feed');
  if (feedKpi) {
    if (aiOff) feedKpi.change = 'AI is off: start it on System';
    (feedKpi as {detail?: ReactNode}).detail = <div data-testid="news-feed-state" data-ai={aiState.kind}>
      <p className={own.text}>{feed.status}</p>
      {aiOff ? <p className={own.text}>AI is off: start it on System. These are the stored headlines; nothing new is analysed until AI starts.</p> : null}
      {aiBusy ? <p className={own.text}>{aiBusy}: AI is running and busy answering, so its status read was slow. Stories keep coming in; trading never waits on it.</p> : null}
      {feed.errors.length ? <><p className={own.text}>{feed.errors.length} source{feed.errors.length === 1 ? '' : 's'} failed in the last read:</p>
        <ul data-testid="news-failed-sources">{feed.errors.map((e, i) => <li key={`${e.source}-${i}`} data-failed-source={e.source}><strong>{e.source}</strong>: <span title={plain(e.error).title}>{plainText(e.error)}</span>{e.at ? <> · <span>{istDateTime(e.at)}</span></> : null}</li>)}</ul></> : <p className={own.text}>No source failed.</p>}
    </div>;
  }

  const find: GridCard = {id: 'find', title: 'Find stories', body: <div className={own.find}>
    <label>Window <select value={windowHours} onChange={(e) => chooseWindow(Number(e.target.value))} aria-label="Publication window">
      {WINDOWS.map((w) => <option key={w.hours} value={w.hours}>{w.label}</option>)}
    </select></label>
    <label>Search <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Oil, rates, NIFTY…" aria-label="Search headlines" /></label>
    <label className={own.check}><input type="checkbox" checked={linkedOnly} onChange={(e) => setLinkedOnly(e.target.checked)} /> NSE-linked stories</label>
    <span role="status" className={own.text}>{feed.matching} matching · {feed.loaded} loaded · {feed.total} source records</span>
    <span className={own.actions}>
      <button type="button" className={styles.copy} disabled={first.isPending || refreshing || feed.refreshing} onClick={refresh}>
        {refreshing || feed.refreshing ? 'Refreshing feed…' : 'Refresh news'}</button>
      <button type="button" className={styles.copy} disabled={loadingMore || !feed.hasMore}
        onClick={() => setOffsets((list) => (list.includes(feed.nextOffset) ? list : [...list, feed.nextOffset]))}>
        {loadingMore ? 'Loading…' : feed.hasMore ? 'Load more stories' : 'End of available records'}</button>
    </span>
    {refreshError ? <p role="alert" className={own.text}>Refresh failed: {refreshError}</p> : null}
  </div>, h: 2};

  const stories = storyCards(feed.pinned, feed.stories);
  const empty: GridCard[] = first.isError ? [{id: 'none', title: 'Market news', state: 'na', reason: first.error instanceof Error ? first.error.message : 'Could not load market news'}]
    : first.isSuccess && !feed.loaded ? [{id: 'none', title: feed.refreshing ? 'Checking the news feed' : 'No stories', body: <p className="ui-state">
      {feed.refreshing ? 'News sources are being refreshed in the background. This page updates when the fetch completes.' : feed.noSources}</p>}]
      : first.isSuccess && !feed.matching ? [{id: 'none', title: 'No stories match', body: <p className="ui-state">No stories match these filters. Widen the window or clear the search.</p>}] : [];
  const label = tab === 'india' ? 'News · India' : 'News · World';
  return (
    <main className={own.screen} data-page="news" data-tab={tab}>
      <h1 className="ui-sr">{label}</h1>
      <PageLayout label={label} kpis={kpis} cards={first.isPending ? [] : [find, ...stories, ...empty]} />
    </main>
  );
}
