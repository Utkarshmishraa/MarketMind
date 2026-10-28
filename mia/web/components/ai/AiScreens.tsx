'use client';
// T-1403 (T-1394 section 6.9): the two AI screens on the one-layout template. System › AI (was /ai) answers "is the local
// AI ready and how fast it answers"; News › Knowledge (was the "Feed & knowledge" part of /ai/news) answers "what the
// local AI knows, when it last learned, and how often its answers pass the checks". Container only: the operations
// board's AI slice (useOpsBoard, one React Query key shared with System) -> ./ai-screens (KPIs and cards) -> the template.
// When the AI is off the page still works and says so (AiLabel off). Nothing here approves, sizes or places a trade.
import {PageLayout, AiLabel, type GridCard, type Kpi} from '@/components/ui';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import type {OpsBoard} from '@/hooks/useOpsBoard';
import {useAiModel, useStartAi} from '@/hooks/useAiModel';
import {AiModelBody} from './AiModelCard';
import {aiIsOn, knowledgeCards, knowledgeKpis, loadedModel, modelKnown, systemAiCards, systemAiKpis, type AiCardSpec, type AiKpi, type ModelCheck} from './ai-screens';
import styles from './AiScreens.module.css';
import {plain, plainText} from '@/lib/plain-words';
import {useAiStatus} from './useAiStatus';

const selectAi = (board: OpsBoard) => board.ai;

function Rows({rows}: {rows: NonNullable<AiCardSpec['rows']>}) {
  if (!rows.length) return <p className="ui-state">Nothing recorded yet.</p>;
  return (
    <dl className={styles.rows}>
      {rows.map((r, i) => (
        <div key={`${r.label}-${i}`} className={styles.row} data-row={r.label}>
          <dt title={r.label}>{plainText(r.label)}</dt>
          <dd className="ui-tone" data-tone={r.tone || 'info'} title={plain(r.value).title}>{typeof r.value === 'string' ? plainText(r.value) : r.value}</dd>
        </div>
      ))}
    </dl>
  );
}

const toKpi = (k: AiKpi): Kpi => ({...k, value: k.value});
const toCard = (c: AiCardSpec, asOf: string | null): GridCard => ({
  id: c.id, title: c.title, w: c.w, state: c.state, reason: c.reason, footer: c.footer,
  ...(asOf && c.state !== 'na' && c.rows ? {asOf, staleAfterS: 600} : {}),
  body: c.rows ? <Rows rows={c.rows} /> : c.text ? <p className={styles.lead}>{c.text}</p> : null,
});

/** Start AI: the model state (from AIAD, its own check) and the one action of this page. */
function StartAi() {
  const query = useAiModel();
  const start = useStartAi();
  return <AiModelBody model={query.data ?? null} pending={query.isPending} readError={query.error instanceof Error ? query.error.message : undefined}
    starting={start.isPending} startError={start.error instanceof Error ? start.error.message : undefined} onStart={() => start.mutate()} />;
}

function label(ai: OpsBoard['ai'] | undefined, model: ModelCheck | null = null) {
  if (aiIsOn(ai)) return <AiLabel model={loadedModel(ai)} local />;
  if (model?.state === 'loaded') return <AiLabel model={model.models?.[0]?.name || null} local />;   // T-1329: its own check
  if (!ai || modelKnown(model)) return null;   // not read yet, or idle / loading: no label rather than a guess
  if (model?.state === 'unavailable') return null;   // T-1329: neither check answered, so "off" would be a guess
  return aiIsOn(ai) ? <AiLabel model={loadedModel(ai)} local /> : <AiLabel off reason={ai?.message || ''} />;
}

/** System › AI (spec 6.9): is the local AI ready and how fast it answers. */
export function SystemAi() {
  const query = useOpsBoard(selectAi);
  const model = useAiModel().data ?? null;   // the same React Query key as Start AI: one read
  const ai = query.data;
  const at = (ai?.fetched_at as string) || null;
  // T-2115 (cards as tall as their content): the grid is filled once the operations board has answered or failed, so
  // the cards never grow (and push the ones below) when their rows land after the first paint (CLS 0)
  const placed = Boolean(ai) || query.isError;
  const cards: GridCard[] = placed ? [
    {id: 'start', title: 'Local model', chip: label(ai, model), body: <StartAi />},
    ...systemAiCards(ai, model).map((c) => toCard(c, at)),
  ] : [];
  const kpis = systemAiKpis(ai, model).map(toKpi);
  if (query.isError && !ai) kpis.forEach((k) => { k.value = null; k.reason = 'the operations board did not answer'; });
  return (
    <main className={styles.screen} data-page="system-ai" data-ai={ai ? (aiIsOn(ai) ? 'on' : 'off') : 'unknown'}>
      <h1 className="ui-sr">System · AI</h1>
      <PageLayout label="System · AI" kpis={kpis} cards={cards} />
    </main>
  );
}

/** News › Knowledge (spec 6.9): what the local AI knows, when it last learned, how often its answers pass the checks. */
export function NewsKnowledge() {
  const query = useOpsBoard(selectAi);
  const ai = query.data;
  const status = useAiStatus(ai);   // T-1632: the News rule, so a slow read is 'AI busy · status N s old'
  const at = (ai?.fetched_at as string) || null;
  const kpis = knowledgeKpis(ai, status).map(toKpi);
  if (query.isError && !ai) kpis.forEach((k) => { k.value = null; k.reason = 'the operations board did not answer'; });
  const cards = knowledgeCards(ai, status).map((c) => toCard(c, at));
  cards[0] = {...cards[0], chip: status.kind === 'busy' ? null : label(ai)};   // busy is not "AI is off"
  return (
    <main className={styles.screen} data-page="news-knowledge" data-ai={status.kind}>
      <h1 className="ui-sr">News · Knowledge</h1>
      <PageLayout label="News · Knowledge" kpis={kpis} cards={cards} />
    </main>
  );
}

