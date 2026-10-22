'use client';

import {Card, EmptyState, ErrorState, Loading, PageGrid, Section, StatusChip} from '@/components/ui';
import {usePaperLedger} from '@/hooks/usePaperLedger';
import {istStamp} from '@/lib/ist-format';
import {paperEvidenceView} from './paper-evidence-model';
import styles from './Backtest.module.css';

function EvidenceCard({query, kind}) {
  const view = paperEvidenceView(query.data, istStamp);
  const label = kind === 'REPLAY' ? 'REPLAY studies' : 'LIVE paper scores';
  const stale = Boolean(view?.stale || (query.isError && query.data));
  const chipState = stale ? 'STALE' : kind === 'REPLAY' ? 'REPLAY' : 'RESEARCH';
  return <Card title={label} state={<StatusChip state={chipState} label={kind === 'REPLAY' ? 'REPLAY / SIMULATED' : 'PAPER / SIMULATED'}
      detail={stale ? 'last scores retained' : undefined} />}
    meta={`Source: GET /api/orchestrator/paper-ledger?kind=${kind} · as of ${view?.asOf || 'UNAVAILABLE'}`}
    footer={<a href="/paper-ledger">Open paper ledger details</a>}>
    <div className={styles.body} data-testid={`backtest-paper-${kind.toLowerCase()}`}>
      {query.isPending && !query.data ? <Loading label={`Loading ${label.toLowerCase()}`} /> : null}
      {query.isError ? <ErrorState title={`${label} unavailable`} message={query.error instanceof Error ? query.error.message : 'Request failed'} /> : null}
      {view?.state === 'UNAVAILABLE' ? <ErrorState title={`${label} unavailable`} message={view.reason} /> : null}
      {view?.state === 'AVAILABLE' ? <>
        {kind === 'LIVE' && view.liveRows != null ? <p className={styles.note}>{view.liveRows} live paper rows · minimum sample {view.minimumSample ?? 'UNAVAILABLE'}</p> : null}
        {view.rows.length ? <ul className={styles.paperRows}>{view.rows.slice(0, 8).map(row => <li key={row.key}>
          <strong>{row.family}</strong><span>{row.split} · rule {row.rule} · gate {row.gate}</span>
          <span>{row.sample} · {row.result} · {row.expectancy}</span>
        </li>)}</ul> : <EmptyState title={kind === 'REPLAY' ? 'No replay studies are stored yet.' : 'No paper score cells are available.'} />}
      </> : null}
    </div>
  </Card>;
}

export default function PaperEvidence() {
  const live = usePaperLedger('LIVE');
  const replay = usePaperLedger('REPLAY');
  return <Section title="Paper evidence" meta="Server-scored paper rows; replay stays separate from LIVE">
    <PageGrid label="Paper evidence" column="md">
      <EvidenceCard query={live} kind="LIVE" />
      <EvidenceCard query={replay} kind="REPLAY" />
    </PageGrid>
  </Section>;
}
