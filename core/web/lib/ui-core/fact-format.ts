// T-1512 (owner, 23 Oct 22:20: "data in the card details seems like a dump with no proper display format and plain text
// all across"): the ONE card-detail formatter for the Desk and the web. A card shows facts as rows of
// {label, value, unit, tone, hint} in the normal proportional font: the label in words, the value as a short phrase or
// sentence (codes said in words through the shared plain-words map, status words in sentence case, numbers grouped
// en-IN with ₹ and %, no '·'-joined dumps), the tone from the shared tokens (crit / act / info, calm for a normal
// state) and the model's raw text kept as the hint (tooltip). AI text is parsed into simple blocks (paragraphs, bold,
// lists) that the caller renders as text nodes: no raw HTML is ever rendered.
// Shared like the rest of lib/ui-core: the web imports it; the Desk loads it as /ui-core/fact-format.js and a module
// script hands it to the classic Desk scripts as MIA_FACTS. Pure (no DOM, no fetch); its only import is the plain-words
// map next to it. Display only: it never changes a status value, a trading value or a rule.
import {CODES, plainText} from './plain-words.js';

// Status words a server or the Desk model writes in capitals, said in sentence case. Only these words change: tickers,
// contract names, SHADOW, SIMULATED / TEST labels, CE / PE, BUY / SELL, OI, LTP, GTT, ATR, VIX and other acronyms keep
// their capitals (they are names, not shouting).
type Words = Record<string, string>;
const CODE_WORDS = CODES as Words;
export type Fact = {label: string; value: string; unit: string; tone: string; hint: unknown};
export type Part = {text: string; bold: boolean};
export type Block = {type: string; parts?: Part[]; items?: Part[][]};

export const STATUS_WORDS: Readonly<Words> = Object.freeze({
  UNAVAILABLE: 'not available', UNKNOWN: 'unknown', UNPROVEN: 'not proven', MODELLED: 'modelled', HOLD: 'held back',
  HELD: 'held', PASS: 'passed', PASSED: 'passed', FAIL: 'failed', FAILED: 'failed', BLOCK: 'blocked', BLOCKED: 'blocked',
  INCOMPLETE: 'incomplete', NONE: 'none', SHOWN: 'shown', LOSES: 'loses', MONEY: 'money', CHASE: 'chasing', THIN: 'thin',
  ADVISORY: 'advisory', REJECTED: 'rejected', LAPSED: 'lapsed', APPROVED: 'approved', ENTERED: 'entered', NOT: 'not',
  EXPIRED: 'expired', INVALID: 'invalid', NEW: 'new', IDEA: 'idea', TARGET: 'target', HIT: 'hit', STOP: 'stop',
  STOPPED: 'stopped', FIRST: 'first', BEFORE: 'before', AFTER: 'after', MOVED: 'moved', TRAILING: 'trailing',
  TRAILED: 'trailed', REACHED: 'reached', OPEN: 'open', CLOSED: 'closed', WAITING: 'waiting', ACTIVE: 'active',
  RUNNING: 'running', PENDING: 'pending', APPROACHING: 'approaching', WATCHLIST: 'watch list', INFORMATION: 'information',
  ONLY: 'only', CONDITION: 'condition', CLEARED: 'cleared', STALE: 'stale', LOADING: 'loading', EXIT: 'exit',
  PARTIAL: 'partial', ENTRY: 'entry', MISSED: 'missed', CANCELLED: 'cancelled', SKIPPED: 'skipped', EDGE: 'edge',
  MEASURED: 'measured', CHANCE: 'chance', ABOVE: 'above', BELOW: 'below', INSUFFICIENT: 'insufficient', SAMPLE: 'sample',
  INCONCLUSIVE: 'inconclusive', NEGATIVE: 'negative', POSITIVE: 'positive', ENFORCE: 'enforce', ENFORCED: 'enforced',
  OBSERVE: 'observe', MATCH: 'match', YOUR: 'your', DECISION: 'decision', ENDED: 'ended', DECIDE: 'decide', TRACKED: 'tracked', NOW: 'now', 'RULE-MATCH': 'rule match', REVIEW: 'review', UNRESOLVED: 'unresolved',
});
const STATUS_RX = /\b[A-Z]{2,}(?:-[A-Z]+)*\b/g;
// a code the model already turned into spaced capitals ('T1 BEFORE STOP' from T1_BEFORE_STOP) is looked up again
const SPACED_CODE_RX = /^[A-Z][A-Z0-9]*(?: [A-Z0-9]+)+$/;

