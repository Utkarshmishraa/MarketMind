// T-4119 (owner 19 Nov 2026: judge over the coming days whether Drishti is useful): the plain words of News › Drishti,
// every Drishti measure in one place, from ai's view (GET /api/broker/news/drishti/intelligence, aiad.news.drishti_intel).
// Pure: no reads, no React. The provider's label is context, not a signal; every figure says its sample.
import {istDateTime} from '@/lib/ist-format';
import {fixed, moveText, NO_VALUE, percentOf, signedNumber} from '@/lib/ui-core/money';

export const LABEL_LINE = 'Provider label, context not a signal';
export const SENTIMENTS = ['positive', 'negative', 'neutral'] as const;
export type Sentiment = typeof SENTIMENTS[number];
export const SENTIMENT_WORD: Record<Sentiment, string> = {positive: 'Positive', negative: 'Negative', neutral: 'Neutral'};
export const HORIZON_WORD = {next_1: 'Next session', next_3: 'Next 3 sessions'} as const;
type Horizon = keyof typeof HORIZON_WORD;
const HORIZONS = Object.keys(HORIZON_WORD) as Horizon[];
const STATE_WORD: Record<string, string> = {PENDING: 'Not closed yet', NO_PRICE: 'No recorded price yet',
  UNVERIFIED: 'Session not verified', NO_CALENDAR: 'Calendar not available'};

export interface Summary {n: number; mean: number | null; median: number | null; hit_rate: number | null; up_share?: number | null}
export interface Ret {value: number | null; state: string; reason: string | null}
export interface ItemBody {
  key: string; title: string; url?: string | null; publisher?: string; published_at: string; first_seen_at?: string | null;
  sentiment: Sentiment | null; companies: string[]; mentions: string[]; event_session: string | null;
  returns: Array<{symbol: string; next_1: Ret; next_3: Ret}>;
}
export interface DrishtiBody {
  store_status?: string; status?: string; reason?: string; reasons?: string[]; window_days?: number; as_of?: string;
  credits?: number; min_sample?: number;
  sentiment?: {total: number; counts: Record<Sentiment, number>; share: Record<Sentiment, number | null>};
  by_sentiment?: Record<Sentiment, Record<Horizon, Summary & {placebo: Summary}>>;
  regression?: Record<Horizon, {n: number; slope: number | null; t: number | null; r2: number | null}>;
  sample?: {items: number; linked: number; scored_next_1: number; small: boolean; warning: string | null};
  per_name?: Array<{symbol: string; items: number; counts: Record<Sentiment, number>; share: Record<Sentiment, number | null>;
    last_at: string; next_1: Summary; next_3: Summary}>;
  items?: ItemBody[]; pending?: number;
  freshness?: {newest_item_at: string | null; newest_first_seen_at: string | null; last_checked_at: string | null;
    last_check: Record<string, number>; live_switch_on: boolean};
}

export interface Row {label: string; value: string}

/** An abnormal return (0.0123) as "▲ +1.23%"; a share as "52%"; a missing figure as the dash. */
export const ret = (v: number | null | undefined) => (typeof v === 'number' && Number.isFinite(v) ? moveText(v * 100, 2) : NO_VALUE);
const share = (v: number | null | undefined) => percentOf(v);
const when = (v: string | null | undefined) => (v && Number.isFinite(Date.parse(v)) ? `${istDateTime(v)} IST` : 'never');

/** The page's one state: unavailable (ai off or the store unreadable), empty (no Drishti news stored), or ok. */
export function viewState(body: DrishtiBody | null | undefined): {id: 'ok' | 'empty' | 'unavailable'; text: string} {
  if (!body || body.store_status === 'UNAVAILABLE') {
    return {id: 'unavailable', text: `Drishti view not available · ${body?.reason || 'the AI service did not answer'}`};
  }
  if (body.status === 'EMPTY') {
    return {id: 'empty', text: 'No Drishti news stored for this window yet · the live switch is off, or nothing was loaded'};
  }
  return {id: 'ok', text: ''};
}

/** Label shares: "Positive 40% (12)" per label, of n items. */
export function shareRows(body: DrishtiBody): Row[] {
  const s = body.sentiment;
  if (!s) return [];
  return [...SENTIMENTS.map((k) => ({label: SENTIMENT_WORD[k], value: `${share(s.share[k])} (${s.counts[k]})`})),
    {label: 'Items', value: String(s.total)}];
}

/** The sample line: the warning when too few items are scored, else "n scored items". */
export function sampleLine(body: DrishtiBody): {small: boolean; text: string} {
  const s = body.sample;
  if (!s) return {small: true, text: 'No scored items'};
  return {small: s.small, text: s.warning || `${s.scored_next_1} scored items (next session)`};
}

