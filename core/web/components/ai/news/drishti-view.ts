// T-4119 (owner 19 Nov 2026: judge over the coming days whether Drishti is useful): the plain words of News › Drishti,
// every Drishti measure in one place, from ai's view (GET /api/broker/news/drishti/intelligence, aiad.news.drishti_intel).
// Pure: no reads, no React. The provider's label is context, not a signal; every figure says its sample.
// Owner 19 Nov 2026 ("a black and white theme without proper layouting and displaying details"): the page's figures are
// key-figure tiles with tone colours, the record of each label is one table with the price direction in colour, and the
// stories and companies are readable rows (the tones are the app's one set: lib/ui-core/ui.css).
import {istDateTime} from '@/lib/ist-format';
import {fixed, moveText, NO_VALUE, percentOf, signedNumber} from '@/lib/ui-core/money';
import type {Kpi} from '@/components/ui/KpiStrip';

export const LABEL_LINE = 'Provider label, context not a signal';
export const SENTIMENTS = ['positive', 'negative', 'neutral'] as const;
export type Sentiment = typeof SENTIMENTS[number];
export const SENTIMENT_WORD: Record<Sentiment, string> = {positive: 'Positive', negative: 'Negative', neutral: 'Neutral'};
export const HORIZON_WORD = {next_1: 'Next session', next_3: 'Next 3 sessions'} as const;
type Horizon = keyof typeof HORIZON_WORD;
const HORIZONS = Object.keys(HORIZON_WORD) as Horizon[];
const STATE_WORD: Record<string, string> = {PENDING: 'Not closed yet', NO_PRICE: 'No recorded price yet',
  UNVERIFIED: 'Session not verified', NO_CALENDAR: 'Calendar not available'};

/** A label's chip colour (green / red / calm) and a price move's direction colour (blue up / orange down). */
export const SENTIMENT_TONE: Record<Sentiment, string> = {positive: 'ok', negative: 'crit', neutral: 'info'};
export const moveTone = (v: number | null | undefined): string => (typeof v === 'number' && Number.isFinite(v) && v !== 0 ? (v > 0 ? 'up' : 'down') : 'info');

export interface Summary {n: number; mean: number | null; median: number | null; hit_rate: number | null; up_share?: number | null;
  ci95?: [number, number] | null; hit_ci95?: [number, number] | null}
/** The word the record gives a label (aiad.news.drishti_intel.verdict): EDGE, NO_EDGE, EARLY (too few sessions) or TOO_FEW. */
export interface Verdict {state: 'EDGE' | 'NO_EDGE' | 'EARLY' | 'TOO_FEW'; word: string; n: number; sessions: number}
export interface CategoryBody {category: string; items: number; counts: Record<Sentiment, number>; share: Record<Sentiment, number | null>;
  next_1: Summary & {sessions: number; state: Verdict['state']; word: string}; next_3: Summary & {sessions: number; state: Verdict['state']; word: string}}
