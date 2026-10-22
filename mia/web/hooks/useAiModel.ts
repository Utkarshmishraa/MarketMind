'use client';
// T-1221 (owner 22 Oct: "a Start AI button. default should be on in market hours and need basis when required"): the
// local model's state and the Start AI action. GET /ai/model and POST /ai/model/warm on the server, which relays them to
// AIAD with its own client token (the browser never holds it). AIAD decides the state word (loaded | idle | loading |
// unavailable) and the time of the check; this hook only reads and asks. Loading the model never touches a trade.
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {serverBaseUrl} from '@/lib/backend-transport';
import {POLL_DEFAULTS, QUERY_KEYS} from './query-core';

export type AiModelWord = 'loaded' | 'idle' | 'loading' | 'unavailable';

export interface AiModelState {
  state: AiModelWord;
  checked_at: string | null;
  models?: Array<{name: string; expires_at?: string | null}>;
  detail?: string;
  last_start?: {status: string; model?: string; detail?: string; at: string};
}

export const AI_MODEL_POLL_MS = 30_000;
export const AI_MODEL_LOADING_POLL_MS = 3_000;   // while a start runs, re-read every 3 s until Ollama reports the model

/** A fresh read every time: the shared read transport keeps GET answers for 15 s (lib/backend-transport.js), which
 * would hold "Loading" on screen for 15 s after the model is loaded. A caller signal is its documented bypass. */
export async function fetchAiModel(): Promise<AiModelState> {
  const response = await backendFetch(`${serverBaseUrl()}/ai/model`, {cache: 'no-store', signal: new AbortController().signal});
  let body: unknown = null;
  try { body = await response.json(); } catch { body = null; }
  if (!response.ok || !body || typeof body !== 'object') {
    const detail = body && typeof body === 'object' ? (body as {detail?: string}).detail : null;
    throw new Error(detail || `/ai/model answered HTTP ${response.status}`);
  }
  return body as AiModelState;
}

export async function startAiModel(): Promise<AiModelState> {
  const response = await backendFetch(`${serverBaseUrl()}/ai/model/warm`, {method: 'POST', cache: 'no-store'});
  let body: unknown = null;
  try { body = await response.json(); } catch { body = null; }
  if (!response.ok) {
    const detail = body && typeof body === 'object' ? (body as {detail?: string}).detail : null;
    throw new Error(detail || `Start AI answered HTTP ${response.status}`);
  }
  return body as AiModelState;
}

export function useAiModel() {
  return useQuery({
    queryKey: QUERY_KEYS.aiModel,
    queryFn: fetchAiModel,
    staleTime: 5_000,
    ...POLL_DEFAULTS,
    refetchInterval: (query) => (query.state.data?.state === 'loading' ? AI_MODEL_LOADING_POLL_MS : AI_MODEL_POLL_MS),
  });
}

export function useStartAi() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: startAiModel,
    onSuccess: (state) => client.setQueryData(QUERY_KEYS.aiModel, state),
    onSettled: () => client.invalidateQueries({queryKey: QUERY_KEYS.aiModel}),
  });
}
