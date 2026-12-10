// T-3749 (slice): the plain words of News › Insights › "What past filings did": the measured effect of each kind of official
// filing on its company's price (ai's view, GET /api/broker/news/event-classes, aiad.news.event_classes). Pure: no reads, no
// React. Every figure says its sample; a kind with too few scored filings says so instead of a verdict. Context, never a
// forecast, a signal or a gate.
import {ret, type Summary} from './drishti-view';

export const EVENT_CLASS_LABEL = 'Measured on past filings, not a forecast';
const VERDICT_WORD: Record<string, string> = {
  TOO_FEW: 'Too few to judge', NO_PLACEBO: 'No random-day comparison yet', NOT_DIFFERENT: 'Not different from random days',
  ABOVE_PLACEBO: 'Higher than random days', BELOW_PLACEBO: 'Lower than random days',
};
const VERDICT_TONE: Record<string, string> = {ABOVE_PLACEBO: 'up', BELOW_PLACEBO: 'down'};

export interface KindStat extends Summary {placebo: Summary; verdict: string}
export interface EventClassBody {
  store_status?: string; status?: string; reason?: string; reasons?: string[]; window_days?: number; filings?: number;
  min_sample?: number; label?: string;
  by_kind?: Array<{kind: string; words: string; filings: number; newest_at: string | null; next_1: KindStat; next_3: KindStat}>;
}
export interface KindRow {
  kind: string; words: string; filings: number; scored: number; next1: string; next3: string; random: string;
  verdict: string; tone: string;
}

/** unavailable (ai off or the store unreadable), empty (no filing resolved to one company is stored), or ok. */
export function eventClassState(body: EventClassBody | null | undefined): {id: 'ok' | 'empty' | 'unavailable'; text: string} {
  if (!body || body.store_status === 'UNAVAILABLE') {
    return {id: 'unavailable', text: `Filing kinds not available · ${body?.reason || 'the AI service did not answer'}`};
  }
  if (body.status === 'EMPTY') return {id: 'empty', text: 'No filing resolved to one company is stored for this window yet'};
  return {id: 'ok', text: (body.reasons || [])[0] || ''};
}

/** One row per kind of filing: how many, how many were scored, the move against the market over the next session and the
 *  next three, the same names on random days, and the verdict in words (only from `min_sample` scored filings). */
export function kindRows(body: EventClassBody | null | undefined): KindRow[] {
  return (body?.by_kind || []).map((k) => ({
    kind: k.kind, words: k.words, filings: k.filings, scored: k.next_1?.n ?? 0,
    next1: k.next_1?.n ? ret(k.next_1.mean) : 'not scored yet', next3: k.next_3?.n ? ret(k.next_3.mean) : 'not scored yet',
    random: k.next_1?.placebo?.n ? ret(k.next_1.placebo.mean) : 'none',
    verdict: VERDICT_WORD[k.next_1?.verdict] || 'Too few to judge', tone: VERDICT_TONE[k.next_1?.verdict] || 'info',
  }));
}

/** The one sentence under the table: the window, the sample rule and what the figures are. */
export function eventClassNote(body: EventClassBody | null | undefined): string {
  const days = body?.window_days ?? 90, min = body?.min_sample ?? 30;
  // short sentences (the on-screen text rule: no sentence of 100 characters or more)
  return [`Official exchange filings of the last ${days} days naming one traded company, by kind.`,
    "Each figure is the company's move against the traded stocks' average,",
    'from the close before the filing to the close of the next session (or the third).',
    `A kind gets a verdict only from ${min} scored filings.`, `${EVENT_CLASS_LABEL}.`].join(' ');
}
