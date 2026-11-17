'use client';
// The AI page (/ai; T-3409, owner 12 Nov 2026 21:05: "AI should be a separate page not inside system"; it was System ›
// AI) answers "is the local AI ready, how fast it answers, what it read and its record" (T-2448: News › Knowledge is gone;
// its figures live here), and holds the AI settings (the demo switch, the local AI check, the AI's limits:
// ./ai-settings.js; every other setting is System › Settings's). Container only: the operations board's AI slice
// (useOpsBoard, one React Query key shared with System) -> ./ai-screens (KPIs and cards) -> the template, act now first.
// When the AI is off the page still works and says so (AiLabel off). Nothing here approves, sizes or places a trade.
import type {ReactNode} from 'react';
import {PageLayout, AiLabel, type GridCard, type Kpi} from '@/components/ui';
import {byUrgency} from '@/lib/urgency';
import {useSettingsCard} from '@/components/system/SettingsCards';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import type {OpsBoard} from '@/hooks/useOpsBoard';
import {useAiModel, useStartAi} from '@/hooks/useAiModel';
import {AiModelBody} from './AiModelCard';
import {aiReadiness} from './ai-readiness';
import {aiRoundCards} from './AiRoundCards';
import {roundsView} from './ai-rounds';
import {useAiRounds} from '@/hooks/useAiRounds';
import {aiIsOn, loadedModel, modelKnown, systemAiCards, systemAiKpis, type AiCardSpec, type AiKpi, type ModelCheck} from './ai-screens';
import GlanceRows from '@/components/ui/GlanceRows';
import PullbackRecord from './PullbackRecord';
import styles from './AiPage.module.css';
import {plain, plainText} from '@/lib/plain-words';

const LEVEL = {act: 'watch', crit: 'act'} as const;

/** T-2532: a card's rows as glance rows (label and short value); a row with a sentence opens it in the drawer. */
function Rows({id, rows}: {id: string; rows: NonNullable<AiCardSpec['rows']>}) {
  if (!rows.length) return <p className="ui-state">Nothing recorded yet.</p>;
  return <GlanceRows scope={`ai-${id}`} rows={rows.map((r, i) => ({key: `${r.label}-${i}`, testId: `ai-row-${id}`, label: plainText(r.label),
    value: plainText(r.value), tone: r.tone, level: r.tone ? LEVEL[r.tone as keyof typeof LEVEL] : undefined,
    sentence: r.sentence ? plainText(r.sentence) : plain(r.value).title || undefined}))} />;
}

const toKpi = (k: AiKpi): Kpi => ({...k, value: k.value});
/** A card's urgency from its rows: a critical row is act now; a row to act on, or a part that did not answer, is watch. */
export const aiCardUrgency = (c: AiCardSpec): 'act' | 'watch' | 'info' => ((c.rows || []).some((r) => r.tone === 'crit') ? 'act'
  : (c.rows || []).some((r) => r.tone === 'act') || c.state === 'na' ? 'watch' : 'info');
const toCard = (c: AiCardSpec, asOf: string | null): GridCard => ({
  id: c.id, title: c.title, w: c.w, state: c.state, reason: c.reason, footer: c.footer, urgency: aiCardUrgency(c),
  // UI refinement A6 / X20: a card whose rows are only dashes or empty gathers into the grid's "Nothing yet" line
  empty: c.state !== 'na' && Array.isArray(c.rows) && (c.rows.length === 0 || c.rows.every((r) => /^[—–-]?$/.test(String(r.value ?? '').trim()))),
  ...(asOf && c.state !== 'na' && c.rows ? {asOf, staleAfterS: 600} : {}),
  // T-3800: the pullback record is a card of figures (PullbackRecord), not glance rows
  body: c.record ? <PullbackRecord record={c.record} /> : c.rows ? <Rows id={c.id} rows={c.rows} /> : null,
});

type Readiness = {urgency: 'watch' | 'info'; state: string; text: string; todo: string | null};

/** Start AI: can the AI answer now (./ai-readiness.js, it was System › Health's AI item), the model state (from AIAD,
 *  its own check) and the one action of this page. */
