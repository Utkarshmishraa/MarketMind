'use client';
// T-3650 (owner 15 Nov 2026): the AI page's training rounds. GET /ai/model/rounds on the server, which relays AIAD's
// GET /v1/model/rounds with its own client token (the browser never holds it). AIAD reads the round results folder; this
// hook only reads. The rounds change once a night, so a slow poll is enough.
import {useQuery} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {serverBaseUrl} from '@/lib/backend-transport';
import {QUERY_KEYS} from './query-core';

export const AI_ROUNDS_POLL_MS = 300_000;

export async function fetchAiRounds(): Promise<unknown> {
  const response = await backendFetch(`${serverBaseUrl()}/ai/model/rounds`, {cache: 'no-store'});
  let body: unknown = null;
  try { body = await response.json(); } catch { body = null; }
  if (!response.ok || !body || typeof body !== 'object') {
    const detail = body && typeof body === 'object' ? (body as {detail?: string}).detail : null;
    throw new Error(detail || `/ai/model/rounds answered HTTP ${response.status}`);
  }
  return body;
}

export function useAiRounds() {
  return useQuery({queryKey: QUERY_KEYS.aiRounds, queryFn: fetchAiRounds, staleTime: 60_000, refetchInterval: AI_ROUNDS_POLL_MS});
}