export interface Ret {value: number | null; state: string; reason: string | null}
export interface ItemBody {
  key: string; title: string; url?: string | null; publisher?: string; published_at: string; first_seen_at?: string | null;
  sentiment: Sentiment | null; companies: string[]; mentions: string[]; event_session: string | null;
  returns: Array<{symbol: string; next_1: Ret; next_3: Ret}>;
}
export interface DrishtiBody {
  store_status?: string; status?: string; reason?: string; reasons?: string[]; window_days?: number; as_of?: string;
  credits?: number; min_sample?: number; min_sessions?: number;
  sentiment?: {total: number; counts: Record<Sentiment, number>; share: Record<Sentiment, number | null>};
  by_sentiment?: Record<Sentiment, Record<Horizon, Summary & {placebo: Summary}>>;
  regression?: Record<Horizon, {n: number; slope: number | null; t: number | null; r2: number | null}>;
  sample?: {items: number; linked: number; scored_next_1: number; small: boolean; warning: string | null; sessions?: number};
  record?: Partial<Record<Sentiment, Record<Horizon, Verdict>>>;
  by_category?: CategoryBody[];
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
    const why = /client token|not configured|not set up|AI is off/i.test(body?.reason || '') ? 'AI is off, so the news store was not read' : body?.reason;
    return {id: 'unavailable', text: `Drishti view not available · ${why || 'the AI service did not answer'}`};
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
  // enough stories but too few sessions: one session's stories share one market move, so the count overstates the evidence
  const early = !s.small && typeof s.sessions === 'number' && typeof body.min_sessions === 'number' && s.sessions < body.min_sessions;
  if (early) return {small: true, text: `${s.scored_next_1} scored items over only ${s.sessions} sessions: too early to judge; at least ${body.min_sessions} are needed`};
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

/** "Mostly positive 57%" when one label holds more than half of a company's stories, else "Mixed". */
export function moodOf(counts: Record<Sentiment, number>, shares: Record<Sentiment, number | null>): {word: string; tone: string} {
  const top = SENTIMENTS.reduce((a, k) => ((counts[k] || 0) > (counts[a] || 0) ? k : a), SENTIMENTS[0]);
  const s = shares[top];
  if (typeof s === 'number' && s > 0.5) return {word: `Mostly ${top} ${share(s)}`, tone: SENTIMENT_TONE[top]};
  return {word: 'Mixed', tone: 'info'};
}

export interface NameRow {symbol: string; items: number; positive: string; negative: string; neutral: string;
  next1: string; next3: string; n1: number; lastAt: string; sort1: number | null;
  /** the label most of the company's stories carry, with its share, and its colour; the colour of the next-session move */
  mood: {word: string; tone: string}; tone1: string}
export function nameRows(body: DrishtiBody): NameRow[] {
  return (body.per_name || []).map((r) => ({symbol: r.symbol, items: r.items,
    positive: `${r.counts.positive} · ${share(r.share.positive)}`, negative: `${r.counts.negative} · ${share(r.share.negative)}`,
    neutral: `${r.counts.neutral} · ${share(r.share.neutral)}`,
    next1: r.next_1.n ? `${ret(r.next_1.mean)} (n ${r.next_1.n})` : 'no scored items',
    next3: r.next_3.n ? `${ret(r.next_3.mean)} (n ${r.next_3.n})` : 'no scored items',
    n1: r.next_1.n, lastAt: when(r.last_at), sort1: r.next_1.mean, mood: moodOf(r.counts, r.share),
    tone1: moveTone(r.next_1.n ? r.next_1.mean : null)}));
}

export interface Effect {symbol: string; next1: string; next3: string; tone1: string}
export interface ItemRow {key: string; title: string; url: string | null; publisher: string; published: string; time: string;
  sentiment: string; sentimentTone: string; companies: string; names: string[]; session: string; next1: string; next3: string;
  effects: Effect[]; at: number}
/** "18 Nov, 11:00" (IST: the column header says the zone). */
const shortWhen = (v: string | null | undefined) => (v && Number.isFinite(Date.parse(v)) ? istDateTime(v) : 'never');
/** The newest items, every company each names (traded first, then the other names it mentions). */
export function itemRows(body: DrishtiBody): ItemRow[] {
  return (body.items || []).map((i) => {
    const per = (h: Horizon) => (i.returns.length ? i.returns.map((r) => `${r.symbol} ${retCell(r[h])}`).join(' · ')
      : 'no traded company');
    const names = [...i.companies, ...i.mentions.map((m) => `${m} (named)`)];
    return {key: i.key, title: i.title, url: i.url || null, publisher: i.publisher || '', published: when(i.published_at),
      time: shortWhen(i.published_at),
      sentiment: i.sentiment ? SENTIMENT_WORD[i.sentiment] : 'No label', sentimentTone: i.sentiment ? SENTIMENT_TONE[i.sentiment] : 'info',
      companies: names.join(', ') || 'none named', names,
      session: i.event_session || 'not verified', next1: per('next_1'), next3: per('next_3'),
      effects: i.returns.map((r) => ({symbol: r.symbol, next1: retCell(r.next_1), next3: retCell(r.next_3), tone1: moveTone(r.next_1.value)})),
      at: Date.parse(i.published_at) || 0};
  });
}

/** Why some rows have no figure yet ("3 not closed yet"), and the view's own problems. */
export function noteLines(body: DrishtiBody): string[] {
  const out = [...(body.reasons || []).filter((r) => !/no Drishti news is stored/.test(r))];
  if (body.pending) out.push(`${body.pending} ${body.pending === 1 ? 'company return is' : 'company returns are'} not closed yet`);
  return out;
}

/** The strip's key figures: the label shares with their colours, the company reads scored, the newest story, the reads. */
export function kpiList(body: DrishtiBody): Kpi[] {
  const s = body.sentiment, sample = body.sample, f = body.freshness;
  const label = (k: Sentiment): Kpi => ({id: `drishti-${k}`, label: `${SENTIMENT_WORD[k]} stories`, state: SENTIMENT_TONE[k] as Kpi['state'],
    value: s ? share(s.share[k]) : null, change: s ? `${s.counts[k]} of ${s.total}` : undefined,
    help: 'The share of stored stories the provider gave this label. Context, not a signal.',
    ...(s ? {} : {reason: 'No stories stored in this window'})});
  const newest = f?.newest_item_at && Number.isFinite(Date.parse(f.newest_item_at)) ? istDateTime(f.newest_item_at).split(', ') : null;
  return [label('positive'), label('negative'), label('neutral'),
    {id: 'drishti-scored', label: 'Company reads scored', value: sample ? String(sample.scored_next_1) : null,
      change: sample ? (sample.small ? 'too few to judge' : 'next session') : undefined, state: sample?.small ? 'act' : 'ok',
      help: 'Scored on the next session. A story that names two traded companies counts as two reads.',
      ...(sample ? {} : {reason: 'Nothing scored yet'})},
    {id: 'drishti-newest', label: 'Newest story', value: newest ? newest[0] : null, change: newest ? `${newest[1]} IST` : undefined, state: 'info',
      ...(newest ? {} : {reason: 'No story stored yet'})},
    {id: 'drishti-reads', label: 'Provider reads', value: f ? (f.live_switch_on ? 'On' : 'Off') : null, change: '0 credits', state: 'info',
      help: 'Live reads from the provider: on or off. This view costs nothing.'}];
}

export interface MoveCell {text: string; tone: string}
export interface RecordRow {sentiment: Sentiment; word: string; tone: string; next1: MoveCell; next3: MoveCell; hit: string; reads: string;
  random: MoveCell; edge: string; none: boolean; interval: string; verdict: string; verdictTone: string}
const VERDICT_TONE: Record<Verdict['state'], string> = {EDGE: 'ok', NO_EDGE: 'info', EARLY: 'act', TOO_FEW: 'act'};
const sentenceCase = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);
/** "▼ −0.10% to ▲ +0.85%": the 95% interval of a mean return; the dash when there is none. */
const intervalOf = (s: Summary | undefined) => (s?.ci95 ? `${ret(s.ci95[0])} to ${ret(s.ci95[1])}` : NO_VALUE);
const cellOf = (v: number | null | undefined, n: number): MoveCell => (n ? {text: ret(v), tone: moveTone(v)} : {text: 'no scored items', tone: 'info'});
/** One row per label: the return against the market on the next session and the next three, the hit rate and reads behind
 *  it, the same companies on random other days, and the gap to them (what the label itself adds). */
