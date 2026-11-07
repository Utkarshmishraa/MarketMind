'use client';
// T-3231: Backtest > Tuning's "Research rules" card: every pre-registered research rule run nightly over its universe, each line's tier (Proven /
// Small edge / No edge) with n, the after-cost mean and t, and where the rules fired today. One read, shared with the Research loop card (same
// query key: GET /api/ideas/research-loop, its `research_rules` block). Presentation only (./research-rules). RESEARCH · NOT CERTIFIED: no idea,
// alert or order comes from a research rule.
import {useQuery} from '@tanstack/react-query';
import {Chip} from '@/components/ui';
import GlanceRows from '@/components/ui/GlanceRows';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {RESEARCH_LOOP_PATH} from './research-loop';
import {researchRulesModel} from './research-rules';
import own from './BacktestScreens.module.css';

const SLOW = {staleTime: 60_000, refetchInterval: 300_000, retry: false, refetchOnWindowFocus: false};
export const RESEARCH_RULES_HELP = 'Each night every research rule runs on past sessions and on new ones as they arrive: its tier after costs and where it fired today. Research only: never an idea or an alert.';

export function useResearchRulesCard() {
  const q = useQuery({queryKey: ['orchestrator', RESEARCH_LOOP_PATH],
    queryFn: () => getJson(`${orchestratorBaseUrl()}${RESEARCH_LOOP_PATH}`, 15_000), ...SLOW});
  const v = researchRulesModel(q?.data, Boolean(q?.isError));
  const base = {id: 'research-rules', title: 'Research rules', help: RESEARCH_RULES_HELP};
  if (v.state === 'loading') return {...base, body: <p className="ui-state" role="status">Loading…</p>};
  if (v.state === 'na') return {...base, state: 'na', reason: v.reason};
  const rows = v.rows.map(x => ({...x, detail: <p className={own.line}>{x.sentence}</p>}));
  const fired = v.fired.map(x => ({...x, detail: <p className={own.line}>{x.sentence}</p>}));
  return {...base, urgency: v.edge ? 'watch' : 'info', count: v.fired.length, chip: <Chip tone="info">RESEARCH</Chip>,
    provenance: provenanceLabel(v.label || 'RESEARCH', 'backtest'),
    body: <div data-testid="research-rules">
      <GlanceRows scope="tuning" label="Research rules" testId="research-rules-lines" rows={[v.night, ...rows]} />
      <GlanceRows scope="tuning" label="Fired today" testId="research-rules-fired" rows={fired.length ? fired : v.firedFace} />
    </div>,
    footer: 'Nightly · not certified · never an alert',
    detail: <div data-testid="research-rules-detail">
      <p className={own.line}>{v.night.sentence}</p>
      {rows.map(x => <p key={x.key} className={own.line}><b>{x.label}</b>: {x.sentence}</p>)}
      {fired.map(x => <p key={x.key} className={own.line}><b>{x.label}</b>: {x.sentence}</p>)}
      <p className={own.line}>{v.label}</p>
    </div>};
}
