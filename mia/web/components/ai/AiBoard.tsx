'use client';
// T-1217/T-1286: the AI page inside MIA at /ai. Container only: useOpsBoard (GET /api/operations/board) -> mapBoard
// (./model) -> components/ui. The AI service card and AI analysis stay here; platform service cards are on System.
import {useMemo} from 'react';
import {Card, ErrorState, Loading, PageGrid, PageHeader, Section, StatusChip} from '@/components/ui';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import AiModelCard from './AiModelCard';
import AiTabs from './AiTabs';
import {AiCards, HelpedCard} from './AiBoardParts';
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
      <Section title="AI status" meta="The latest model check · trading never waits on AI">
        <AiModelCard />
      </Section>
      {query.isPending ? <Loading label="Loading recent AI activity" lines={6} /> : null}
      {query.isError && !view ? (
        <ErrorState title="Board unavailable" message={query.error instanceof Error ? query.error.message : 'The Orchestrator did not answer.'}
          action={<button type="button" onClick={() => query.refetch()}>Try again</button>} />
      ) : null}
      {view ? (
        <>
          {query.isError ? <StatusChip state="STALE" detail="last board shown; the latest read failed" /> : null}
          <Section title="Recent AI activity" meta="Activity reports do not change the model status above">
            <PageGrid label="AI cards" column="md">
              {view.ai.on ? <AiCards ai={view.ai} /> : (
                <>
                  <Card title="Activity figures not available" meta="The activity report did not answer. The model status above comes from its own check.">
                    {view.ai.reason ? <details><summary>Show details</summary><p>{view.ai.reason}</p></details> : null}
                  </Card>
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
