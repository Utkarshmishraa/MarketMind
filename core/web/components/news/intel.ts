// T-3611 step 8 (owner 14 Nov 2026, market intelligence): the plain words of what the AI news store knows beside each
// story (aiad.news.marks via GET /api/broker/news): its category, impact, the official / reported mark, its tone (unknown
// is never neutral), labelled or still pending, its event (articles grouped, corrections apart), an instrument's exposure
// links and the event studies' graded numbers. Pure: no reads, no React. Information only, never a signal.
import {istDateTime} from '@/lib/ist-format';
import {safeHttpUrl} from '@/lib/safe-url';

export interface Marks {
  category?: string; event_type?: string; severity?: string; credibility?: string; official?: boolean; sentiment?: string;
  classified?: string; event_id?: string | null; event_status?: string | null; corrections?: number;
}

export interface MarkView {
  category: string; severity: string; high: boolean; mark: string; official: boolean; tone: string; pending: boolean;
  eventId: string | null; eventStatus: string; corrections: number;
}

export const CATEGORY_WORD: Record<string, string> = {COMPANY: 'Company', MACRO: 'Economy', REGULATORY: 'Regulator',
  ROUTINE: 'Routine filing', UNKNOWN: 'Not classified'};
export const SEVERITY_WORD: Record<string, string> = {HIGH: 'High impact', MEDIUM: 'Medium impact', LOW: 'Low impact',
  UNKNOWN: 'Impact not known'};
const MARK_WORD: Record<string, string> = {OFFICIAL: 'Official source', REPORTED: 'Reported by media',
  UNVERIFIED: 'Unverified report', UNKNOWN: 'Source mark not known'};
const TONE_WORD: Record<string, string> = {POSITIVE: 'Positive', NEGATIVE: 'Negative', MIXED: 'Mixed', NEUTRAL: 'Neutral',
  UNKNOWN: 'Tone not known'};
const STATUS_WORD: Record<string, string> = {DEVELOPING: 'Developing · reports only', CONFIRMED: 'Confirmed by a filing',
  CORRECTED: 'Corrected', CONTRADICTED: 'Denied'};
const ROLE_WORD: Record<string, string> = {PRIMARY: 'First report', REPORT: 'Also reported', CORRECTION: 'Correction',
  CONTRADICTION: 'Denial', REVISION: 'Later version'};

/** The filter choices (the server's mark values; empty = any). */
export const CATEGORY_CHOICES = ['', 'COMPANY', 'MACRO', 'REGULATORY', 'ROUTINE', 'UNKNOWN'] as const;
export const SEVERITY_CHOICES = ['', 'HIGH', 'MEDIUM', 'LOW', 'UNKNOWN'] as const;

export function markView(raw: unknown): MarkView | null {
  if (!raw || typeof raw !== 'object') return null;
  const m = raw as Marks;
  const word = (map: Record<string, string>, v: unknown) => map[String(v || 'UNKNOWN')] || map.UNKNOWN;
  return {category: word(CATEGORY_WORD, m.category), severity: word(SEVERITY_WORD, m.severity), high: m.severity === 'HIGH',
    mark: m.official ? MARK_WORD.OFFICIAL : word(MARK_WORD, m.credibility), official: Boolean(m.official),
    tone: word(TONE_WORD, m.sentiment), pending: m.classified !== 'CLASSIFIED',
    eventId: typeof m.event_id === 'string' && m.event_id ? m.event_id : null,
    eventStatus: m.event_status ? STATUS_WORD[m.event_status] || m.event_status.toLowerCase() : '',
    corrections: Math.max(0, Number(m.corrections) || 0)};
}

/** "Published 14:05 IST · first seen 14:50 IST" (first seen = when MarketMind stored it; never shown as the news time). */
export function timesLine(publishedAt: unknown, firstSeenAt: unknown): string {
  const when = (v: unknown) => (v && Number.isFinite(Date.parse(String(v))) ? `${istDateTime(String(v))} IST` : '');
  const pub = when(publishedAt), seen = when(firstSeenAt);
  return [pub ? `Published ${pub}` : 'Publication time not given', seen ? `first seen ${seen}` : ''].filter(Boolean).join(' · ');
}

/**
 * T-3953 (live 19 Nov 2026: with '30 days' News printed "AI news service unavailable" while the AI page said the model
 * was loaded and answering, and the Feed tile said "OK all read"): why a read shows the older stored headlines instead
 * of the news store's answer, in plain words from the read's own reason; never "AI is off" unless it is, never an
 * error's class name. `short` is the Feed tile's line.
 */
