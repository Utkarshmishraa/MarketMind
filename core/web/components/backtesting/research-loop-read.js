// The one read of GET /api/ideas/research-loop (core/ideas/research_loop.py view): Backtest > Tuning's Research loop,
// Tuning so far and Research rules cards and (T-3235) the Charts rail's "Research rules fired today" share this query key,
// so a tab fetches it once per period. Slow on purpose: the loop and the research rules are rebuilt nightly.
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {RESEARCH_LOOP_PATH} from './research-loop';

const SLOW = {staleTime: 60_000, refetchInterval: 300_000, retry: false, refetchOnWindowFocus: false};

/** The React Query options of the research-loop read. */
export const researchLoopQuery = () => ({queryKey: ['orchestrator', RESEARCH_LOOP_PATH],
  queryFn: () => getJson(`${orchestratorBaseUrl()}${RESEARCH_LOOP_PATH}`, 15_000), ...SLOW});
