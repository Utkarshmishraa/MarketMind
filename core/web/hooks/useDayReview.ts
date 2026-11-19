'use client';
// T-1594 (owner 24 Oct 2026): Research › Day review. One read (GET /api/ideas/day-review) and one write (POST
// .../day-review/feedback, which middleware sends through the service-write proxy with the machine's token). The
// decisions service picks the session, prices every outcome and stores the marks; the page only shows and sends them.
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {POLL_DEFAULTS} from './query-core';

export const DAY_REVIEW_PATH = '/api/ideas/day-review';
export const dayReviewKey = (session: string | null) => ['orchestrator', DAY_REVIEW_PATH, session || 'latest'] as const;

export interface DayReviewFeedback { verdict: string; tags: string[]; note: string | null; by: string; at: string; revision: number }
export interface DayReviewCard {
  idea_id: string; contract: string; symbol: string; direction: string; family: string; time: string | null;
  state: string; state_words: string; outcome: Record<string, any>; gates: Array<Record<string, any>>;
  levels: {entry: number | null; stop: number | null; targets: number[]}; own_trade: Record<string, any> | null;
  feedback: DayReviewFeedback | null;
  paper_only?: {label: string; record: string; promote: string; gate: string};
}
export interface DayReviewBody {
  status: string; reason?: string; session: string | null; as_of: string; label: string; note: string;
  period?: {opens_at: string | null; closes_at: string | null; next_session: string | null};
  period_state?: string; previous_session?: string | null; later_session?: string | null;
  counts?: Record<string, any>; cards?: DayReviewCard[]; verdicts: Record<string, string>; tags: Record<string, string>;
  groups: Record<string, string>; outcome_basis?: string;
}
export interface FeedbackBody { session: string; idea_id: string; verdict: string; tags: string[]; note: string | null }

const sessionQuery = (session: string | null) => (session ? `?session=${encodeURIComponent(session)}` : '');

export function useDayReview(session: string | null) {
  return useQuery({queryKey: dayReviewKey(session), queryFn: () => getJson<DayReviewBody>(`${ideasBaseUrl()}${DAY_REVIEW_PATH}${sessionQuery(session)}`, {maxAgeMs: 4 * 60_000}),
    staleTime: 60_000, refetchInterval: 5 * 60_000, ...POLL_DEFAULTS});
}

/** A refused mark carries the service's problems in plain words. */
export async function postFeedback(body: FeedbackBody) {
  const response = await backendFetch(`${ideasBaseUrl()}${DAY_REVIEW_PATH}/feedback`, {method: 'POST', cache: 'no-store',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  let data: any = null;
  try { data = await response.json(); } catch { data = null; }
  if (!response.ok) {
    const detail = data?.detail;
    throw new Error(Array.isArray(detail?.problems) ? detail.problems.join('; ') : typeof detail === 'string' ? detail : `Not saved (HTTP ${response.status})`);
  }
  return data?.feedback as DayReviewFeedback;
}

/** Save one mark; the card shows it at once and the review is read again. */
export function useSaveFeedback(session: string | null) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: postFeedback,
    onSuccess: (saved, body) => {
      client.setQueryData<DayReviewBody>(dayReviewKey(session), (old) => (old && old.cards ? {...old,
        cards: old.cards.map((c) => (c.idea_id === body.idea_id ? {...c, feedback: saved} : c))} : old));
      client.invalidateQueries({queryKey: dayReviewKey(session)});
    },
  });
}