export function storedReadWhy(reason?: string | null): {text: string; short: string} {
  const r = String(reason || '');
  if (/local copy/i.test(r)) return {text: 'Stored news, not refreshed on the local copy', short: 'local copy, not refreshed'};
  if (/AI is off|not configured|unreachable/i.test(r)) return {text: 'AI is off, so the news store was not read', short: 'AI is off'};
  // T-4217: ai's budget per calling service (HTTP 429), said as it is, with the stored headlines that stand in
  if (/slow down/i.test(r)) return {text: 'The AI service asked us to slow down', short: 'AI asked us to slow down'};
  if (/store could not be read/i.test(r))return {text: 'The news store could not answer this read', short: 'store gave no answer'};
  if (/timeout|deadline|timed out/i.test(r)) return {text: 'This news read took too long', short: 'read took too long'};
  return {text: 'The news service gave no usable answer to this read', short: 'no usable answer'};
}

export interface FeedFacts {
  error?: string; total: number; matching: number; items: Array<{marks?: unknown}>;
  freshness?: {status?: string | null; source?: string | null; reason?: string | null; asOf?: string | null} | null;
  filtersOn: boolean;
  /** the index or stock the page is narrowed to (?symbol=), named when it has no stories */
  focus?: string;
}
export type NewsStateId = 'ok' | 'none-found' | 'none-available' | 'source-unavailable' | 'stale' | 'pending';

/**
 * The page's one news state, each said differently (owner 14 Nov): no news FOUND (filters or search matched nothing
 * while stories exist), no news AVAILABLE (the store holds none), the SOURCE unavailable (the AI news service could not
 * be read: stored headlines or nothing), data STALE (the last news run is old), labels PENDING (stories not labelled yet).
 */
export function newsState(f: FeedFacts): {id: NewsStateId; text: string; pending: number} {
  const pending = f.items.filter((i) => markView(i.marks)?.pending).length;
  const fresh = f.freshness || {};
  const pend = pending ? ` · ${pending} not labelled yet` : '';
  if (f.error && !f.items.length) return {id: 'source-unavailable', text: `News source unavailable · ${f.error}`, pending};
  if (fresh.source === 'server-store') {
    const why = storedReadWhy(fresh.reason).text;
    return {id: 'source-unavailable', pending,
      text: `${why} · ${f.items.length ? 'showing older stored headlines only' : 'no stored headlines for this choice'}`};
  }
  if (!f.total && !f.filtersOn) return {id: 'none-available', text: 'No news available yet · the feed has stored none', pending};
  if (f.filtersOn && (!f.total || !f.matching)) {
    // T-4217: the service answered and holds no story for this index or stock in the window: said so, not "no usable answer"
    return {id: 'none-found', text: f.focus ? `No stories for ${f.focus} in this window` : 'No news found for these filters', pending};
  }
  if (fresh.status === 'STALE') {
    const at = fresh.asOf && Number.isFinite(Date.parse(fresh.asOf)) ? ` · last update ${istDateTime(fresh.asOf)} IST` : '';
    return {id: 'stale', text: `News data stale${at}${pend}`, pending};
  }
  if (pending) return {id: 'pending', text: `Labels pending · ${pending} ${pending === 1 ? 'story' : 'stories'} not labelled yet`, pending};
  return {id: 'ok', text: '', pending};
}

export interface EventArticle {
  article_id?: string; revision?: number; role?: string; title?: string | null; url?: string | null; source_id?: string;
  official?: boolean; published_at?: string | null; first_seen_at?: string | null;
}
export interface EventBody {
  store_status?: string; reason?: string; status?: string; confidence?: string; event_type?: string; category?: string;
  subject?: string | null; articles?: EventArticle[]; exposure?: {links?: Array<{entity?: string; path?: string; sign?: string}>} | null;
}

/** One event as its drawer shows it: status, then every article under it (a correction or denial a row of its own). */
export function eventView(body: EventBody | null | undefined) {
  if (!body || body.store_status === 'UNAVAILABLE') {
    return {ok: false as const, text: `Event unavailable · ${body?.reason || 'the AI news service could not be read'}`};
  }
  const rows = (body.articles || []).map((a, i) => ({
    key: `${a.article_id || i}-${a.revision || 1}`, role: ROLE_WORD[String(a.role)] || 'Report',
    correction: a.role === 'CORRECTION' || a.role === 'CONTRADICTION', title: a.title || 'Untitled article',
    link: safeHttpUrl(a.url), mark: a.official ? MARK_WORD.OFFICIAL : 'Media or other source',
    times: timesLine(a.published_at, a.first_seen_at)}));
  const subject = String(body.subject || '').replace(/^(SYM|MACRO):/, '');
  return {ok: true as const, status: STATUS_WORD[String(body.status)] || 'Status not known',
    head: `${CATEGORY_WORD[String(body.category)] || 'Not classified'} event${subject ? ` · ${subject}` : ''}`,
    rows, reaches: (body.exposure?.links || []).map((l) => `${entityWord(l.entity)} · ${pathWord(l.path)}`)};
}

