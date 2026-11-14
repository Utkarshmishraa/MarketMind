'use client';
// T-2507 C: the evening notes (a card of Trades; moved from System > Checks). The notes key is the one System used
// ('server', '/session/notes'), so both read one cache; screenshots are counted from the server's own list for its day.
// Notes and screenshots stay on this machine (the server's session folder). Moved out of the retired Trades hooks
// (owner 8 Nov 2026, Trades rebuild).
import {type QueryClient, useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {addSessionNote, addSessionScreenshot, getSessionNotes} from '@/lib/api-client';
import {serverBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {pollState} from './query-core';

const NOTES_POLL = {refetchIntervalInBackground: false, refetchOnWindowFocus: true, retry: false, staleTime: 0} as const;
export const EVENING_KEYS = {notes: ['server', '/session/notes'] as const, screenshots: ['server', '/session/screenshots'] as const};

/** Saving a note: the server write, then the day's notes are read again so the saved note shows in the list. */
export const noteSave = (client: Pick<QueryClient, 'invalidateQueries'>) => ({
  mutationFn: ({text, category}: {text: string; category: string}) => addSessionNote(text, category),
  onSuccess: () => client.invalidateQueries({queryKey: EVENING_KEYS.notes})});

export function useEveningNotes() {
  const client = useQueryClient();
  const notes = pollState(useQuery({queryKey: EVENING_KEYS.notes, queryFn: getSessionNotes, ...NOTES_POLL, refetchInterval: 60_000}));
  const shots = pollState(useQuery({queryKey: EVENING_KEYS.screenshots, queryFn: () => getJson(`${serverBaseUrl()}/session/screenshots`),
    ...NOTES_POLL, refetchInterval: 300_000}));
  const note = useMutation(noteSave(client));
  const shot = useMutation({mutationFn: (payload: Record<string, unknown>) => addSessionScreenshot(payload),
    onSuccess: () => client.invalidateQueries({queryKey: EVENING_KEYS.screenshots})});
  return {notes, screenshots: shots,
    saveNote: (text: string, category: string) => note.mutateAsync({text, category}),
    saveScreenshot: (payload: Record<string, unknown>) => shot.mutateAsync(payload)};
}
