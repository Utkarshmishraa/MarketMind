'use client';
// T-1223 (owner 22 Oct): News under AI at /ai/news, the base for AI over stored news (RAG). Container only: useNews
// pages (GET /api/news) and the board's AI slice (useOpsBoard) -> ./model -> components/ui. While AI is off the
// stored headlines still show, labelled STALE, and the Knowledge (RAG) card says UNAVAILABLE.
import {useMemo, useState} from 'react';
import {useQueries, useQueryClient} from '@tanstack/react-query';
import {Card, EmptyState, ErrorState, IconButton, Loading, PageGrid, PageHeader, Section, StatusChip} from '@/components/ui';
import {getMarketNews} from '@/lib/api-client';
import {newsQuery} from '@/hooks/useNews';
import type {NewsPageBody} from '@/hooks/useNews';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import type {OpsBoard} from '@/hooks/useOpsBoard';
import {QUERY_KEYS} from '@/hooks/query-core';
import AiTabs from '../AiTabs';
import {KnowledgeCard} from '../AiBoardParts';
import {mapKnowledge} from '../model';
import {mapFeed, NEWS_PAGE_SIZE, WINDOWS} from './model';
import type {StoryView} from './model';
import styles from '../AiBoard.module.css';

const selectAi = (board: OpsBoard) => board.ai;

function StoryCard({story, pinned = false}: {story: StoryView; pinned?: boolean}) {
  const headline = story.url ? <a className={styles.storyLink} href={story.url} target="_blank" rel="noopener noreferrer">{story.title}</a> : story.title;
  const title = <span className={styles.storyHeading}>
    {story.tickers ? <span className={styles.storyMeta} aria-label="Ticker name matches">{story.tickers}</span> : null}
    {story.tickers ? <span aria-hidden="true">{' · '}</span> : null}
    <span>{headline}</span>
  </span>;
  return (
    <Card title={title} meta={<><strong title={story.attribution}>{story.attribution}</strong> · {story.region}{pinned ? ' · Pinned' : ''}</>}
      footer={<time title={story.publishedTitle} dateTime={story.publishedAt || undefined}>{story.published}</time>}>
      <div className={styles.story} data-testid="news-story">
        <p className={styles.storyMeta}>{story.outlets}</p>
        <details>
          <summary>Summary & India context</summary>
          <p>{story.summary}</p>
          {story.context.map((c) => <p key={c.key}><strong>{c.label}</strong> {c.text}</p>)}
          {story.url ? <a className={styles.sourceLink} href={story.url} target="_blank" rel="noopener noreferrer">Read original source</a> : null}
        </details>
      </div>
    </Card>
  );
}

