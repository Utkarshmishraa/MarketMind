'use client';
import {useMemo, useState} from 'react';
import {Card, DataTable, EmptyState, ErrorState, Loading, StatusChip} from '@/components/ui';
import {istStamp} from '@/lib/ist-format';
import {usePaperIdeaTop, usePaperIdeas, usePaperStockProfiles} from '@/hooks/usePaperIdeas';
import {paperApproachingRows, paperIdeaRows} from './model';
import styles from './PaperLedger.module.css';

const columns = [
  {key: 'time', header: 'Recorded (IST)', sortValue: row => row.time},
  {key: 'instrument', header: 'Instrument', sortValue: row => row.instrument},
  {key: 'side', header: 'Side'},
  {key: 'state', header: 'Status'},
  {key: 'family', header: 'Rule family'},
  {key: 'stockContext', header: 'Sector · cap'},
  {key: 'entry', header: 'Entry'},
  {key: 'stop', header: 'Stop'},
  {key: 'target', header: 'T1'},
];

const scanColumns = [
  {key: 'symbol', header: 'Symbol'}, {key: 'side', header: 'Side'}, {key: 'status', header: 'Status'},
  {key: 'scanned', header: 'Scan time (IST)'}, {key: 'level', header: 'Level'}, {key: 'reasons', header: 'Why'},
];

export default function PaperIdeasCard() {
  const [segment, setSegment] = useState('FNO');
  const [untracked, setUntracked] = useState(false);
  const [shorts, setShorts] = useState(false);
  const [history, setHistory] = useState(false);
  const query = usePaperIdeas({untracked});
  const top = usePaperIdeaTop();
  const symbols = useMemo(() => (query.data?.items || []).filter(idea => (idea.segment || (idea.kind === 'OPTION' ? 'FNO' : 'STOCK')) === 'STOCK').map(idea => idea.symbol), [query.data]);
  const profiles = usePaperStockProfiles(segment === 'STOCK' ? symbols : []);
  const rows = paperIdeaRows(query.data, istStamp, {segment, shorts, history, profiles: profiles.data?.profiles || {}});
  const approaching = paperApproachingRows(top.data, istStamp);
  const state = query.isError && !query.data ? 'UNAVAILABLE' : query.isStale || query.isError ? 'STALE' : 'LIVE';
  const asOf = query.data?.as_of || query.data?.updated_at;
  const stamp = asOf ? `Ideas source as of ${istStamp(asOf) || 'time unavailable'} IST` : query.dataUpdatedAt
    ? `Ideas source read ${istStamp(query.dataUpdatedAt) || 'time unavailable'} IST · source as-of not supplied`
    : 'Ideas source time unavailable';
  return <section aria-label="Recorded paper ideas" data-testid="paper-ledger-ideas" className={styles.ideaCards}>
    <Card title="Recorded paper ideas" state={<StatusChip state={state} detail={state === 'STALE' ? 'last response shown' : undefined} />}
      meta={`${stamp} · Source: GET /ideas · recorded rules, not broker executions`}>
      <nav aria-label="Paper idea segment">
        <button className={styles.button} type="button" aria-pressed={segment === 'FNO'} onClick={() => setSegment('FNO')}>F&amp;O</button>
        <button className={styles.button} type="button" aria-pressed={segment === 'STOCK'} onClick={() => setSegment('STOCK')}>Stocks</button>
        <label className={styles.ideaToggle}><input type="checkbox" checked={untracked} onChange={event => setUntracked(event.target.checked)} /> Untracked</label>
        <label className={styles.ideaToggle}><input type="checkbox" checked={shorts} onChange={event => setShorts(event.target.checked)} /> Short stock ideas</label>
        <label className={styles.ideaToggle}><input type="checkbox" checked={history} onChange={event => setHistory(event.target.checked)} /> History</label>
      </nav>
      {query.isPending ? <Loading label="Loading recorded paper ideas" /> : null}
      {query.isError ? <ErrorState title="Recorded paper ideas unavailable" message={query.error?.message || 'The ideas read failed.'} /> : null}
      {!query.isPending && !query.isError && rows.length === 0 ? <EmptyState title="No recorded paper ideas were returned." /> : null}
      {rows.length ? <DataTable columns={columns} rows={rows} rowKey={row => row.key} label="Recorded paper ideas" /> : null}
      {segment === 'STOCK' && profiles.isError ? <p role="status">Stock sector and market-cap facts unavailable: {profiles.error?.message || 'profile read failed'}.</p> : null}
      {segment === 'STOCK' && profiles.data ? <p>Stock context source: GET /ideas/stock-profiles{profiles.data.as_of ? ` · as of ${istStamp(profiles.data.as_of) || 'time unavailable'} IST` : ' · source time not reported'}.</p> : null}
    </Card>
    <Card title="Daily scan: approaching stock ideas" state={<StatusChip state={top.isError && !top.data ? 'UNAVAILABLE' : top.isStale ? 'STALE' : 'LIVE'} />}
      meta={top.data?.scan?.as_of ? `Source: GET /ideas/top · scan as of ${istStamp(top.data.scan.as_of) || 'time unavailable'} IST` : 'Source: GET /ideas/top · scan time unavailable'}>
      {top.isPending ? <Loading label="Loading daily scan" /> : null}
      {top.isError ? <ErrorState title="Daily scan unavailable" message={top.error?.message || 'The daily scan read failed.'} /> : null}
      {!top.isPending && !top.isError && !approaching.length ? <EmptyState title="No approaching stock ideas were reported by the latest scan." /> : null}
      {approaching.length ? <DataTable columns={scanColumns} rows={approaching} rowKey={row => row.key} label="Approaching stock ideas from daily scan" /> : null}
    </Card>
  </section>;
}
