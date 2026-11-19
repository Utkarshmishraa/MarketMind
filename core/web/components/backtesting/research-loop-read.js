// The one read of GET /api/ideas/research-loop (core/ideas/research_loop.py view): Backtest > Tuning's Research loop,
// Tuning so far and Research rules cards and (T-3235) the Charts rail's "Research rules fired today" share this query key,
// so a tab fetches it once per period. Slow on purpose: the loop and the research rules are rebuilt nightly.
import {ideasBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {RESEARCH_FIRED_PATH, RESEARCH_LOOP_PATH} from './research-loop';

const SLOW = {staleTime: 60_000, refetchInterval: 300_000, retry: false, refetchOnWindowFocus: false};

/** The React Query options of the research-loop read. */
export const researchLoopQuery = () => ({queryKey: ['orchestrator', RESEARCH_LOOP_PATH],
  queryFn: () => getJson(`${ideasBaseUrl()}${RESEARCH_LOOP_PATH}`, 15_000), ...SLOW});

/** T-4147: the Charts rail's own read, the signals fired last session only (a few KB), not the 4.9 MB research-loop answer. */
export const researchFiredQuery = () => ({queryKey: ['orchestrator', RESEARCH_FIRED_PATH],
  queryFn: () => getJson(`${ideasBaseUrl()}${RESEARCH_FIRED_PATH}`, 15_000), ...SLOW});