/** By label and horizon: n, mean, median, hit rate, and the same names on random other days (placebo). */
export function labelRows(body: DrishtiBody, horizon: Horizon): Array<Row & {sentiment: Sentiment}> {
  const by = body.by_sentiment;
  if (!by) return [];
  return SENTIMENTS.map((k) => {
    const s = by[k]?.[horizon];
    if (!s || !s.n) return {sentiment: k, label: SENTIMENT_WORD[k], value: 'no scored items'};
    const hit = s.hit_rate === null ? `up ${share(s.up_share)}` : `hit ${share(s.hit_rate)}`;
    const p = s.placebo;
    const placebo = p && p.n ? `random days ${ret(p.mean)} (n ${p.n})` : 'random days: none';
    return {sentiment: k, label: SENTIMENT_WORD[k],
      value: `mean ${ret(s.mean)} · median ${ret(s.median)} · ${hit} · n ${s.n} · ${placebo}`};
  });
}

/** The straight-line fit of abnormal return on the label score (+1 / 0 / −1): slope per step, t, R², n. */
export function fitRows(body: DrishtiBody): Row[] {
  const r = body.regression;
  if (!r) return [];
  return HORIZONS.map((h) => {
    const f = r[h];
    if (!f || f.slope === null) return {label: HORIZON_WORD[h], value: `not enough items (n ${f?.n ?? 0})`};
    return {label: HORIZON_WORD[h], value: `slope ${signedNumber(f.slope * 100, 2, '%')} per label step · t ${
      f.t === null ? NO_VALUE : fixed(f.t, 2)} · R² ${f.r2 === null ? NO_VALUE : fixed(f.r2, 3)} · n ${f.n}`};
  });
}

/** Freshness: the newest item, when it was first seen, the last Drishti check, the live switch. */
export function freshnessRows(body: DrishtiBody): Row[] {
  const f = body.freshness;
  if (!f) return [];
  const check = Object.entries(f.last_check || {}).map(([k, v]) => `${v} ${k.toLowerCase().replace('_', ' ')}`).join(', ');
  return [{label: 'Newest item', value: when(f.newest_item_at)},
    {label: 'First seen', value: when(f.newest_first_seen_at)},
    {label: 'Last checked', value: f.last_checked_at ? `${when(f.last_checked_at)}${check ? ` · ${check}` : ''}` : 'never (saved answers only)'},
    {label: 'Live reads', value: f.live_switch_on ? 'On' : 'Off'},
    {label: 'Cost of this view', value: '0 credits'}];
}

/** One return cell: the figure, or why it is missing in plain words. */
export function retCell(r: Ret | undefined): string {
  if (!r) return NO_VALUE;
  return r.value !== null ? ret(r.value) : STATE_WORD[r.state] || 'Not available';
}

export interface NameRow {symbol: string; items: number; positive: string; negative: string; neutral: string;
  next1: string; next3: string; n1: number; lastAt: string; sort1: number | null}
export function nameRows(body: DrishtiBody): NameRow[] {
  return (body.per_name || []).map((r) => ({symbol: r.symbol, items: r.items,
    positive: `${r.counts.positive} · ${share(r.share.positive)}`, negative: `${r.counts.negative} · ${share(r.share.negative)}`,
    neutral: `${r.counts.neutral} · ${share(r.share.neutral)}`,
    next1: r.next_1.n ? `${ret(r.next_1.mean)} (n ${r.next_1.n})` : 'no scored items',
    next3: r.next_3.n ? `${ret(r.next_3.mean)} (n ${r.next_3.n})` : 'no scored items',
    n1: r.next_1.n, lastAt: when(r.last_at), sort1: r.next_1.mean}));
}

export interface ItemRow {key: string; title: string; url: string | null; publisher: string; published: string;
  sentiment: string; companies: string; session: string; next1: string; next3: string}
/** The newest items, every company each names (traded first, then the other names it mentions). */
export function itemRows(body: DrishtiBody): ItemRow[] {
  return (body.items || []).map((i) => {
    const per = (h: Horizon) => (i.returns.length ? i.returns.map((r) => `${r.symbol} ${retCell(r[h])}`).join(' · ')
      : 'no traded company');
    return {key: i.key, title: i.title, url: i.url || null, publisher: i.publisher || '', published: when(i.published_at),
      sentiment: i.sentiment ? SENTIMENT_WORD[i.sentiment] : 'No label',
      companies: [...i.companies, ...i.mentions.map((m) => `${m} (named)`)].join(', ') || 'none named',
      session: i.event_session || 'not verified', next1: per('next_1'), next3: per('next_3')};
  });
}

/** Why some rows have no figure yet ("3 not closed yet"), and the view's own problems. */
export function noteLines(body: DrishtiBody): string[] {
  const out = [...(body.reasons || []).filter((r) => !/no Drishti news is stored/.test(r))];
  if (body.pending) out.push(`${body.pending} ${body.pending === 1 ? 'company return is' : 'company returns are'} not closed yet`);
  return out;
}