export function recordRows(body: DrishtiBody): RecordRow[] {
  const by = body.by_sentiment;
  if (!by) return [];
  return SENTIMENTS.map((k) => {
    const a = by[k]?.next_1, b = by[k]?.next_3, p = a?.placebo, v = body.record?.[k]?.next_1;
    const n1 = a?.n || 0;
    const gap = n1 && p && p.n && typeof a.mean === 'number' && typeof p.mean === 'number' ? a.mean - p.mean : null;
    return {sentiment: k, word: SENTIMENT_WORD[k], tone: SENTIMENT_TONE[k], none: !n1,
      next1: cellOf(a?.mean, n1), next3: cellOf(b?.mean, b?.n || 0),
      hit: !n1 ? NO_VALUE : a.hit_rate === null ? `up ${share(a.up_share)}` : share(a.hit_rate),
      reads: String(n1), random: p && p.n ? cellOf(p.mean, p.n) : {text: 'none', tone: 'info'},
      edge: gap === null ? NO_VALUE : `${ret(gap)} over random days`, interval: intervalOf(a),
      verdict: k === 'neutral' ? 'No direction to judge' : v ? sentenceCase(v.word) : 'Not judged yet',
      verdictTone: v ? VERDICT_TONE[v.state] : 'info'};
  });
}