const NF_WHOLE = new Intl.NumberFormat('en-IN', {maximumFractionDigits: 0});
const NF_2 = new Intl.NumberFormat('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const NF_MAX2 = new Intl.NumberFormat('en-IN', {maximumFractionDigits: 2});
const finite = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

/** Capital letter at the start of a phrase that begins with a lower-case word (a ticker or a number stays as it is). */
function sentenceCase(s: unknown): string {
  const t = String(s ?? '');
  // a word, not an identifier: 'fixture positions' -> 'Fixture positions', 'ai.knowledge.documents' stays as it is
  return /^[a-z]+(?=[\s,:;)\-]|$)/.test(t) ? t.charAt(0).toUpperCase() + t.slice(1) : t;
}
/** Status words in capitals -> words ('HOLD' -> 'held back', 'edge NONE SHOWN' -> 'edge none shown'). */
export function statusText(s: unknown): string {
  return String(s ?? '').replace(STATUS_RX, w => STATUS_WORDS[w] ?? w);
}
/** Numbers a trader reads at a glance: bare counts of 5+ digits and rupee amounts grouped en-IN (29279 -> 29,279,
 *  ₹12500 -> ₹12,500), a minus sign before ₹, '/lot' as 'per lot', '1.5 %' as '1.5%'. Strikes before CE / PE, times,
 *  dates and contract symbols are left alone. */
