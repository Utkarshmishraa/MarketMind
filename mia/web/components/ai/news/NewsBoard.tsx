'use client';
// T-1223 (owner 22 Oct): News, the base for AI over stored news (RAG). T-1403 P7 (T-1394 section 6.6): News › India and
// News › World on the one-layout template (what the AI knows is the Knowledge tab, components/ai/AiScreens). Container
// only: useNews pages (GET /api/news) and the board's AI slice (useOpsBoard) -> ./model (stories) + ./news-screens (KPIs)
// -> PageLayout. One story per card, newest first, the two newest India-effect stories pinned first; the window, search,
// NSE-linked filter, refresh and Load more sit in the first card ("Find stories"). While AI is off the stored headlines
// still show and the Feed KPI says so. Feed errors are in the Feed KPI's drawer; knowledge counts are on Knowledge.
import {useState, type ReactNode} from 'react';
import {useQueries, useQueryClient} from '@tanstack/react-query';
import {Chip, PageLayout, type GridCard} from '@/components/ui';
import {getMarketNews} from '@/lib/api-client';
import {istDateTime} from '@/lib/ist-format';
import {newsQuery} from '@/hooks/useNews';
import type {NewsPageBody} from '@/hooks/useNews';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import type {OpsBoard} from '@/hooks/useOpsBoard';
import {QUERY_KEYS} from '@/hooks/query-core';
import {mapFeed, NEWS_PAGE_SIZE, WINDOWS} from './model';
import type {StoryView} from './model';
import {newsKpis} from './news-screens';
import styles from '../AiBoard.module.css';
import own from './News.module.css';

const selectAi = (board: OpsBoard) => board.ai;

function storyCard(story: StoryView, pinned: boolean): GridCard {
  const headline: ReactNode = story.url
    ? <a className={styles.storyLink} href={story.url} target="_blank" rel="noopener noreferrer">{story.title}</a> : story.title;
  const tag = story.tickers || (story.india ? 'India effect' : story.region === 'IN' ? 'India' : story.region);
  const full = <div className={styles.story}>
    <p className={styles.storyMeta}>{story.outlets}</p>
    <p className={own.text}>{story.summary}</p>
    {story.context.map((c) => <p key={c.key} className={own.text}><strong>{c.label}</strong> {c.text}</p>)}
    {story.url ? <a className={styles.sourceLink} href={story.url} target="_blank" rel="noopener noreferrer">Read original source</a> : null}
  </div>;
  return {
    id: `story-${story.key}`, title: `${tag} · ${story.attribution}`,
    chip: pinned ? <Chip tone="dec">Pinned</Chip> : story.india ? <Chip tone="info">India effect</Chip> : null,
    body: <div data-testid="news-story" data-region={story.region}>
      <p className={own.headline}>{headline}</p>
      <p className={styles.storyMeta}><time title={story.publishedTitle} dateTime={story.publishedAt || undefined}>{story.published}</time></p>
    </div>,
    full, detail: <><p className={own.headline}>{headline}</p>{full}<p className={styles.storyMeta}>{story.published}</p></>,
  };
}

export default function NewsBoard({tab = 'india'}: {tab?: 'india' | 'world'}) {
  const client = useQueryClient();
  const [windowHours, setWindowHours] = useState<number>(72);
  const [offsets, setOffsets] = useState<number[]>([0]);
  const [linkedOnly, setLinkedOnly] = useState(tab === 'india');   // the old default: India stories matched to an NSE symbol
  const [search, setSearch] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState('');

  const pages = useQueries({queries: offsets.map((offset) => newsQuery({windowHours, offset, limit: NEWS_PAGE_SIZE}))});
  const ai = useOpsBoard(selectAi);
  const bodies = pages.map((p) => p.data as NewsPageBody | undefined);
  const feed = mapFeed(bodies, {region: tab === 'india' ? 'IN' : 'WORLD', linkedOnly, search});
  const aiOff = ai.data ? ai.data.state !== 'OK' : false;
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

  const kpis = newsKpis(bodies, {tab, aiOff, failed: first.isError});
  const feedKpi = kpis.find((k) => k.id === 'feed');
  if (feedKpi) {
    (feedKpi as {detail?: ReactNode}).detail = <div data-testid="news-feed-state" data-ai={aiOff ? 'off' : ai.data ? 'on' : 'unknown'}>
      <p className={own.text}>{feed.status}</p>
      {aiOff ? <p className={own.text}>AI is off (on demand; trading never waits on it). These are the stored headlines; nothing new is analysed until AI starts.</p> : null}
      {feed.errors.length ? <><p className={own.text}>{feed.errors.length} source{feed.errors.length === 1 ? '' : 's'} failed in the last read:</p>
        <ul data-testid="news-failed-sources">{feed.errors.map((e, i) => <li key={`${e.source}-${i}`} data-failed-source={e.source}><strong>{e.source}</strong>: {e.error}{e.at ? <> · <span>{istDateTime(e.at)}</span></> : null}</li>)}</ul></> : <p className={own.text}>No source failed.</p>}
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

  const stories = [...feed.pinned.map((s) => storyCard(s, true)), ...feed.stories.map((s) => storyCard(s, false))];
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
