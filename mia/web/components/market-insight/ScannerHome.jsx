'use client';
import {useMemo, useState} from 'react';
import {Card, DataTable, EmptyState, ErrorState, KeyValueRows, Loading, StatusChip} from '@/components/ui';
import {useIndexUniverse} from '@/components/dashboard/useDashboardData';
import {movers, signedPct} from '@/components/dashboard/model';
import {useScanner, useScannerIndicators} from '@/hooks/useScanner';
import {istStamp} from '@/lib/ist-format';
import styles from './InsightScreen.module.css';
import {scannerDetailFacts, scannerHomeRows, scannerIndicatorRows, scannerRuleRows} from './scanner-model';

const columns = [
  {key: 'source', header: 'Source'},
  {key: 'direction', header: 'Side'},
  {key: 'symbol', header: 'Symbol', sortValue: row => row.symbol},
  {key: 'ltp', header: 'LTP', sortValue: row => row.ltp},
  {key: 'change', header: '% change', sortValue: row => row.change},
  {key: 'gap', header: 'Gap', sortValue: row => row.gap},
  {key: 'pdh', header: 'PDH'},
  {key: 'pdl', header: 'PDL'},
  {key: 'tag', header: 'Tag'},
  {key: 'relVolume', header: 'Rel vol'},
];

const indicatorColumns = [
  {key: 'indicator', header: 'Indicator'},
  {key: '5m', header: '5m'},
  {key: '15m', header: '15m'},
  {key: '60m', header: '60m'},
];
const ruleColumns = [{key: 'side', header: 'Rule'}, {key: 'state', header: 'State'}, {key: 'conditions', header: 'Conditions'}];

function quoteStamp(items) {
  const latest = items.map(item => item.quoteTimestamp).filter(Boolean).sort().at(-1);
  return latest ? istStamp(latest) || 'time unavailable' : 'time unavailable';
}

export default function ScannerHome() {
  const [selected, setSelected] = useState(null);
  const scan = useScanner();
  const detail = useScannerIndicators(selected);
  // Dashboard movers share the same dashboard membership and quote query keys as T-1076.
  const universe = useIndexUniverse('NSE:NIFTY 50', 60_000);
  const dashboardMovers = useMemo(() => movers(universe.items, 'prev', 6), [universe.items]);
  const rows = useMemo(() => scannerHomeRows(scan.data, dashboardMovers, signedPct), [scan.data, dashboardMovers]);
  const tableColumns = useMemo(() => [...columns, {key: 'action', header: 'Detail', render: row => row.source === 'Scanner'
    ? <button type="button" className={styles.scannerDetailButton} onClick={() => setSelected(row.symbol)}>Indicators</button> : '—'}], [setSelected]);
  const indicators = detail.data ? scannerIndicatorRows(detail.data) : [];
  const scannerState = scan.isError && !scan.data ? 'UNAVAILABLE' : scan.data?.stale || scan.isStale ? 'STALE' : 'LIVE';
  const dashboardState = universe.status === 'UNAVAILABLE' || universe.status === 'UNSUPPORTED' ? 'UNAVAILABLE'
    : universe.status === 'DEGRADED' || universe.status === 'SWITCHING' || universe.status === 'LOADING' ? 'STALE' : 'LIVE';
  const freshness = scan.data?.as_of ? `Scanner as of ${istStamp(scan.data.as_of) || 'time unavailable'} IST`
    : scan.dataUpdatedAt ? `Scanner read ${istStamp(scan.dataUpdatedAt) || 'time unavailable'} IST · source time not supplied`
      : 'Scanner source time unavailable';

  return <section className={styles.scannerHome} aria-label="Scanner and Dashboard movers" data-testid="insight-scanner-home">
    <Card title="Scanner + Dashboard movers" state={<StatusChip state={scannerState} detail={scannerState === 'STALE' ? 'last response shown' : undefined} />}
      meta={<><span>{freshness}</span><br /><StatusChip state={dashboardState} detail={`Dashboard quotes as of ${quoteStamp(universe.items)} IST`} /> <span>Dashboard source: {universe.source || 'unavailable'}</span></>}>
      {scan.isPending ? <Loading label="Loading scanner rows" /> : null}
      {scan.isError ? <ErrorState title="Scanner unavailable" message={scan.error?.message || 'The scanner read failed.'} /> : null}
      {!scan.isPending && !scan.isError && !rows.length ? <EmptyState title="No scanner or Dashboard mover rows were returned." /> : null}
      {rows.length ? <DataTable columns={tableColumns} rows={rows}
        rowKey={row => row.key} label="Scanner and Dashboard movers" /> : null}
      {scan.data?.thresholds ? <p className={styles.scannerNote}>Scanner thresholds from source: {Object.entries(scan.data.thresholds).map(([key, value]) => `${key} ${String(value)}`).join(' · ')}</p> : null}
      {scan.data?.engine === 'UNREACHABLE' ? <p className={styles.scannerNote}>UNAVAILABLE: the scanner service reports unreachable; its rows are not live.</p> : null}
    </Card>
    {selected ? <Card title={`Indicators · ${selected}`} state={<StatusChip state={detail.isError && !detail.data ? 'UNAVAILABLE' : detail.isStale ? 'STALE' : 'LIVE'} />}
      meta={detail.data?.as_of ? `Source as of ${istStamp(detail.data.as_of) || 'time unavailable'} IST · closed bars only` : 'Source time unavailable · closed bars only'}>
      {detail.isPending ? <Loading label={`Loading ${selected} indicators`} /> : null}
      {detail.isError ? <ErrorState title="Indicator detail unavailable" message={detail.error?.message || 'The indicator read failed.'} /> : null}
      {!detail.isPending && !detail.isError && !indicators.length ? <EmptyState title="No indicator rows were returned for this symbol." /> : null}
      {indicators.length ? <DataTable columns={indicatorColumns} rows={indicators} rowKey={row => row.indicator} label={`${selected} closed-bar indicators`} /> : null}
      {detail.data ? <KeyValueRows label={`${selected} price facts`} rows={scannerDetailFacts(detail.data)} /> : null}
      {detail.data ? <DataTable columns={ruleColumns} rows={scannerRuleRows(detail.data)} rowKey={row => row.side} label={`${selected} scanner rules`} /> : null}
      {detail.data ? <p className={styles.scannerNote}>Values and CE / PE condition states are reported by the scanner endpoint. Display only.</p> : null}
    </Card> : null}
  </section>;
}
