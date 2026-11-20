// T-2509 W (design 8.1 Readiness): the web READER of the one readiness answer. The server computes it once
// (core/ideas/header_facts.py readiness, served on GET /api/ideas/operations/board as header.readiness: {state READY|FIX,
// count, watch_count, worst {id, words, fix_href}, items[{id, title, level act|watch|info, words, fix_href,
// valid_until?}]}); the header's Ready chip and System › Health only turn it into words and tones here. No check is
// computed in the browser: a board without header.readiness (an older decisions service answering during a rolling
// deploy) is "Not checked" with that reason, never a verdict of our own. Pure; approves, sizes or orders nothing.

export const READINESS_LEVELS = Object.freeze(['act', 'watch', 'info']);
/** The Ready answer's full words when no trading check needs a fix or a look (the header's Status popover). */
export const READY_TITLE = 'Data and tools ready: the trading checks need no fix. Backups, start-up stages and slow pages are on System › Health, which opens here.';
const NOT_SERVED = 'the decisions service did not send its readiness answer (an older version may be answering during a deploy)';
// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
const obj = (v: unknown): Served | null => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Served) : null);
const str = (v: unknown): string => (typeof v === 'string' ? v : '');

export type ReadinessItem = {id: string; title: string; level: string; words: string; glance: string; fix_href: string;
  valid_until: string | null; lines: string[]; state: string | null};
export type ReadinessView = {state: string; word: string; tone: string; count: number; watch: number; items: ReadinessItem[];
  worst: ReadinessItem | null; title: string; stale?: boolean};

/**
 * The served items, each {id, title, level, words, glance, fix_href, valid_until, lines, state}; an item of an unknown
 * level is watch. `glance` = the short card-face state (T-2532; '' from an older server). `lines` = the drawer's detail (T-2514: ban fetch attempts, coming expiries, a special session's MIS time);
 * `state` = the kite item's one Kite reading (connected / expired / unconfigured / unverified / unknown / dev).
 */
export function readinessItems(served: unknown): ReadinessItem[] {
  const s = obj(served);
  return (Array.isArray(s?.items) ? (s.items as unknown[]) : []).filter((v): v is Served => obj(v) !== null).map((i: Served) => ({id: str(i.id), title: str(i.title) || str(i.id),
    level: READINESS_LEVELS.includes(i.level) ? i.level : 'watch', words: str(i.words), glance: str(i.glance), fix_href: str(i.fix_href) || '/system',
    valid_until: str(i.valid_until) || null, lines: Array.isArray(i.lines) ? i.lines.filter((l: unknown) => typeof l === 'string') : [],
    state: str(i.state) || null}));
}

/** T-2514: the server's kite item from a board header (or its lean view): the one Kite reading; null when not served. */
export const kiteItem = (header: unknown): ReadinessItem | null => readinessItems(obj(header)?.readiness).find(i => i.id === 'kite') || null;

/**
 * The verdict in words from a served header.readiness.
 * -> {state: 'ready' | 'fix' | 'unknown', word, tone, count, watch, items, worst, title}
 * `served` undefined/null = the board carried no readiness block: "Not checked" with the reason (tone act, never ready).
 */
export function readinessWords(served: unknown): ReadinessView {
  const s = obj(served);
  if (!s || (s.state !== 'READY' && s.state !== 'FIX')) {
    return {state: 'unknown', word: 'Not checked', tone: 'act', count: 0, watch: 0, items: [], worst: null,
      title: `Not checked: ${NOT_SERVED}. Opens System › Health.`};
  }
  const items = readinessItems(s);
  const worstId = str(obj(s.worst)?.id);
  const worst = items.find(i => i.id === worstId) || null;
  const count = Number.isInteger(s.count) ? s.count : items.filter(i => i.level === 'act').length;
  const watch = Number.isInteger(s.watch_count) ? s.watch_count : items.filter(i => i.level === 'watch').length;
  const why = str(obj(s.worst)?.words) || worst?.words || '';
  if (s.state === 'FIX') {
    const name = worst?.title || worstId || 'an item';
    return {state: 'fix', word: `${count} to fix: ${name}${count > 1 ? ` +${count - 1}` : ''}`, tone: 'crit', count, watch, items, worst,
      title: `To fix: ${why || name}. Opens System › Health.`};
  }
  return {state: 'ready', word: watch ? `Ready · ${watch} to watch` : 'Ready', tone: watch ? 'act' : 'ok', count: 0, watch, items, worst,
    // T-4164 (live 19 Nov 2026: 'nothing needs fixing' here while System › Health listed a failed backup and a stage not
    // ready): this answer is the trading checks alone, and says so; the rest is named as Health's
    title: watch ? `Data and tools ready. To watch: ${why || worst?.title || 'see Health'}. Opens System › Health.` : READY_TITLE};
}

/**
 * The header's Ready chip from the shell's lean board view (lib/shell-health.ts). `pending` = not answered yet;
 * `failed` = the latest read did not answer (a kept answer is said as the last known status, never a fresh "Ready").
 */
export function headerReadiness(lean: Served | null | undefined, {pending = false, failed = false}: {pending?: boolean; failed?: boolean} = {}): ReadinessView {
  if (!obj(lean?.header)) {
    if (pending && !failed) return {state: 'pending', word: 'Checking…', tone: 'info', count: 0, watch: 0, items: [], worst: null, title: 'Reading the checks'};
    return {state: 'unknown', word: 'Ready: not known', tone: 'act', count: 0, watch: 0, items: [], worst: null,
      title: 'The system status could not be read. Opens System › Health.'};
  }
  const out = readinessWords(lean?.header.readiness);
  return failed ? {...out, stale: true, tone: out.tone === 'ok' ? 'act' : out.tone, title: `Last known status (the latest check failed). ${out.title}`} : out;
}
