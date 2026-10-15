'use client';

import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { getMarketNews } from '@/lib/api-client';
import {
  feedResponseText, indiaImpactLabel, mergeStories, newsAttribution, reportedOutletsText, sortStoriesByPublication, storyKey, tickerMatchText,
} from '@/lib/market-display';
import { useQueryClient } from '@tanstack/react-query';

import styles from '@/components/MarketDeskLayout.module.css';
import PageHeader from '@/components/ui/PageHeader';
import IconButton from '@/components/ui/IconButton';
import {EmptyState} from '@/components/ui/PageHeader';
import {istDateTime, timestampAge} from '@/lib/ist-format';
const PAGE_SIZE = 18;

export function formatPublishedAt(value, now = Date.now()) {
  if (!value) return 'Publication time unavailable';
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? 'Publication time unavailable'
    : `${timestampAge(value, now).title ? '0 s ago · ' : ''}${istDateTime(value)} IST`;
}

function safeExternalUrl(value) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

export default function NewsPage() {
  const queryClient = useQueryClient();
  const cached = queryClient.getQueryData(['market-news']);
  const [items, setItems] = useState(() => cached?.items || []);
  const [total, setTotal] = useState(cached?.total || 0);
  const [windowHours,setWindowHours]=useState(cached?.windowHours || 72);
  const windowRef=useRef(windowHours);windowRef.current=windowHours;
  const initialRef=useRef(true);
  const nextOffsetRef=useRef(cached?.page?.nextOffset || 0);
  const itemsRef=useRef(items);
  useEffect(()=>{itemsRef.current=items;},[items]);
  const [hasMore, setHasMore] = useState(Boolean(cached?.page?.hasMore));
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [fetchedAt, setFetchedAt] = useState('');
  const [ingestion, setIngestion] = useState(null);
  const inFlightRef = useRef(null);

  const loadStories = useCallback(async ({ offset = 0, refresh = false, replace = true, silent = false, preserve = false } = {}) => {
    if (inFlightRef.current===windowHours) return;
    inFlightRef.current = windowHours;
    setLoading(true);
    if (refresh) setRefreshing(true);
    if (!silent) setError('');

    try {
      const response = await queryClient.fetchQuery({
        queryKey: ['market-news', offset, refresh, windowHours],
        staleTime: refresh ? 0 : 15000,
        queryFn: () => getMarketNews({ offset, limit: PAGE_SIZE, refresh, windowHours }),
      });
      if(windowRef.current!==windowHours)return;
      const stories = Array.isArray(response?.items) ? response.items : [];
      const previous=itemsRef.current;
      const next=preserve?mergeStories(stories,previous.filter(item=>!stories.some(story=>storyKey(story)===storyKey(item)))):replace?mergeStories([],stories):mergeStories(previous,stories);
      if(!preserve)nextOffsetRef.current=response?.page?.nextOffset ?? (offset+stories.length);
      const cursor=nextOffsetRef.current;
      const more=preserve?cursor<Number(response?.total || 0):Boolean(response?.page?.hasMore);
      itemsRef.current=next;
      setItems(old=>JSON.stringify(old)===JSON.stringify(next)?old:next);
      queryClient.setQueryData(['market-news'],{...response,items:next,windowHours,page:{...response.page,nextOffset:cursor,hasMore:more}});
      setTotal(Number(response?.total || 0));setHasMore(more);
      setFetchedAt(response?.fetchedAt || '');
      setIngestion(response?.ingestion || null);
    } catch (loadError) {
      if (!silent && windowRef.current===windowHours) {
        setError(loadError instanceof Error ? loadError.message : 'Could not load market news.');
      }
    } finally {
      if(inFlightRef.current===windowHours)inFlightRef.current = null;
      if(windowRef.current===windowHours){setLoading(false);setRefreshing(false);}
    }
  }, [queryClient,windowHours]);

  useEffect(()=>{const preserve=initialRef.current&&Boolean(cached?.items?.length);initialRef.current=false;if(!preserve)nextOffsetRef.current=0;loadStories({preserve});},[loadStories]);
  useEffect(()=>{
    const timer=setInterval(()=>{if(!document.hidden)loadStories({silent:true,preserve:true});},ingestion?.refreshing?15000:90000);
    return()=>clearInterval(timer);
  },[loadStories,ingestion?.refreshing]);

  const [filter, setFilter] = useState('All');
  const [search, setSearch] = useState('');
  const regions = useMemo(() => ['All', ...new Set(items.map(item => item.region || 'Global'))], [items]);
  const filtered = useMemo(() => items.filter(item => (filter === 'All' || (item.region || 'Global') === filter) && `${item.title || ''} ${item.description || ''}`.toLowerCase().includes(search.toLowerCase())), [items, filter, search]);
  const pinned = useMemo(() => [...items].sort((a,b) => Number(Boolean(b.indiaImpact?.length))-Number(Boolean(a.indiaImpact?.length)) || (Date.parse(b.publishedAt)||0)-(Date.parse(a.publishedAt)||0)).slice(0,2), [items]);
  const pinnedKeys=useMemo(()=>new Set(pinned.map(storyKey)),[pinned]);
  const feed=useMemo(()=>sortStoriesByPublication(filtered.filter(item=>!pinnedKeys.has(storyKey(item)))),[filtered,pinnedKeys]);
  const feedRefreshing = Boolean(ingestion?.refreshing);

  return (
    <main className={`container news-page ${styles.news}`}>
      <PageHeader
        title="Market news"
        purpose="Headlines that may move the market. Read the newest first; tags show which stocks or sectors a story touches."
        meta="India & global · India effects are context, not trade calls"
        actions={<IconButton icon="refresh" label={refreshing || feedRefreshing ? 'Refreshing feed…' : 'Refresh news'}
          busy={refreshing || feedRefreshing} disabled={loading} onClick={() => loadStories({ refresh: true, preserve:true })} />}
      />

      <div className={styles.filters}>
        <label>Publication window <select value={windowHours} onChange={event => {
          const hours = Number(event.target.value);
          windowRef.current = hours;
          itemsRef.current = [];
          nextOffsetRef.current = 0;
          setItems([]);
          setTotal(0);
          setHasMore(false);
          setFetchedAt('');
          setIngestion(null);
          setFilter('All');
          setWindowHours(hours);
        }}><option value={72}>Recent · 3 days</option><option value={168}>7 days · includes older context</option><option value={720}>30 days · includes older context</option></select></label>
        <label>Search headlines <input value={search} onChange={event => setSearch(event.target.value)} placeholder="Oil, rates, NIFTY…" /></label>
        <label>Region <select value={filter} onChange={event => setFilter(event.target.value)}>{regions.map(region => <option key={region}>{region}</option>)}</select></label>
        <span role="status">{filtered.length} matching stories</span>
      </div>

      <div className={styles.newsScroll} role="region" aria-label="News feed" tabIndex={0}>
      <div className="news-feed-meta" role="status">
        <span>{items.length} unique stories loaded · {total} source records in selected window</span>
        <span>
          {feedRefreshing
            ? 'Checking configured news sources…'
            : fetchedAt
              ? `Feed updated ${formatPublishedAt(fetchedAt)} · ${feedResponseText(ingestion)}`
              : 'Waiting for the first source response'}
        </span>
      </div>

      {error && <div className="news-error" role="alert">{error}</div>}
      {loading && !items.length && <EmptyState kind="nodata" title="Loading stories">Fetching the selected publication window.</EmptyState>}

      {!error && !items.length && !loading && feedRefreshing && (
        <section className="news-empty panel" role="status">
          <h2>Checking the news feed</h2>
          <p>News sources are being refreshed in the background. This page will update when the fetch completes.</p>
        </section>
      )}

      {!error && !items.length && !loading && !feedRefreshing && (
        <section className="news-empty panel">
          <h2>No stories were returned by the configured sources</h2>
          <p>
            {ingestion?.sourceCount
              ? `${feedResponseText(ingestion)}, but no recent stories were returned.`
              : 'No configured news sources responded. Check the AI service logs, then try refreshing.'}
          </p>
          {Array.isArray(ingestion?.errors) && ingestion.errors.length > 0 && (
            <details>
              <summary>{ingestion.errors.length} source or feed errors</summary>
              <ul>
                {ingestion.errors.slice(0, 8).map((item, index) => (
                  <li key={`${item.source || 'source'}-${index}`}>
                    {item.source || 'News source'}: {item.error || 'Request failed'}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </section>
      )}

      {pinned.length > 0 && <section aria-label="Pinned market context" className={styles.pinned}>
        <div className={styles.sectionHeading}><h2>Pinned · India context</h2><span>Recent India transmission context first</span></div>
        <div className={styles.pinGrid}>{pinned.map(item => <StoryCard key={storyKey(item)} item={item} pinned />)}</div>
      </section>}
      <section className={styles.feedGrid} aria-label="Market news stories">{feed.map(item => <StoryCard key={storyKey(item)} item={item} />)}</section>
      {items.length > 0 && !filtered.length && <p>No stories match these filters.</p>}
      {!!filtered.length && !feed.length && <p role="status">All matching stories are pinned above. Widen the publication window for older context.</p>}

      {items.length > 0 && (
        <div className="news-load-more">
          <button
            className="news-refresh-button"
            type="button"
            onClick={() => loadStories({ offset: nextOffsetRef.current, replace: false })}
            disabled={loading || !hasMore}
          >
            {loading ? 'Loading…' : hasMore ? 'Load more stories' : 'End of available source records'}
          </button>
        </div>
      )}
      </div>
    </main>
  );
}

const StoryCard = memo(function StoryCard({item, pinned=false}) {
  const url = safeExternalUrl(item.url);
  const attribution = newsAttribution(item);
  return <article className={styles.story}>
    <div className={styles.meta}><strong title={attribution}>{attribution}</strong><span>{item.region || 'Global'}</span>{pinned && <span>Pinned</span>}</div>
    <h2 title={item.title}>{url ? <a href={url} target="_blank" rel="noopener noreferrer">{item.title || 'Untitled story'}</a> : item.title || 'Untitled story'}</h2>
    <time title={timestampAge(item.publishedAt).title || "Publication time, not time fetched. Older context is not a live update."} dateTime={item.publishedAt || undefined}>{formatPublishedAt(item.publishedAt)}</time>
    <p className={styles.sourceAttribution}>{reportedOutletsText(item)}</p>
    {Array.isArray(item.tickers) && item.tickers.length > 0 && <p className={styles.sourceAttribution} aria-label="Ticker name matches">
        {item.tickers.map(tickerMatchText).join(' · ')}
    </p>}
    <details><summary>Summary & India context</summary>
      <p>{item.description || 'No summary was provided by the source.'}</p>
      {item.indiaImpact?.map((context,index) => <p key={`${context.channel}-${index}`}><strong>{indiaImpactLabel(context)}</strong> {context.interpretation}</p>)}
      {url && <a href={url} target="_blank" rel="noopener noreferrer">Read original source</a>}
    </details>
  </article>;
});
