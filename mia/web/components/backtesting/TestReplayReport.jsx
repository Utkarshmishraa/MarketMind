'use client';
import {Card, EmptyState, ErrorState, Loading, StatusChip} from '@/components/ui';
import {useTestReplayReport} from '@/hooks/useBacktest';
import {istStamp} from '@/lib/ist-format';
import {testReplayReportView} from './model';
import styles from './Backtest.module.css';

function Facts({title, items}) {
  return <section aria-label={title}>
    <h3>{title}</h3>
    {items.length ? <ul>{items.map((item, index) => <li key={`${item}-${index}`}>{item}</li>)}</ul> : <p className={styles.note}>None reported.</p>}
  </section>;
}

export default function TestReplayReport() {
  const query = useTestReplayReport();
  const view = testReplayReportView(query.data);
  const sourceTime = query.data?.as_of || query.data?.built_at || query.data?.generated_at;
  const readTime = query.dataUpdatedAt ? istStamp(query.dataUpdatedAt) : 'time unavailable';
  return <section className={styles.region} aria-label="TEST replay runs" data-testid="test-replay-report">
    <Card title="TEST replay runs" state={<StatusChip state={query.isStale && view ? 'STALE' : 'REPLAY'} title="TEST data · never forwarded" />}
      meta={<span className={styles.stamp} data-stale={query.isStale && view ? 'true' : undefined} title={sourceTime ? `Report source time ${sourceTime}` : 'Server report time was not supplied; page read time shown.'}>
        {sourceTime ? `Report as of ${istStamp(sourceTime) || 'time unavailable'}` : `Read ${readTime} IST · source time unavailable`}
      </span>}>
      <div className={styles.body}>
        {query.isPending ? <Loading label="Loading TEST replay report" /> : null}
        {query.isError ? <ErrorState title="TEST replay report unavailable" message={query.error?.message || 'The report read failed.'} /> : null}
        {view && <>
          <p className={styles.note}>Historical TEST data only · source: replay ideas report · no orders. Every listed figure is from that report.</p>
          <dl className={styles.metrics}>
            <div><dt>Sessions</dt><dd>{view.sessions}</dd></div>
            <div><dt>Stocks with data</dt><dd>{view.symbols}</dd></div>
          </dl>
          <Facts title="Ideas per session" items={view.ideasBySession} />
          <Facts title="Outcomes" items={view.outcomes} />
          <Facts title="Reference alerts" items={view.reference.map(row => `${row.label}: ${row.result}`)} />
          <Facts title="Validation findings" items={[
            ...view.missed.map(row => `Missed trigger: ${row.symbol || row.id || 'detail unavailable'}`),
            ...view.orderingProblems.map(row => `Point-in-time / ordering: ${row.symbol || row.id || 'detail unavailable'}`),
            ...view.duplicates.map(row => `Duplicate idea: ${row.symbol || row.idea_id || 'detail unavailable'}`),
          ]} />
        </>}
        {!query.isPending && !query.isError && !view ? <EmptyState title="No TEST replay report is available yet." /> : null}
      </div>
    </Card>
  </section>;
}
