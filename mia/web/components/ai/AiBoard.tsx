'use client';
// T-1217 (owner 22 Oct): the AI admin board inside MIA at /ai. Container only: useOpsBoard (GET /api/operations/board)
// -> mapBoard (./model) -> components/ui. One card per system (decisions, live signals, market data, server, trades,
// jobs, AI, web), then the AI section. AI off (T-1219) never blanks the system cards.
import {useMemo} from 'react';
import {Card, ErrorState, Loading, PageGrid, PageHeader, Section, StatusChip} from '@/components/ui';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import AiModelCard from './AiModelCard';
import AiOff from './AiOff';
import AiTabs from './AiTabs';
import {AiCards, BoardHeader, HelpedCard, KnowledgeCard, SystemCard} from './AiBoardParts';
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
          <Section title="Systems" meta={`${view.cards.length} systems`}>
            <PageGrid label="System cards" column="sm" strip={<BoardHeader header={view.header} />}>
              {view.cards.map((card) => <SystemCard key={card.id} card={card} />)}
            </PageGrid>
          </Section>
          <Section title="AI" meta={view.ai.on ? 'how AI is helping the analysis' : 'off'}>
            <PageGrid label="AI cards" column="md">
              <AiModelCard />
              {view.ai.on ? <AiCards ai={view.ai} /> : (
                <>
                  <AiOff message={view.ai.message} reason={view.ai.reason} />
                  <Card title="AI figures" state={<StatusChip state="UNAVAILABLE" />} meta="Model, VRAM, queue, answers, usefulness and jobs return when AI is on." />
                  <HelpedCard helped={view.ai.helped} />
                  <KnowledgeCard knowledge={view.ai.knowledge} />
                </>
              )}
            </PageGrid>
          </Section>
        </>
      ) : null}
    </main>
  );
}