export function groupNumbers(s: unknown): string {
  return String(s ?? '')
    .replace(/(^|[\s(=:,])-₹/g, '$1−₹')
    .replace(/₹(\d{4,})(\.\d+)?(?![\d,])/g, (_, a, b) => `₹${NF_WHOLE.format(Number(a))}${b || ''}`)
    .replace(/(^|[\s(=:,])(\d{5,})(?![\d,.\w:/-]|\s?(?:CE|PE)\b)/g, (_, pre, a) => `${pre}${NF_WHOLE.format(Number(a))}`)
    .replace(/(\d) %/g, '$1%')
    .replace(/\s*\/\s*lot\b/g, ' per lot');
}
const DT_HM = new Intl.DateTimeFormat('en-IN', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
const DT_DAY = new Intl.DateTimeFormat('en-CA', {timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit'});
const DT_DM = new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short'});
/** An ISO time as the trader's clock: "15:14 IST" today, "22 Oct 15:14 IST" on another day (IST). */
export function isoText(iso: unknown, now: number = Date.now()): string {
  const d = new Date(iso as string);
  if (!Number.isFinite(d.getTime())) return String(iso);
  return DT_DAY.format(d) === DT_DAY.format(new Date(now)) ? `${DT_HM.format(d)} IST` : `${DT_DM.format(d)} ${DT_HM.format(d)} IST`;
}
/** A duration in seconds in words: 45 s, 12 min, 6 h 45 min, 3 d 2 h. */
export function durationWords(seconds: unknown): string {
  const s = Math.max(0, Math.round(Number(seconds)));
  if (s < 60) return `${s} s`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  if (h < 48) return `${h} h${m % 60 ? ` ${m % 60} min` : ''}`;
  return `${Math.floor(h / 24)} d${h % 24 ? ` ${h % 24} h` : ''}`;
}
const ISO_RX = /\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?\b/g;
/** Machine text a trader should never read: ISO times, '24327 s old', rule ids 'equity-breakout-v1@3f2a…', log
 *  truncation markers and long container / hash ids. */
export function machineText(s: unknown, now?: number): string {
  return String(s ?? '')
    .replace(ISO_RX, m => isoText(m, now))
    .replace(/\b(\d{3,}) ?s (old|ago|late)\b/g, (_, n, w) => `${durationWords(n)} ${w}`)
    .replace(/\b([a-z]+(?:-[a-z0-9]+)*)-v(\d+)(?:@\S+)?/g, (_, id, v) => `${id.replace(/-/g, ' ')} (version ${v})`)
    .replace(/\[truncated (\d+) chars?\]/g, (_, n) => `(${NF_WHOLE.format(Number(n))} more characters not shown)`)
    .replace(/\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{12,64}\b/g, 'a container');
}
/** A sentence for a '·'-joined dump: the parts become one phrase list ("a · b · c" -> "a, b, c"). */
export function joinParts(s: unknown): string {
  return String(s ?? '').replace(/\s*·\s*/g, ', ').replace(/,\s*,/g, ',').replace(/^,\s*|,\s*$/g, '');
}
/**
 * One fact value as a trader reads it: internal codes in words (plain-words map), status words in sentence case,
 * numbers grouped, '·' dumps as a phrase list and a capital at the start. "UNAVAILABLE (no server sizing)" ->
 * "Not available: no server sizing". A number is formatted with its unit (₹ amounts grouped, 2 decimals for prices).
 */
export function factValue(raw: unknown, unit?: string, now?: number): string {
  if (raw === null || raw === undefined || raw === '') return 'Not available';
  if (finite(raw)) return numberText(raw, unit);
  let s = machineText(String(raw).trim(), now);
  if (SPACED_CODE_RX.test(s) && CODE_WORDS[s.replace(/ /g, '_')]) s = CODE_WORDS[s.replace(/ /g, '_')];
  s = plainText(s);
  s = statusText(s);
  s = groupNumbers(s);
  s = joinParts(s);
  s = s.replace(/\bnot in this payload\b/g, 'not sent with this card');
  s = s.replace(/^not available\s*\((.*)\)$/i, 'not available: $1').replace(/^unknown\s*\((.*)\)$/i, 'unknown: $1');
  return sentenceCase(s.replace(/\s{2,}/g, ' ').trim());
}
/** A number with its unit: '₹' (grouped, whole rupees from 100 up), '%' (one decimal), 'price' (2 decimals), else as is. */
export function numberText(v: unknown, unit?: string): string {
  if (!finite(v)) return 'Not available';
  const sign = v < 0 ? '−' : '';
  const a = Math.abs(v);
  if (unit === '₹' || unit === 'rupees') return `${sign}₹${Math.abs(a) >= 100 ? NF_WHOLE.format(a) : NF_MAX2.format(a)}`;
  if (unit === '%') return `${sign}${a.toFixed(1)}%`;
  if (unit === 'price') return `${sign}${NF_2.format(a)}`;
  return `${sign}${NF_MAX2.format(a)}${unit ? ` ${unit}` : ''}`;
}
/** A label in words with a capital first letter ('stop_atr' -> 'Stop distance (ATR multiple)', 'Quality checks' as is). */
export function factLabel(raw: unknown): string {
  return sentenceCase(statusText(plainText(String(raw ?? '').trim())).replace(/_/g, ' '));
}
const TONES = new Set(['crit', 'act', 'info', 'calm', 'up', 'down', 'ok', 'dec', 'stale']);
/** The fact-row model: {label, value, unit, tone, hint}. tone '' / unknown -> 'calm'; hint = the raw text when it changed. */
export function fact({label, value, unit, tone, hint}: {label?: unknown; value?: unknown; unit?: string; tone?: string; hint?: unknown} = {}): Fact {
  const v = factValue(value, unit);
  const raw = typeof value === 'string' ? value : '';
  return {label: factLabel(label), value: v, unit: unit || '',
    tone: TONES.has(tone as string) ? (tone as string) : 'calm', hint: hint !== undefined ? hint : raw && raw !== v ? raw : ''};
}
/** Key-value data (an object or [key, value] pairs) as fact rows: words for keys, numbers grouped, booleans as yes / no,
 *  nested objects flattened one level ("Limits: minimum OI"). `skip` drops keys (ids, raw blobs). */
export function factsFrom(data: unknown, {skip = [], labels = {}}: {skip?: readonly string[]; labels?: Words} = {}): Fact[] {
  const pairs: Array<[string, unknown]> = Array.isArray(data) ? data : Object.entries((data || {}) as Record<string, unknown>);
  const out: Fact[] = [];
  const one = (k: string, v: unknown, prefix: string): void => {
    if (skip.includes(k) || v === undefined || typeof v === 'function') return;
    const label = labels[k] || (prefix ? `${factLabel(prefix)}: ${plainText(String(k)).replace(/_/g, ' ')}` : k);
    if (v && typeof v === 'object' && !Array.isArray(v)) {
      if (!prefix) { for (const [k2, v2] of Object.entries(v)) one(k2, v2, k); }
      return;
    }
    const value = typeof v === 'boolean' ? (v ? 'yes' : 'no') : Array.isArray(v) ? v.map(x => (x && typeof x === 'object' ? '' : String(x))).filter(Boolean).join(', ') : v;
    out.push(fact({label, value}));
  };
  for (const [k, v] of pairs) one(k, v, '');
  return out;
}
/** T-3965 (live 17 Nov: 'Change: 13 of 371', 'Change: 1 in 20'): the tile's second figure is named by what it is. A
 *  signed move is a change, "N of M" a count, "N in M" a share, anything else is a detail. */
export function changeLabel(change: unknown): string {
  const s = String(change ?? '').trim();
  if (/^[+\-−±▲▼↑↓]\s*[\d₹.]/.test(s)) return 'Change';
  if (/^[\d,.]+\s+of\s+[\d,.]+/i.test(s)) return 'Count';
  if (/^[\d,.]+\s+in\s+[\d,.]+/i.test(s)) return 'Share';
  return 'Detail';
}
/** The facts of a KPI's drawer (web KpiStrip and Desk ui-kpi.js render the same rows): change, why it is not available,
 *  what it is, its source and when it was true. `view` = kpiView() of the KPI ({tone, exact, ageText}). */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function kpiBasisFacts(kpi: Record<string, any> | null | undefined, view: Record<string, any> = {}): Array<Fact & {key: string}> {
  const k = kpi || {}, rows: Array<Fact & {key: string}> = [];
  const add = (key: string, label: string, value: unknown, tone?: string, hint?: unknown) => { if (value !== undefined && value !== null && value !== '') rows.push({key, ...fact({label, value, tone, hint})}); };
  add('change', changeLabel(k.change), k.change, view.tone && view.tone !== 'info' ? view.tone : 'calm');
  add('reason', 'Why', k.reason, 'act');
  add('help', 'What it is', k.help);
  add('source', 'Source', k.source || 'not stated', 'calm', k.source && plainText(k.source) !== k.source ? k.source : '');
  add('asof', 'As of', String(view.exact || 'time not known').replace(/^updated\s+/i, ''));
  add('age', 'Age', view.ageText, view.ageText ? 'act' : 'calm');
  return rows;
}
/** T-2357 (owner screenshot 30 Oct: "https://archives.nseindia.com/content/indices/csv" as a source line): a source
 *  that is a web address reads as its publisher's file in words; the caller keeps the address in a title. */
const SOURCE_URLS: Array<[RegExp, string]> = [
  [/^https?:\/\/(?:www\.|archives\.)?nseindia\.com\/content\/indices\//i, 'NSE indices file'],
  [/^https?:\/\/(?:www\.|archives\.)?nseindia\.com(?:\/|$)/i, 'NSE website'],
];
function urlWords(s: string): string | null {
  if (!/^https?:\/\//i.test(s)) return null;
  const hit = SOURCE_URLS.find(([rx]) => rx.test(s));
  if (hit) return hit[1];
  try { return `${new URL(s).hostname.replace(/^www\./, '')} website`; } catch { return 'web address'; }
}
/** T-1943: where a fact came from, in words ("KITE_CLOSED" -> "Kite, last values at the close"; a config file in
 *  words; a web address as its publisher, T-2357); never empty. */
export function sourceWords(source: unknown): string {
  const s = String(source ?? '').trim();
  if (!s) return 'source not stated';
  const url = urlWords(s);
  if (url) return url;
  return CODE_WORDS[s] ?? plainText(s.replace(/\s*\(([^)]*)\)\s*$/, (m, inner) => (CODE_WORDS[inner] ? ` (${CODE_WORDS[inner]})` : m)));
}
const SESSION_DATE_RX = /session date (\d{4}-\d{2}-\d{2})/;
/** T-1943: when a fact was true, as the trader's clock ("15:14 IST", "28 Oct 15:14 IST"); a stored daily value with no
 *  time is "close of 28 Oct"; anything else (missing, "UNAVAILABLE (...)") is "not read yet". Never a raw code. */
export function stampWords(asOf: unknown, now: number = Date.now()): string {
  if (asOf === null || asOf === undefined || asOf === '') return 'not read yet';
  const s = String(asOf);
  const iso = s.match(ISO_RX);
  if (iso) return isoText(iso[0], now);
  const day = s.match(SESSION_DATE_RX);
  if (day) return `close of ${DT_DM.format(new Date(`${day[1]}T10:00:00Z`))}`;
  return 'not read yet';
}
/**
 * T-1943 (owner 26 Oct, live 29 Oct: drawers of raw rows, "as of UNAVAILABLE"): one fact as a KPI tile
 * {key, label, value, unit, foot, tone}: the value in words (null = not available, the reason goes in the foot), the
 * foot "source · as of time" in words. The web's StatTile grid (components/ui/FactTiles) renders it.
 */
export type FactTileInput = {key?: string; label?: unknown; value?: unknown; unit?: string; source?: unknown; asOf?: unknown; stale?: unknown;
  reason?: unknown; tone?: string};
export function factTile({key, label, value, unit, source, asOf, stale, reason, tone}: FactTileInput = {}, now: number = Date.now()) {
  const missing = value === null || value === undefined || value === '';
  const shown = missing ? null : finite(value) ? numberText(value, unit === 'price' ? 'price' : undefined) : factValue(value);
  const why = missing ? `Not available: ${factValue(reason || 'not sent').replace(/^Not available:?\s*/i, '').replace(/^./, c => c.toLowerCase())}` : '';
  const when = `as of ${stampWords(asOf, now)}`;
  const foot = [why, source !== undefined ? sourceWords(source) : '', asOf !== undefined ? when : '', stale ? 'older than the session' : '']
    .filter(Boolean).join(' · ');
  return {key: key || String(label), label: factLabel(label), value: shown, unit: !missing && unit && unit !== 'price' ? unit : '',
    foot, tone: TONES.has(tone as string) ? (tone as string) : stale ? 'stale' : 'calm'};
}
/** The 2-4 facts a collapsed card shows and the rest under small headings: groupOf(row) names a row's heading. */
type Keyed = {key?: unknown; label?: unknown};
export function splitFacts<R extends Keyed>(rows: readonly R[] | null | undefined, {face = [], max = 4, groupOf = () => 'More facts'}: {face?: readonly R[]; max?: number;
  groupOf?: (row: R) => string | null | undefined} = {}): {face: R[]; groups: Array<{title: string; rows: R[]}>} {
  const list = rows || [];
  const front = (face.length ? face : list).slice(0, max);
  const inFront = new Set(front.map(r => r.key ?? r.label));
  const groups: Array<{title: string; rows: R[]}> = [];
  for (const r of list) {
    if (inFront.has(r.key ?? r.label)) continue;
    const title = groupOf(r) || 'More facts';
    let g = groups.find(x => x.title === title);
    if (!g) { g = {title, rows: []}; groups.push(g); }
    g.rows.push(r);
  }
  return {face: front, groups};
}

// ── simple, safe markdown for AI text ───────────────────────────────────────────────────────────────────────────────
// Paragraphs, **bold** / __bold__, "- " / "* " / "• " lists, "1. " lists and "#" headings (bold lines). Emphasis
// markers, inline code ticks and link syntax are dropped to their text. Nothing is HTML: the caller makes text nodes,
// so a "<script>" in the text shows as those characters.
function inline(text: unknown): Part[] {
  const parts: Part[] = [];
  const s = String(text).replace(/\[([^\]]+)\]\([^)]*\)/g, '$1').replace(/`([^`]*)`/g, '$1');
  const rx = /\*\*([^*]+?)\*\*|__([^_]+?)__/g;
  let at = 0;
  for (let m = rx.exec(s); m; m = rx.exec(s)) {
    if (m.index > at) parts.push({text: s.slice(at, m.index), bold: false});
    parts.push({text: m[1] ?? m[2], bold: true});
    at = m.index + m[0].length;
  }
  if (at < s.length) parts.push({text: s.slice(at), bold: false});
  // stray markers that opened no pair (a lone '**' or '*emphasis*') leave no symbol behind
  return parts.map(p => ({...p, text: p.text.replace(/\*\*|__/g, '').replace(/(^|[\s(])\*(\S[^*]*?)\*(?=[\s.,;:)!?]|$)/g, '$1$2').replace(/(^|[\s(])_(\S[^_]*?)_(?=[\s.,;:)!?]|$)/g, '$1$2')}))
    .filter(p => p.text);
}
/** AI text -> blocks: [{type: 'p' | 'h', parts}, {type: 'ul' | 'ol', items: [parts]}]; parts = [{text, bold}]. */
export function markdownBlocks(text: unknown): Block[] {
  const blocks: Block[] = [];
  let para: string[] = [];
  const flush = () => { if (para.length) { blocks.push({type: 'p', parts: inline(para.join(' '))}); para = []; } };
  for (const line of String(text ?? '').replace(/\r\n?/g, '\n').split('\n')) {
    const t = line.trim();
    if (!t) { flush(); continue; }
    const h = /^#{1,6}\s+(.*)$/.exec(t);
    const ul = /^[-*•]\s+(.*)$/.exec(t);
    const ol = /^\d{1,2}[.)]\s+(.*)$/.exec(t);
    if (h) { flush(); blocks.push({type: 'h', parts: inline(h[1]).map(p => ({...p, bold: true}))}); continue; }
    if (ul || ol) {
      flush();
      const type = ul ? 'ul' : 'ol';
      const last = blocks[blocks.length - 1];
      const item = inline((ul || ol)?.[1]);
      if (last && last.type === type) (last.items as Part[][]).push(item); else blocks.push({type, items: [item]});
      continue;
    }
    para.push(t);
  }
  flush();
  return blocks.filter(b => (b.parts ? b.parts.length : (b.items as Part[][]).length));
}
/** The same text with no markdown symbols (a tooltip, a one-line status). */
export function markdownPlain(text: unknown): string {
  return markdownBlocks(text).map(b => (b.parts ? b.parts.map(p => p.text).join('') : (b.items as Part[][]).map(i => i.map(p => p.text).join('')).join('; '))).join(' ');
}