function StartAi({ready}: {ready: Readiness}) {
  const query = useAiModel();
  const start = useStartAi();
  return <>
    <p className="ui-state" data-testid="ai-ready" data-urgency={ready.urgency} title={[ready.text, ready.todo].filter(Boolean).join(' ')}>{ready.state}</p>
    <AiModelBody model={query.data ?? null} pending={query.isPending} readError={query.error instanceof Error ? query.error.message : undefined}
      starting={start.isPending} startError={start.error instanceof Error ? start.error.message : undefined} onStart={() => start.mutate()} />
  </>;
}

function label(ai: OpsBoard['ai'] | undefined, model: ModelCheck | null = null) {
  if (aiIsOn(ai)) return <AiLabel model={loadedModel(ai)} local />;
  if (model?.state === 'loaded') return <AiLabel model={model.models?.[0]?.name || null} local />;   // T-1329: its own check
  if (!ai || modelKnown(model)) return null;   // not read yet, or idle / loading: no label rather than a guess
  if (model?.state === 'unavailable') return null;   // T-1329: neither check answered, so "off" would be a guess
  return aiIsOn(ai) ? <AiLabel model={loadedModel(ai)} local /> : <AiLabel off reason={ai?.message || ''} />;
}

/** T-3637 (owner 15 Nov 2026: the 'AI settings' card was near-empty): the Local model card holds the AI's few settings
 *  under its start button (every group open), so no card stands near-empty; the settings' words stay in its drawer. */
export function localModelCard({ready, chip, settings}: {ready: Readiness; chip: ReactNode; settings: GridCard}): GridCard {
  return {id: 'start', title: 'Local model', urgency: ready.urgency, chip, body: <>
    <StartAi ready={ready} />
    <h3 className={styles.sub} data-testid="ai-settings-head">AI settings</h3>
    {settings.reason ? <p className="ui-state" role="status">{settings.reason}</p> : settings.body}
  </>,
  detail: <div data-testid="ai-ready-detail"><p>{ready.text}</p>{ready.todo ? <p>What to do: {ready.todo}</p> : null}{settings.detail}</div>};
}

/** The AI page (spec 6.9): is the local AI ready and how fast it answers, and its settings. */
export function AiPage() {
  const query = useOpsBoard();   // the whole board: its AI section, and the night rest the readiness reads
  const model = useAiModel().data ?? null;   // the same React Query key as Start AI: one read
  const ai = query.data?.ai;
  const ready = aiReadiness({board: query.data ?? null, boardFailed: query.isError}) as Readiness;
  const at = (ai?.fetched_at as string) || null;
  // T-2115 (cards as tall as their content): the grid is filled once the operations board has answered or failed, so
  // the cards never grow (and push the ones below) when their rows land after the first paint (CLS 0)
  const placed = Boolean(ai) || query.isError;
  const settings = useSettingsCard('ai') as GridCard;
  const rounds = useAiRounds();   // T-3650: the training rounds (the server relays AIAD's results)
  const roundCards = rounds.data !== undefined || rounds.isError
    ? aiRoundCards(roundsView(rounds.isError ? {detail: rounds.error instanceof Error ? rounds.error.message : null} : rounds.data)) : [];
  const cards: GridCard[] = placed ? byUrgency([
    localModelCard({ready, chip: label(ai, model), settings}),
    ...systemAiCards(ai, model).map((c) => toCard(c, at)),
    ...roundCards,
  ],(c: GridCard) => c.urgency || 'info') : [];
  const kpis = systemAiKpis(ai, model).map(toKpi);
  if (query.isError && !ai) kpis.forEach((k) => { k.value = null; k.reason = 'the operations board did not answer'; });
  return (
    <main className={styles.screen} data-page="ai" data-ai={ai ? (aiIsOn(ai) ? 'on' : 'off') : 'unknown'}>
      <h1 className="ui-sr">AI</h1>
      <PageLayout label="AI" kpis={kpis} cards={cards} />
    </main>
  );
}
