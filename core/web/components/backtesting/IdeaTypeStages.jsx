'use client';
// T-2642 (owner mandate Part 8.2): Backtest > Idea types' "Idea type stages" card: every idea type's lifecycle stage
// (RESEARCH -> BACKTESTED -> PAPER TESTING -> PROVEN -> READY FOR USER REVIEW, WATCH apart) from the server's one rule
// (GET /api/ideas/idea-types/stages). A row opens its full sentence. Presentation only (./idea-type-stages).
import {useQuery} from '@tanstack/react-query';
import GlanceRows from '@/components/ui/GlanceRows';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {STAGES_PATH, stagesModel} from './idea-type-stages';
import own from './BacktestScreens.module.css';

const SLOW = {staleTime: 60_000, refetchInterval: 300_000, retry: false, refetchOnWindowFocus: false};

export function useIdeaTypeStagesCard() {
  const q = useQuery({queryKey: ['orchestrator', STAGES_PATH],
    queryFn: () => getJson(`${orchestratorBaseUrl()}${STAGES_PATH}`, 15_000), ...SLOW});
  const v = stagesModel(q?.data, Boolean(q?.isError));
  if (v.state === 'loading') return null;
  if (v.state === 'na') return {id: 'stages', title: 'Idea type stages', state: 'na', reason: v.reason};
  return {id: 'stages', title: 'Idea type stages', urgency: v.rows.some(r => r.level === 'act') ? 'act' : 'info',
    count: v.rows.length, provenance: provenanceLabel('PAPER_LIVE', 'paper'),
    body: v.rows.length ? <GlanceRows scope="stages" label="Idea type stages" testId="idea-type-stages" rows={v.rows} />
      : <p className={own.line}>{v.reason}</p>,
    footer: v.ladder.join(' › '), detail: <><GlanceRows scope="stages-all" label="Idea type stages" rows={v.rows} />
      <p className={own.line}>{v.rule}</p></>};
}
