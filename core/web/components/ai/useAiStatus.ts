'use client';
// T-1296 / T-1632: the one hook for "AI on / busy / off" on a page. It remembers when the AI status last answered, so a
// slow status read says 'AI busy · status N s old' (components/ai/model.ts aiStatus), never the board's slow-read text.
// T-3953: the model's own check (useAiModel, the AI page's read) decides when the activity report is not OK.
import {useRef} from 'react';
import {aiStatus, type AiStatusView} from './model';

export function useAiStatus(ai: {state?: unknown; message?: unknown; fetched_at?: unknown} | null | undefined,
  model: {state?: unknown} | null = null): AiStatusView {
  const lastOk = useRef<string | null>(null);
  if (ai?.state === 'OK') lastOk.current = (typeof ai.fetched_at === 'string' && ai.fetched_at) || new Date().toISOString();
  return aiStatus(ai, lastOk.current, Date.now(), model);
}