export default function NewsBoard() {
  const client = useQueryClient();
  const [windowHours, setWindowHours] = useState<number>(72);
  const [offsets, setOffsets] = useState<number[]>([0]);
  const [region, setRegion] = useState('IN');
  const [linkedOnly, setLinkedOnly] = useState(true);
  const [search, setSearch] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState('');

  const pages = useQueries({queries: offsets.map((offset) => newsQuery({windowHours, offset, limit: NEWS_PAGE_SIZE}))});
  const ai = useOpsBoard(selectAi);
  const bodies = pages.map((p) => p.data as NewsPageBody | undefined);
  const feed = mapFeed(bodies, {region, linkedOnly, search});   // a few hundred stories at most: cheap per render
  const knowledge = useMemo(() => mapKnowledge(ai.data), [ai.data]);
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

  const feedState = aiOff
    ? <StatusChip state="STALE" label="Stored headlines" detail="AI is off: not analysed" />
    : feed.refreshing ? <StatusChip state="DELAYED" label="Refreshing" /> : null;

  return (
    <main className={`container ${styles.page} ${styles.newsPage}`} data-page="ai-news">
      <PageHeader title="News" meta="India & global · India effects are context, not trade calls"
        purpose="Headlines that may move the market, kept with the AI so its answers can search them. Read the newest first; tags show which stocks or sectors a story touches."
        status={<AiTabs current="/ai/news" />}
        actions={<IconButton icon="refresh" label={refreshing || feed.refreshing ? 'Refreshing feed…' : 'Refresh news'}
          busy={refreshing || feed.refreshing} disabled={first.isPending} onClick={refresh} />} />

      <div className={styles.filters}>
        <label>Publication window <select value={windowHours} onChange={(e) => chooseWindow(Number(e.target.value))}>
          {WINDOWS.map((w) => <option key={w.hours} value={w.hours}>{w.label}</option>)}
        </select></label>
        <label>Search headlines <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Oil, rates, NIFTY…" /></label>
        <label>Region <select value={region} onChange={(e) => { setRegion(e.target.value); if (e.target.value !== 'IN') setLinkedOnly(false); }}>
          {feed.regions.map((r) => <option key={r} value={r}>{r === 'IN' ? 'India' : r}</option>)}
        </select></label>
        <label><input type="checkbox" checked={linkedOnly} onChange={(e) => setLinkedOnly(e.target.checked)} /> NSE-linked stories</label>
        <span role="status">{feed.matching} matching stories</span>
      </div>

      {/* T-629: one scroll owner for the stories; the header and filters stay put. */}
      <div className={styles.newsScroll} role="region" aria-label="News feed" tabIndex={0}>
      <Section title="Feed & knowledge" meta={`${feed.loaded} unique stories loaded · ${feed.total} source records in selected window`}>
        <PageGrid label="Feed and knowledge" column="md">
          <Card id="news-feed" title="Feed status" state={feedState} meta={feed.status}>
            <div data-testid="news-feed-state" data-ai={aiOff ? 'off' : ai.data ? 'on' : 'unknown'}>
              {aiOff ? <p className={styles.note}>AI is off (on demand; trading never waits on it). These are the stored headlines; nothing new is analysed until AI starts.</p> : null}
              {first.isError ? <ErrorState title="Could not load market news" message={first.error instanceof Error ? first.error.message : undefined} /> : null}
              {refreshError ? <ErrorState title="Refresh failed" message={refreshError} /> : null}
              {first.isPending ? <Loading label="Loading stories" /> : null}
              {first.isSuccess && !feed.loaded ? (
                feed.refreshing
                  ? <EmptyState title="Checking the news feed">News sources are being refreshed in the background. This page updates when the fetch completes.</EmptyState>
                  : <EmptyState title="No stories were returned by the configured sources">{feed.noSources}</EmptyState>
              ) : null}
              {feed.errors.length ? (
                <details>
                  <summary>{feed.errors.length} source or feed errors</summary>
                  <ul>{feed.errors.map((e, i) => <li key={`${e.source}-${i}`}>{e.source}: {e.error}</li>)}</ul>
                </details>
              ) : null}
            </div>
          </Card>
          <KnowledgeCard knowledge={knowledge} />
        </PageGrid>
      </Section>

      {feed.pinned.length ? (
        <Section title="Pinned · India context" meta="Recent India transmission context first">
          <PageGrid label="Pinned stories" column="md">{feed.pinned.map((s) => <StoryCard key={s.key} story={s} pinned />)}</PageGrid>
        </Section>
      ) : null}

      <Section title="Market news stories" meta={feed.loaded && !feed.matching ? 'No stories match these filters.' : undefined}>
        <PageGrid label="Stories" column="md">{feed.stories.map((s) => <StoryCard key={s.key} story={s} />)}</PageGrid>
        {feed.matching > 0 && !feed.stories.length ? <p className={styles.note} role="status">All matching stories are pinned above. Widen the publication window for older context.</p> : null}
        {feed.loaded ? (
          <div className={styles.more}>
            <button type="button" className={styles.copy} disabled={loadingMore || !feed.hasMore}
              onClick={() => setOffsets((list) => (list.includes(feed.nextOffset) ? list : [...list, feed.nextOffset]))}>
              {loadingMore ? 'Loading…' : feed.hasMore ? 'Load more stories' : 'End of available source records'}
            </button>
          </div>
        ) : null}
      </Section>
      </div>
    </main>
  );
}
