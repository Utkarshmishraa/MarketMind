// One part of a System tab's prepared answer (GET /api/ideas/view/system/<view>) as the cards use it: its body (the
// last good one, also when the newest build failed), whether it failed and why, and its build time; `loading` until the
// view has answered once. Pure (hooks/useSystemView.ts and the tests use it).
import {istClock} from './ist-format.js';

/**
 * T-3944 (17 Nov 2026 in session: one GET of System › Health timed out and every card turned to "Could not check"):
 * a failed refresh after a good answer keeps that answer. React Query keeps the last data beside the error; this says
 * so -> null while the newest read answered (or none ever did), else {at, clock, reason}: the time of the answer still
 * on screen (ISO, and HH:MM IST) and why the newest read failed.
 */
// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
type Read = {isError?: boolean; isPending?: boolean; data?: Served | null; error?: {message?: string} | null};
export type HeldRead = {at: string | null; clock: string; reason: string};
export function heldRead(q: Read | null | undefined): HeldRead | null {
  if (!q || !q.isError || !q.data) return null;
  const at = q.data.served_at || null;
  return {at, clock: at ? istClock(at) : '', reason: q.error?.message || 'no answer'};
}

/** The words of a held answer, one rule for every System card and line: "could not be read, as of 11:41". */
export function heldWords(held: HeldRead | null | undefined): string {
  return held ? `could not be read${held.clock ? `, as of ${held.clock}` : ''}` : '';
}

export type Part = {body: unknown; failed: boolean; reason: string; at: string | null; loading: boolean; held?: true};
export function partOf(q: Read, name: string): Part {
  if (q.isPending) return {body: undefined, failed: false, reason: '', at: null, loading: true};
  const held = heldRead(q);
  if ((q.isError && !held) || !q.data) {
    const why = q.error?.message || 'no answer';
    return {body: null, failed: true, reason: `the System read failed (${why})`, at: null, loading: false};
  }
  const part = q.data.parts?.[name];
  if (!part) return {body: null, failed: true, reason: 'not part of this answer', at: null, loading: false};
  const failed = part.status !== 'AVAILABLE';
  // T-3944: the newest read failed: the part is exactly as the last good answer gave it, flagged `held` (the cards
  // mark themselves with heldRead's time and reason)
  return {body: part.body ?? null, failed, reason: failed ? part.reason || 'not built yet' : '', at: part.built_at, loading: false,
    ...(held ? {held: true} : {})};
}