const ENTITY_WORD: Record<string, string> = {'COMMODITY:CRUDE_OIL': 'Crude oil price', 'MACRO:IN_POLICY_RATE': 'RBI policy rate',
  'CURRENCY:USDINR': 'US dollar / rupee'};
export function entityWord(key: unknown): string {
  const k = String(key || '');
  if (ENTITY_WORD[k]) return ENTITY_WORD[k];
  const [kind, name = ''] = k.split(':');
  const plain = name.replace(/_/g, ' ');
  return kind === 'SECTOR' ? `${plain} sector` : plain || 'Unknown';
}
const pathWord = (p: unknown) => (p === 'DIRECT' ? 'direct' : 'indirect');
const SIGN_WORD: Record<string, string> = {POSITIVE: 'moves with it', NEGATIVE: 'moves against it', MIXED: 'mixed effect',
  CONDITIONAL: 'depends on conditions', UNKNOWN: 'direction not established'};

export interface ExposureBody {
  store_status?: string; reason?: string; sector?: string | null;
  links?: Array<{driver?: string; path?: string; sign?: string; via?: string}>;
}
/** An instrument's exposure links in plain lines: what reaches it directly, and through its sector (never its own sign). */
export function exposureLines(body: ExposureBody | null | undefined): {lines: Array<{key: string; text: string; path: string}>; note: string} {
  if (!body || body.store_status === 'UNAVAILABLE') return {lines: [], note: `Exposure links unavailable · ${body?.reason || 'not read'}`};
  const lines = (body.links || []).map((l, i) => {
    const via = String(l.via || '').startsWith('SECTOR:') ? ` · via ${entityWord(l.via)}` : '';
    return {key: `${l.driver}-${i}`, path: String(l.path || ''),
      text: `${entityWord(l.driver)} · ${pathWord(l.path)} · ${SIGN_WORD[String(l.sign || 'UNKNOWN')] || SIGN_WORD.UNKNOWN}${via}`};
  });
  return {lines, note: lines.length ? 'Modelled links, not yet measured' : 'No exposure link is recorded for this instrument'};
}

const GROUP_WORD: Record<string, string> = {OFFICIAL: 'Official news', REPORTED: 'Media reports', HIGH_SEVERITY: 'High-impact news'};
const WINDOW_WORD: Record<string, string> = {'5m': '5 min', '15m': '15 min', '30m': '30 min', '60m': '1 hour', close: 'to the close',
  next_session: 'next session', s3: '3 sessions', s5: '5 sessions'};
const GRADE_WORD: Record<string, string> = {NO_EDGE: 'no edge', SMALL_EDGE: 'small edge', CONFIRMED: 'confirmed edge'};
export const STUDY_LABEL = 'Research · not certified · information only';

interface StudyCell {grade?: string | null; n?: number | null; sessions?: number | null; mean_excess?: number | null}
export interface StudiesBody {state?: string; reason?: string; groups?: Record<string, {windows?: Record<string, StudyCell>}>}

/** The event-study groups an instrument's stories fall in: official or media, and high impact. */
export function studyGroups(marks: Array<MarkView | null>): string[] {
  const got = marks.filter(Boolean) as MarkView[];
  if (!got.length) return [];
  return [...(got.some((m) => m.official) ? ['OFFICIAL'] : []), ...(got.some((m) => !m.official) ? ['REPORTED'] : []),
    ...(got.some((m) => m.high) ? ['HIGH_SEVERITY'] : [])];
}

/** Graded windows only (mean move beyond quiet moments, the grade, the sample); else "not graded yet" with its sample. */
export function studyLines(body: StudiesBody | null | undefined, groups: string[]): string[] {
  if (!body || body.state !== 'OK') return [`Event studies not available · ${body?.reason || 'not read'}`];
  return groups.map((g) => {
    const windows = Object.entries(body.groups?.[g]?.windows || {});
    const graded = windows.filter(([, c]) => c.grade && GRADE_WORD[c.grade]);
    if (!graded.length) {
      const n = Math.max(0, ...windows.map(([, c]) => Number(c.n) || 0));
      return `${GROUP_WORD[g] || g}: not graded yet · ${n} ${n === 1 ? 'event' : 'events'} so far`;
    }
    return graded.slice(0, 3).map(([w, c]) => {
      const pct = typeof c.mean_excess === 'number' ? `${c.mean_excess >= 0 ? '+' : ''}${(c.mean_excess * 100).toFixed(2)}%` : 'n/a';
      return `${GROUP_WORD[g] || g}, ${WINDOW_WORD[w] || w}: ${pct} beyond quiet moments · ${GRADE_WORD[c.grade!]} · ${c.n} events`;
    }).join('\n');
  }).flatMap((t) => t.split('\n'));
}
