'use client';
// T-1923: the read-only day comparison lives in Trades › History › Performance.
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {sessionPeriod} from '@/lib/poll-cadence';
import FactRows from '@/components/ui/FactRows';
import {F, M, deskApi} from '@/components/desk/desk-core';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import styles from './PersonalTrades.module.css';

const kv = lines => lines.map((line, index) => ({key: `${line.k}-${index}`, label: line.k, value: line.v ?? '—', tone: line.tone || 'calm'}));

export default function DayVsMia() {
  const day = F.todayIst();
  const query = useQuery({queryKey: ['trades-day-review', day], queryFn: () => getJson(deskApi(`/personal/day-review?date=${encodeURIComponent(day)}`)),
    refetchInterval: () => sessionPeriod(60000), refetchIntervalInBackground: false, retry: false});
  if (query.error) return <section className={styles.performanceCard} data-testid="trades-day-review"><h3 className={styles.sub}>Your day vs the ideas</h3>
    <ErrorState what="today's review" lastGood={query.dataUpdatedAt || null} onRetry={() => query.refetch()} detail={query.error.message || 'network'} /></section>;
  if (!query.data) return <section className={styles.performanceCard} data-testid="trades-day-review"><h3 className={styles.sub}>Your day vs the ideas</h3>
    <p className={styles.dim} role="status">Reading today’s review…</p></section>;
  const view = M.dayReviewView(query.data);
  if (!view.available) return <section className={styles.performanceCard} data-testid="trades-day-review"><h3 className={styles.sub}>Your day vs the ideas</h3>
    <EmptyState state="unavailable" title={view.text} reason="The review compares your trades with the ideas; it is read again on the next refresh." /></section>;
  return <section className={styles.performanceCard} data-testid="trades-day-review">
    <h3 className={styles.sub}>Your day vs the ideas</h3>
    {[view.yours, view.mia].map((part, index) => <section key={part.title} data-testid={index === 0 ? 'dayreview-yours' : 'dayreview-mia'}>
      <h4 className={styles.sub}>{part.title} <span className="ui-chip" data-tone="mute">{part.tag}</span></h4>
      {part.unavailable ? <p className={styles.empty}>Not available: {part.unavailable}</p> : <FactRows facts={kv(part.rows)} label={part.title} />}
    </section>)}
    {view.overlap.length ? <ul>{view.overlap.map((line, index) => <li key={index}>{line}</li>)}</ul> : null}
    <p className={styles.dim}>{view.label}</p>
  </section>;
}
