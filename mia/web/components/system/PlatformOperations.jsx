'use client';
// T-1286: one shared React Query read -> a small platform mapper -> shared UI primitives. No browser-side health math.
import {useMemo} from 'react';
import {ErrorState, Loading, PageGrid, Section, StatusChip} from '@/components/ui';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import {BoardHeader, SystemCard} from '@/components/ai/AiBoardParts';
import {mapPlatformBoard} from './operations-model';

export default function PlatformOperations() {
  const query = useOpsBoard();
  const view = useMemo(() => query.data ? mapPlatformBoard(query.data) : null, [query.data]);

  return (
    <Section title="Platform operations" meta={view?.asOf ? `GET /api/operations/board · as of ${view.asOf}` : 'GET /api/operations/board · as-of time unavailable'}>
      {query.isPending ? <Loading label="Loading platform operations" lines={5} /> : null}
      {query.isError && !view ? (
        <ErrorState title="Platform operations unavailable" message={query.error instanceof Error ? query.error.message : 'The operations board did not answer.'}
          action={<button type="button" onClick={() => query.refetch()}>Try again</button>} />
      ) : null}
      {view ? (
        <>
          {query.isError ? <StatusChip state="STALE" detail="last board shown; latest read failed" /> : null}
          <PageGrid label="Platform service cards" column="sm" strip={<BoardHeader header={view.header} />}>
            {view.cards.map((card) => <SystemCard key={card.id} card={card} />)}
          </PageGrid>
        </>
      ) : null}
    </Section>
  );
}
