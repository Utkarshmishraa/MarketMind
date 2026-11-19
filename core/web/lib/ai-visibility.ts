'use client';
// T-1082 (owner 1 Nov 2026): one owner-only switch hides every AI element of the trader's pages for a client demo: the
// Desk's AI note card, the Dashboard research drawer's AI answer and its AI library link, the News AI summaries and
// their chips (and the feed tile's AI words), and the AI links in the menu. The switch is the ideas service's runtime
// switch `ai_hidden` (GET /api/ideas/ui-prefs/switches, core/ideas/runtime_switches.py; written only by the owner from
// System > Settings; its save invalidates this key so every page sees it at once). Default off: AI shows as usual.
// A switch answer that cannot be read leaves AI as it is (the default), never hides it on a guess.
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {SWITCHES_PATH} from '@/lib/session-controls';

export const AI_HIDDEN_SWITCH = 'ai_hidden';
export const AI_SWITCH_KEY = ['orchestrator', SWITCHES_PATH];

/** True only when the switches answer says the owner hid AI. `body` = the GET ui-prefs/switches answer. */
type SwitchesBody = {switches?: Record<string, {value?: unknown} | undefined>} | null | undefined;
export function aiHiddenFrom(body: SwitchesBody): boolean {
  return body?.switches?.[AI_HIDDEN_SWITCH]?.value === true;
}

/** The pages' one reader: true while the owner has AI hidden (re-read every minute, as the switches apply). */
export function useAiHidden() {
  const q = useQuery({queryKey: AI_SWITCH_KEY, queryFn: () => getJson(`${ideasBaseUrl()}${SWITCHES_PATH}`, 8000),
    staleTime: 60_000, refetchInterval: 60_000, refetchIntervalInBackground: false, refetchOnWindowFocus: true, retry: false});
  return aiHiddenFrom(q.data as SwitchesBody);
}

/** News (T-1082): the feed with no story carrying its AI summary (the summary, its chip and its label go together). */
export function withoutAiSummaries<F extends {stories?: readonly object[] | null}>(feed: F | null | undefined): F {
  return {...feed, stories: (feed?.stories || []).map((s) => ({...s, ai: null}))} as unknown as F;
}