export interface FitTile {key: string; label: string; value: string | null; unit: string; foot: string; tone: string}
/** T-4312 (live: t 2.84, R² 0.024 over 332 reads must read 'Weak'): a link is called clear only when t is above 2 and the
 *  label explains at least this share of the moves (Cohen's 'medium' effect for R², 0.13: Statistical Power Analysis for the
 *  Behavioral Sciences, 1988). A reading word for this page, no trading value. */
export const FIT_CLEAR_R2 = 0.13;
/** The straight-line fit as two key figures: the slope per label step, with t, R² and the reads under it. */
export function fitTiles(body: DrishtiBody): FitTile[] {
  const r = body.regression;
  if (!r) return [];
  return HORIZONS.map((h) => {
    const f = r[h];
    if (!f || f.slope === null) return {key: h, label: HORIZON_WORD[h], value: null, unit: '', foot: `not enough items (n ${f?.n ?? 0})`, tone: 'calm'};
    return {key: h, label: HORIZON_WORD[h], value: signedNumber(f.slope * 100, 2, '%'), unit: 'per label step',
      // T-4312 (4): plain words, not 't 2.84 · R² 0.024': the page's own rule (t above 2 = a clear link), the share of the moves
      // the label explains, and the company reads behind it
      foot: `${f.t !== null && Math.abs(f.t) > 2 && (f.r2 ?? 0) >= FIT_CLEAR_R2 ? 'Clear link' : 'Weak'} · explains ${f.r2 === null ? NO_VALUE : `${fixed(f.r2 * 100, 1)}%`} of the moves · ${f.n} reads`, tone: 'calm'};
  });
}

export interface CategoryRow {category: string; stories: number; labels: string; reads: string; next1: MoveCell; next3: MoveCell;
  hit: string; interval: string; verdict: string; verdictTone: string; sort1: number | null}
/** Research: for each provider category of story, what its labelled stories were followed by. The move is SIGNED: a positive
 *  label followed by a rise, or a negative one by a fall, is above zero (the label was right). Neutral stories have no
 *  direction: they are counted in the labels, never measured. */
export function categoryRows(body: DrishtiBody): CategoryRow[] {
  return (body.by_category || []).map((c) => {
    const a = c.next_1, b = c.next_3;
    return {category: c.category, stories: c.items,
      labels: `${c.counts.positive} positive · ${c.counts.negative} negative · ${c.counts.neutral} neutral`,
      reads: String(a.n), next1: cellOf(a.mean, a.n), next3: cellOf(b.mean, b.n),
      hit: a.n ? share(a.hit_rate) : NO_VALUE, interval: a.n ? intervalOf(a) : NO_VALUE,
      verdict: sentenceCase(a.word), verdictTone: VERDICT_TONE[a.state], sort1: a.mean};
  });
}
