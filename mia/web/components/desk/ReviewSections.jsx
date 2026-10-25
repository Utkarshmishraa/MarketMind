'use client';
// T-1923: the Desk Review keeps Today, Why no alert and Alert history. Watching remains a separate Desk drawer.
import {refetchOnReturn, sessionPeriod} from '@/lib/poll-cadence';
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {ALERT_CAP_PATH} from '@/lib/session-controls';
import {useDrawer} from '@/components/ui/Drawer';
import alertFx from '@/components/alerts-global/fx';
import {F, M, REVIEW, deskApi, deskUrl} from './desk-core';
import {DESK_KEY} from './useDeskReads';
import {useDeskLive} from './DeskLive';
import ReviewBlocks from './ReviewBlocks';
import styles from './Review.module.css';

const poll = (key, url, ms) => ({queryKey: [DESK_KEY, 'review', key, url], queryFn: () => getJson(url), refetchInterval: () => sessionPeriod(ms), refetchIntervalInBackground: false, refetchOnWindowFocus: refetchOnReturn, retry: false});
const failText = error => error?.message || 'network';

function Status({text}) { return text ? <p className={styles.note} role="status">{text}</p> : null; }
function DateTools({value, onChange, onRefresh, children}) {
  return <div className={styles.tools}><label>Session <input type="date" aria-label="Session date" value={value} onChange={e => onChange(e.target.value)} /></label>
    <button type="button" className="ui-btn" onClick={onRefresh}>Refresh</button>{children}</div>;
}

function Summary() {
  const live = useDeskLive();
  const outcomes = useQuery(poll('outcomes', `${deskApi()}/session-outcomes`, 60000));
  const closed = useQuery(poll('closed', `${deskApi()}/personal/closed`, 30000));
  const r = live.reads;
  const src = {monitor: r.monitor, outcomes: outcomes.data ?? null, closed: closed.data && closed.data.available !== false ? closed.data : null, budget: r.budget, limits: r.limits || {}, riskDay: r.riskDay};
  const summary = M.dailySummary(src, r.dayPolicy, live.now, alertFx.rankOf);
  const model = REVIEW.summaryView(summary, F.todayIst());
  return <><Status text={model.status} /><ReviewBlocks blocks={model.blocks} /></>;
}

function Outcomes() {
  const [day, setDay] = useState(F.todayIst());
  const q = useQuery(poll('outcomes-day', `${deskApi()}/session-outcomes?date=${encodeURIComponent(day || F.todayIst())}`, 30000));
  const view = q.data ? REVIEW.outcomesView(q.data, day) : null;
  return <><DateTools value={day} onChange={setDay} onRefresh={() => q.refetch()}><a className={styles.link} href="/paper-ledger">Paper ledger ↗</a></DateTools>
    <Status text={q.error ? REVIEW.outcomesFail(q.error) : view ? view.status : ''} />{view ? <ReviewBlocks blocks={view.blocks} /> : null}</>;
}

function Today() {
  return <div data-testid="desk-review-today"><Summary /><h3>Results by day</h3><Outcomes /></div>;
}

function Quiet() {
  const [day, setDay] = useState(F.todayIst());
  const q = useQuery(poll('quiet', `${deskApi()}/ideas/why-quiet?session=${encodeURIComponent(day || F.todayIst())}`, 60000));
  const view = q.data ? REVIEW.quietView(q.data, day) : null;
  return <><DateTools value={day} onChange={setDay} onRefresh={() => q.refetch()} />
    <Status text={q.error ? REVIEW.quietFail(q.error) : view ? view.status : ''} />{view ? <ReviewBlocks blocks={view.blocks} /> : null}</>;
}

function Alerts() {
  const day = F.todayIst();
  const q = useQuery(poll('alerts', `${deskApi()}/alerts/history?date=${encodeURIComponent(day)}`, 60000));
  const cap = useQuery(poll('alert-cap', deskUrl(ALERT_CAP_PATH), 300000));
  const view = q.data ? REVIEW.alertsView(q.data, cap.data?.value ?? null) : null;
  return <><div className={styles.tools}><a className="ui-btn" href={REVIEW.alertsCsvHref(deskApi(), day)} download>Download CSV</a>{view ? <span>{view.capText}</span> : null}</div>
    <Status text={q.error ? `Alert history unavailable (${failText(q.error)}).` : view ? view.status : ''} />{view ? <ReviewBlocks blocks={view.blocks} /> : null}</>;
}

export function DeskWatching() {
  const live = useDeskLive();
  const drawer = useDrawer();
  return <ReviewBlocks blocks={REVIEW.watchingView(live.desk.reviewRows).blocks} ctx={{select: key => { drawer.close(); live.select(key); }}} />;
}

export const PORTED = {today: Today, quiet: Quiet, alerts: Alerts};
