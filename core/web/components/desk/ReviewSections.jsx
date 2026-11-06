'use client';
// T-1923: the Desk Review keeps Today, Why no alert and Alert history. Watching remains a separate Desk drawer.
// T-2507: Today = the ideas' outcomes by day (desk-review.js outcomesView), with links to Paper results and Trades.
import {refetchOnReturn, sessionPeriod} from '@/lib/poll-cadence';
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {ALERT_CAP_PATH} from '@/lib/session-controls';
import {useDrawer} from '@/components/ui/Drawer';
import ReadError from '@/components/ui/ReadError';
import {lastGoodText} from '@/lib/read-failure';
import {F, REVIEW, deskApi, deskUrl} from './desk-core';
import {DESK_KEY} from './desk-reads';
import {useDeskLive} from './DeskLive';
import ReviewBlocks from './ReviewBlocks';
import styles from './Review.module.css';

const poll = (key, url, ms) => ({queryKey: [DESK_KEY, 'review', key, url], queryFn: () => getJson(url), refetchInterval: () => sessionPeriod(ms), refetchIntervalInBackground: false, refetchOnWindowFocus: refetchOnReturn, retry: false});
// T-2558: a failed read names what is missing, the last good data and Retry for that read only (components/ui/ReadError)
const Failed = ({q, what}) => <ReadError what={what} lastGood={lastGoodText(q.dataUpdatedAt)} onRetry={() => q.refetch()} />;

function Status({text}) { return text ? <p className={styles.note} role="status">{text}</p> : null; }
function DateTools({value, onChange, onRefresh, children}) {
  return <div className={styles.tools}><label>Session <input type="date" aria-label="Session date" value={value} onChange={e => onChange(e.target.value)} /></label>
    <button type="button" className="ui-btn" onClick={onRefresh}>Refresh</button>{children}</div>;
}

function Outcomes() {
  const [day, setDay] = useState(F.todayIst());
  const q = useQuery(poll('outcomes-day', `${deskApi()}/session-outcomes?date=${encodeURIComponent(day || F.todayIst())}`, 30000));
  const view = q.data ? REVIEW.outcomesView(q.data, day) : null;
  return <><DateTools value={day} onChange={setDay} onRefresh={() => q.refetch()} />
    {q.error ? <Failed q={q} what="the ideas' outcomes of this day" /> : <Status text={view ? view.status : ''} />}{view ? <ReviewBlocks blocks={view.blocks} /> : null}</>;
}

// T-2507 (design 8.6): Today is the ideas' own outcomes only. Paper results live on Backtest > Paper and your own trades
// on Trades; this section links to both and copies neither.
function Today() {
  return <div data-testid="desk-review-today">
    <p className={styles.tools}><a className="ui-btn" href="/paper-ledger" data-testid="review-paper-link">Paper results ›</a>
      <a className="ui-btn" href="/personal-trades" data-testid="review-trades-link">Your trades ›</a></p>
    <Outcomes /></div>;
}

function Quiet() {
  const [day, setDay] = useState(F.todayIst());
  const q = useQuery(poll('quiet', `${deskApi()}/list/why-quiet?session=${encodeURIComponent(day || F.todayIst())}`, 60000));
  const view = q.data ? REVIEW.quietView(q.data, day) : null;
  const story = useQuery(poll('quiet-day', `${deskApi()}/list/why-quiet/day?session=${encodeURIComponent(day || F.todayIst())}`, 60000));   // T-3111
  const storyView = story.data ? REVIEW.dayStoryView(story.data) : null;
  return <><DateTools value={day} onChange={setDay} onRefresh={() => { q.refetch(); story.refetch(); }} />
    {q.error ? <Failed q={q} what="why no alert came" /> : <Status text={view ? view.status : ''} />}{view ? <ReviewBlocks blocks={view.blocks} /> : null}
    {/* a tester is refused this read (it holds the owner's own alerts): that is no failure, the section stays out */}
    {story.error?.status === 403 ? null : story.error ? <Failed q={story} what="the day's ideas" /> :<Status text={storyView ? storyView.status : ''} />}{storyView ? <ReviewBlocks blocks={storyView.blocks} /> : null}</>;
}

function Alerts() {
  const day = F.todayIst();
  const q = useQuery(poll('alerts', `${deskApi()}/alerts/history?date=${encodeURIComponent(day)}`, 60000));
  const cap = useQuery(poll('alert-cap', deskUrl(ALERT_CAP_PATH), 300000));
  const view = q.data ? REVIEW.alertsView(q.data, cap.data?.value ?? null) : null;
  return <><div className={styles.tools}><a className="ui-btn" href={REVIEW.alertsCsvHref(deskApi(), day)} download>Download CSV</a>{view ? <span>{view.capText}</span> : null}</div>
    {q.error ? <Failed q={q} what="today's alert history" /> : <Status text={view ? view.status : ''} />}{view ? <ReviewBlocks blocks={view.blocks} /> : null}</>;
}

export function DeskWatching() {
  const live = useDeskLive();
  const drawer = useDrawer();
  return <ReviewBlocks blocks={REVIEW.watchingView(live.desk.reviewRows).blocks} ctx={{select: key => { drawer.close(); live.select(key); }}} />;
}

export const PORTED = {today: Today, quiet: Quiet, alerts: Alerts};
