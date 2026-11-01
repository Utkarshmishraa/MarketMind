'use client';

import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {refetchOnReturn, sessionPeriod} from '@/lib/poll-cadence';
import {useContractQuickView} from './quick-view-context';
import {entryAlertsView} from '@/lib/desk-logic/entry-alert-view.js';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import styles from './OptionAlertWorkspace.module.css';

export default function OptionAlertWorkspace() {
  const quickView = useContractQuickView();
  const url = `${orchestratorBaseUrl()}/history/latest?limit=50`;
  const query = useQuery({
    queryKey: ['react-desk', 'review', 'entries', url],
    queryFn: () => getJson(url),
    refetchInterval: () => sessionPeriod(30000),
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: refetchOnReturn,
    retry: false,
  });
  const view = query.data ? entryAlertsView(query.data) : query.error ? entryAlertsView(null) : null;

  return <section className={styles.root} aria-label="Option-alert workspace" data-testid="chart-option-alerts">
    <p className={styles.note}>Entry alerts with a selected contract. Charts are references; watching is never approval.</p>
    {query.error && !query.data
      ? <ErrorState what="today's entry alerts" lastGood={query.dataUpdatedAt || null} onRetry={() => query.refetch()} detail={query.error.message || 'unavailable'} />
      : view && Array.isArray(query.data?.items) && !view.rows.length
      ? <EmptyState title="No entry alert yet today" reason="Each triggered contract opens its chart here as a reference." today />
      : <p className={styles.state} role="status">{view ? view.status : 'Checking entry alerts…'}</p>}
    {view?.rows.map(row => <article className={styles.item} key={row.id} data-testid="chart-entry-alert" data-id={row.id}>
      <h3>{row.title}</h3>
      <p>{row.line}</p>
      {row.contract ? <button type="button" className="ui-btn" onClick={() => quickView.open(row.contract)}>Quick view</button>
        : <p className={styles.note}>This alert has no selected-contract evidence. Its option chart is unavailable.</p>}
    </article>)}
  </section>;
}
