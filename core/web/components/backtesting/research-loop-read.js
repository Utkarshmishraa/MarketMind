// The Charts rail's "Research rules fired today" read: the signals of the last session only (a few KB). Slow on purpose:
// the research rules are rebuilt nightly.
import {ideasBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';

export const RESEARCH_FIRED_PATH = '/api/ideas/research-loop?only=fired';

/** The React Query options of the read. */
export const researchFiredQuery = () => ({queryKey: ['orchestrator', RESEARCH_FIRED_PATH],
  queryFn: () => getJson(`${ideasBaseUrl()}${RESEARCH_FIRED_PATH}`, 15_000), staleTime: 60_000, refetchInterval: 300_000,
  retry: false, refetchOnWindowFocus: false});
