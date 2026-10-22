'use client';
// T-1217/T-1286: the AI page inside MIA at /ai. Container only: useOpsBoard (GET /api/operations/board) -> mapBoard
// (./model) -> components/ui. The AI service card and AI analysis stay here; platform service cards are on System.
import {useMemo} from 'react';
import {Card, ErrorState, Loading, PageGrid, PageHeader, Section, StatusChip} from '@/components/ui';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import AiModelCard from './AiModelCard';
import AiOff from './AiOff';
import AiTabs from './AiTabs';
import {AiCards, HelpedCard, SystemCard} from './AiBoardParts';
import {mapBoard} from './model';
import styles from './AiBoard.module.css';

export default function AiBoard() {
  const query = useOpsBoard();
  const view = useMemo(() => (query.data ? mapBoard(query.data) : null), [query.data]);

  return (
    <main className={`container ${styles.page}`} data-page="ai-board">
      <PageHeader title="AI" meta="Every system's health and the AI's work, in one place · read-only"
        purpose="Which system is healthy, which is slowing down against its usual hour, and what the AI is doing for the analysis. DEGRADING and every state come from the server; trading never waits on AI."
        status={<AiTabs current="/ai" />} />
      {query.isPending ? <Loading label="Loading the operations board" lines={6} /> : null}
      {query.isError && !view ? (
        <ErrorState title="Board unavailable" message={query.error instanceof Error ? query.error.message : 'The Orchestrator did not answer.'}
          action={<button type="button" onClick={() => query.refetch()}>Try again</button>} />
      ) : null}
      {view ? (
        <>
          {query.isError ? <StatusChip state="STALE" detail="last board shown; the latest read failed" /> : null}
          <Section title="AI" meta={view.ai.on ? 'AI service and analysis · figures from the operations board' : 'AI off'}>
            <PageGrid label="AI cards" column="md">
              {view.cards.filter((card) => card.id === 'ai').map((card) => <SystemCard key={card.id} card={card} />)}
              <AiModelCard />
              {view.ai.on ? <AiCards ai={view.ai} /> : (
                <>
                  <AiOff message={view.ai.message} reason={view.ai.reason} />
                  <Card title="AI figures" state={<StatusChip state="UNAVAILABLE" />} meta="Model, VRAM, queue, answers, usefulness and jobs return when AI is on." />
                  <HelpedCard helped={view.ai.helped} />
                </>
              )}
            </PageGrid>
          </Section>
        </>
      ) : null}
    </main>
  );
}
