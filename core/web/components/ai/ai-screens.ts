// T-1403 (T-1394 section 6.9; owner 23 Oct ~04:00 "do the AI screens next"): the KPI strips and cards of the AI page
// and News › Knowledge, from the operations board's AI slice (GET /api/ideas/operations/board `ai`, built by
// core/orchestrator/ops_board.py). Pure (unit-tested in tests/t1403-ai-screens.test.ts). Formatting and colour rules only:
// every state (runtime ready, AI off, validation) comes from the server; nothing here approves, sizes or places a trade.
import type {OpsBoardAi} from '@/hooks/useOpsBoard';
import {AI_OFF_TEXT, aiStatus, fmtBytes, fmtCount, type AiStatusView} from './model';
import {fixed, percentOf, roundHalfUp} from '@/lib/ui-core/money.js';
import {istDate, istDateTime} from '@/lib/ist-format';
import {modelName, plainCode, taskName} from '@/lib/plain-words';

const when = (v: unknown) => (istDateTime(v) ? `${istDateTime(v)} IST` : '');

type Rec = Record<string, unknown>;
const rec = (v: unknown): Rec => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Rec) : {});
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === 'string' && v ? v : null);
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const secs = (v: unknown): string | null => {
  const n = num(v);
  return n === null ? null : n >= 10 ? n.toFixed(0) : n.toFixed(1);
};

/** The AI slice's age stamp and the stale limit for AI figures (the activity report is cached for minutes, not seconds). */
export const AI_STALE_AFTER_S = 600;
const RUNTIME_WORD: Record<string, string> = {READY: 'Ready', NO_MODEL: 'No model', BLOCKED: 'Blocked', NO_RUNTIME: 'Model runtime off'};   // T-2474

export interface AiKpi {
  id: string; label: string; value: string | null; unit?: string; change?: string; reason?: string; asOf?: string | null; staleAfterS?: number; loading?: boolean;
  numeric?: number | null; rules?: {op: '>' | '>=' | '<' | '<=' | '==' | '!='; value: number; state: 'ok' | 'act' | 'crit' | 'dec' | 'info'}[];
  state?: 'ok' | 'act' | 'crit' | 'dec' | 'info'; help: string; source: string;
}
/** A card row: a short label and value (T-2532: at most a few words); `sentence` = the full line, opened in the drawer. */
export interface Row { label: string; value: string; tone?: 'ok' | 'act' | 'crit'; sentence?: string }
export interface AiCardSpec { id: string; title: string; rows?: Row[]; w?: number; h?: number; state?: 'ok' | 'stale' | 'na'; reason?: string; footer?: string; record?: PullbackRecordSpec }

/** T-3800 (owner 17 Nov 2026: the pullback record read as run-together text): the record as figures. Each line is a share
 * right with its count, set beside always saying 'fails' on the same reads; `versus` says which is better in words. */
export interface RecordFigure { label: string; pct: number | null; right: number; n: number; failsPct: number | null; fails: number;
  versus: 'worse' | 'same' | 'better' | null }
export interface PromptFigure { version: string; inUse: boolean; called: number; right: number | null; fails: number | null;
  brier: number | null; brierBase: number | null; hallucinationPct: number | null; flagged: boolean; why: string | null }
export interface PullbackRecordSpec {
  level: 'act' | 'watch' | 'info'; levelWords: string; levelWhy: string;
  /** T-4295: the AI read is measured worse than always saying 'fails': shown grey as "Not useful yet", not as act now */
  notUseful: boolean;
  lines: RecordFigure[];
  hallucinations: {count: number; answers: number; pct: number | null} | null;
  prompts: PromptFigure[];
  sentences: string[];
}

/** T-3814 (live 17 Nov: "Loaded" while only the library's search model nomic-embed-text was in memory): an embedding
 *  model turns text into search vectors; it never writes an answer, so it is never "the model" of an answer. */
export const isSearchModel = (name: string) => /embed/i.test(name);
/** The answer model the runtime reports as loaded (the provider label of local answers), or null. */
export function loadedModel(ai: OpsBoardAi | undefined | null): string | null {
  return list(rec(ai?.runtime).loaded).map(String).filter((m) => m && !isSearchModel(m))[0] || null;
}

export const aiIsOn = (ai: OpsBoardAi | undefined | null) => ai?.state === 'OK';

/** "qwen2.5:7b-instruct" -> "qwen2.5 7b": the short model name for a KPI change (the full name is in the label and drawer). */
export function shortModel(name: string | null): string | null {
  if (!name) return null;
  const [family, tag = ''] = name.split(':');
  const size = /^(\d+(?:\.\d+)?b)/i.exec(tag)?.[1];
  return size ? `${family} ${size}` : family;
}

const offKpi = (id: string, label: string, help: string, source: string, ai: OpsBoardAi | undefined | null): AiKpi =>
  (ai ? {id, label, value: null, reason: ai.message || AI_OFF_TEXT, help, source} : {id, label, value: null, loading: true, help, source});

/** The model's own check (GET /ai/model, hooks/useAiModel): loaded | idle | loading | unavailable. */
export interface ModelCheck { state?: string; models?: {name?: string}[] }
const MODEL_WORD: Record<string, string> = {loaded: 'Ready', idle: 'Idle', loading: 'Loading'};
/** T-1329: an unreadable activity report never means the model is off; the AI KPI follows the model's own check. */
export function modelKnown(model: ModelCheck | null | undefined) {
  return Boolean(model && model.state && model.state !== 'unavailable');
}

/** T-3040 (live 6 Nov: Answer time 0.0 s while every call failed at once): a time under what one decimal can show is no
 * measured answer. The tile says so instead of a time. */
const NO_ANSWERS = {value: 'No answers', change: 'measured', unit: undefined, numeric: null, reason: 'no answers measured in the last 24 h'};
const answerTime = (v: unknown) => ((num(v) ?? 0) < 0.05 ? NO_ANSWERS : null);
// the one failure cause short enough for a tile; the drawer gives the words of any cause
const CAUSE_TILE: Record<string, string> = {model_down: 'model down'};
/** T-3040: the most frequent reason calls failed, from ai's 7-day request record (by_task[].by_reason); null without one.
 * Requests made while the AI was off are no failure (errors.ai_off_requests is said apart). */
function mainFailure(ai: OpsBoardAi | undefined | null) {
  const totals = new Map<string, number>();
  for (const r of list(rec(ai?.requests).by_task).map(rec)) {
    for (const [code, n] of Object.entries(rec(r.by_reason))) {
      if (code !== 'model_off') totals.set(code, (totals.get(code) ?? 0) + (num(n) ?? 0));
    }
  }
  const top = [...totals].filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1])[0];
  return top ? {code: top[0], words: plainCode(top[0])} : null;
}

/** the AI page KPIs (spec 6.9). T-3578 (14 Nov app review: history read as current): the tiles of now first (AI, GPU memory
 * free), then the past ones, each label naming its period (Answer time and Slowest answers 24 h, Errors 24 h, Answers with
 * sources 7 days: T-2507 8.3). */
/** T-4164 (live 19 Nov 2026: the AI tile's popup said "Source: ai.runtime.state"): where each tile's figure comes from,
 *  in plain words (the popup's Source line), never the field's path in the answer. */
export const AI_SOURCES = Object.freeze({
  status: 'The AI service’s own status check',
  model: 'The AI service’s check of its model',
  activity: 'The AI service’s record of its requests, last 24 hours',
  checks: 'The AI service’s answer checks, last 7 days',
  gpu: 'The AI service’s reading of the graphics card',
});
const NOW_FIRST = ['ai', 'gpu', 'p50', 'p95', 'errors', 'pass'];
const nowFirst = (k: AiKpi[]) => NOW_FIRST.map((id) => k.find((x) => x.id === id)!).filter(Boolean);
// T-3814 (live 17 Nov: "Answers with sources, 7 days 75 %" beside "Idea answers 208 · 144 with sources", 69 %): this
// figure is the answer checker's (ai.usefulness.validation: written answers whose every number matched its evidence),
// not the share of answers that used the library (ai.retrieval, the Answers and their sources card)
const PASS_LABEL = 'Checked answers, 7 days';
const PASS_HELP = 'Share of written answers whose every number matched its evidence, 7 days. Not the share that used the library: that is the Answers and their sources card.';
/** "360 of 480": the checked answers that passed, or null when the record gives no counts. */
const checkedOf = (validation: Rec): string | null => (num(validation.passed) !== null && num(validation.judged) !== null
  ? `${fmtCount(validation.passed)} of ${fmtCount(validation.judged)}` : null);
const ERRORS_HELP = 'Share of AI requests that failed in the last 24 h (answers withheld for their wording are counted in it: the 24 h figure is not split)';
export function systemAiKpis(ai: OpsBoardAi | undefined | null, model: ModelCheck | null = null): AiKpi[] {
  const on = aiIsOn(ai);
  const at = str(ai?.fetched_at);
  const runtime = rec(ai?.runtime), latency = rec(ai?.latency), errors = rec(ai?.errors);
  const validation = rec(rec(ai?.usefulness).validation);
  const gpu = rec(list(runtime.gpus)[0]);
  const base = {asOf: at, staleAfterS: AI_STALE_AFTER_S};
  if (!on) {
    const m = modelKnown(model) ? model! : null;
    const activityWhy = m ? 'the activity report is not available; the model status comes from its own check' : null;
    const aiKpi: AiKpi = m
      ? {id: 'ai', label: 'AI now', value: MODEL_WORD[m.state!] || m.state!, change: m.state === 'loaded' ? shortModel(m.models?.[0]?.name || null) || 'model loaded'
        : m.state === 'idle' ? 'start on need' : undefined, state: m.state === 'loaded' ? 'ok' : 'info',
        help: 'Is the local AI ready (its own model check). Trading never waits on it.', source: AI_SOURCES.model, asOf: null}
      : model?.state === 'unavailable'   // T-1329: neither the activity report nor the model check answered: not "Off"
        ? {id: 'ai', label: 'AI now', value: null, reason: 'the AI status check did not answer', state: 'info',
          help: 'Is the local AI ready. Trading never waits on it.', source: AI_SOURCES.model, asOf: null}
        : {id: 'ai', label: 'AI now', value: ai ? 'Off' : null, change: ai ? 'on demand' : undefined, state: 'info', loading: !ai,
          help: 'Is the local AI ready. Trading never waits on it.', source: AI_SOURCES.status, asOf: null};
    const off = (id: string, label: string, help: string, source: string): AiKpi =>
      ({...offKpi(id, label, help, source, ai), ...(activityWhy ? {reason: activityWhy, loading: false} : {})});
    return nowFirst([
      aiKpi,
      off('p50', 'Answer time, 24 h', 'How long a typical answer took in the last 24 h', AI_SOURCES.activity),
      off('p95', 'Slowest answers, 24 h', 'The slowest 1 in 20 answers in the last 24 h', AI_SOURCES.activity),
      off('errors', 'Errors, 24 h', ERRORS_HELP, AI_SOURCES.activity),
      off('pass', PASS_LABEL, PASS_HELP, AI_SOURCES.checks),
      off('gpu', 'GPU memory free now', 'Free graphics memory for the model now', AI_SOURCES.gpu),
    ]);
  }
  const state = str(runtime.state);
  const errRate = num(errors.error_rate);
  const errCount = num(errors.errors) !== null && num(errors.requests) !== null ? `${fmtCount(errors.errors)} of ${fmtCount(errors.requests)}` : undefined;
  const failure = errCount && (num(errors.errors) ?? 0) > 0 ? mainFailure(ai) : null;
  const aiOff = num(errors.ai_off_requests) ?? 0;
  const offWords = aiOff > 0 ? `${fmtCount(aiOff)} more were asked while the AI was off.` : '';
  const pass = num(validation.pass_rate);
  const total = fmtBytes(gpu.vram_total);
  return nowFirst([
    {id: 'ai', label: 'AI now', value: (state && RUNTIME_WORD[state]) || state || 'Unknown', change: shortModel(loadedModel(ai)) || (state === 'READY' ? 'on need' : 'no model'),
      state: state === 'READY' ? 'ok' : 'act', help: 'Is the local AI ready. Trading never waits on it.', source: AI_SOURCES.status, ...base},
    {id: 'p50', label: 'Answer time, 24 h', value: secs(latency.p50_seconds), unit: 's', change: 'typical', help: 'How long a typical answer took in the last 24 h',
      source: AI_SOURCES.activity, ...base, ...answerTime(latency.p50_seconds)},
    {id: 'p95', label: 'Slowest answers, 24 h', value: secs(latency.p95_seconds), unit: 's', change: '1 in 20', numeric: num(latency.p95_seconds),
      rules: [{op: '>', value: 20, state: 'act'}], help: 'The slowest 1 in 20 answers in the last 24 h', source: AI_SOURCES.activity, ...base, ...answerTime(latency.p95_seconds)},
    {id: 'errors', label: 'Errors, 24 h', value: errRate === null ? null : (errRate * 100).toFixed(1), unit: '%',
      change: (failure ? CAUSE_TILE[failure.code] : undefined) ?? errCount,
      numeric: errRate === null ? null : errRate * 100, rules: [{op: '>', value: 5, state: 'act'}],
      reason: errRate === null ? (offWords || 'the activity report has no error rate')
        : [failure ? `${errCount} failed in 24 h. Main cause in the 7-day record: ${failure.words}.` : '', offWords].filter(Boolean).join(' ') || undefined,
      help: ERRORS_HELP, source: AI_SOURCES.activity, ...base},
    {id: 'pass', label: PASS_LABEL, value: pass === null ? null : fixed(pass * 100, 0), unit: '%', change: checkedOf(validation) || '7 days', numeric: pass === null ? null : pass * 100,
      rules: [{op: '<', value: 50, state: 'crit'}, {op: '<', value: 70, state: 'act'}],
      reason: pass === null ? 'no answer was checked in 7 days' : undefined,
      help: PASS_HELP, source: AI_SOURCES.checks, ...base},
    {id: 'gpu', label: 'GPU memory free now', value: fmtBytes(gpu.vram_free)?.replace(/ (GB|MB)$/, '') ?? null,
      unit: fmtBytes(gpu.vram_free) ? (/MB$/.test(fmtBytes(gpu.vram_free) || '') ? 'MB' : 'GB') : undefined, change: total ? `of ${total}` : undefined,
      reason: gpu.vram_free === undefined ? 'no GPU reported' : undefined, help: 'Free graphics memory for the model now', source: AI_SOURCES.gpu, ...base},
  ]);
}

const byTaskRows = (rows: unknown[], value: (r: Rec) => string, tone?: (r: Rec) => Row['tone']): Row[] =>
  rows.map((r) => rec(r)).map((r) => ({label: plainTask(String(r.task ?? '')), value: value(r), ...(tone ? {tone: tone(r)} : {})}));

// task ids in plain words: the one display-name map (lib/plain-words.ts taskName; UI refinement A5 / X10)
export const plainTask = (task: string): string => taskName(task);

/** T-2142: "What it does" from ai's own 7-day request record (ai.requests.by_task: {task, count, by_status}). It read
 * the server's in-memory usage, empty after every server restart (live 29 Oct: no row while ai had 1,929 requests). */
const FAILED_STATUSES = new Set(['error', 'unavailable', 'rejected']);
const SHOWN_REASONS = 3;
/** T-2177: why the failed calls got no answer (by_reason: code -> count, most first), in words from the one map. */
function reasonWords(byReason: unknown): string {
  const parts = Object.entries(rec(byReason)).map(([code, n]) => [code, num(n) ?? 0] as const).filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1]);
  if (!parts.length) return '';
  const shown = parts.slice(0, SHOWN_REASONS).map(([code, n]) => `${fmtCount(n)} ${plainCode(code)}`);
  const rest = parts.slice(SHOWN_REASONS).reduce((s, [, n]) => s + n, 0);
  return ` — ${[...shown, ...(rest ? [`${fmtCount(rest)} other`] : [])].join(', ')}`;
}
/** T-3578: answers withheld for their wording (the output rules stopped them: reason answer_withheld) are not errors
 * (timeouts, the model unavailable, a service error). Split only where the record gives reasons; else null. */
export const WITHHELD_REASONS = new Set(['answer_withheld']);
function withheldOf(byReason: unknown): number | null {
  const reasons = Object.entries(rec(byReason));
  if (!reasons.length) return null;
  return reasons.reduce((n, [code, c]) => n + (WITHHELD_REASONS.has(code) ? (num(c) ?? 0) : 0), 0);
}
const failedOf = (r: Rec) => Object.entries(rec(r.by_status)).reduce((n, [s, c]) => n + (FAILED_STATUSES.has(s) ? (num(c) ?? 0) : 0), 0);
function taskRows(ai: OpsBoardAi | undefined | null): Row[] {
  return list(rec(ai?.requests).by_task).map(rec).map((r) => {
    const failed = failedOf(r);
    const why = failed ? reasonWords(r.by_reason) : '';
    const withheld = failed ? withheldOf(r.by_reason) : null;
    // T-3814 (live 17 Nov: "Library searches 1 calls"): one call, many calls
    const calls = `${fmtCount(r.count) ?? 0} ${num(r.count) === 1 ? 'call' : 'calls'}`;
    const value = withheld === null ? `${calls} · ${fmtCount(failed) ?? 0} failed`
      : `${calls} · ${fmtCount(withheld) ?? 0} withheld · ${fmtCount(failed - withheld) ?? 0} errors`;
    const answered = Math.max(0, (num(r.count) ?? 0) - failed);
    return {label: plainTask(String(r.task ?? '')), value, ...(why ? {sentence: `${plainTask(String(r.task ?? ''))}: ${calls}, ${fmtCount(answered) ?? 0} answered${why}.`} : {})};
  });
}

/** T-3578: the AI's past record in one card, apart from what is true now: calls and errors 24 h, answers withheld and
 * errors 7 days (split only where the record gives reasons), answer time 24 h, answers with sources 7 days. */
export function pastCard(ai: OpsBoardAi | undefined | null): AiCardSpec {
  const errors = rec(ai?.errors), latency = rec(ai?.latency), req = rec(ai?.requests);
  const days = num(req.window_days) ?? 7;
  const tasks = list(req.by_task).map(rec);
  const calls = tasks.reduce((n, r) => n + (num(r.count) ?? 0), 0);
  const failed = tasks.reduce((n, r) => n + failedOf(r), 0);
  const split = tasks.filter((r) => failedOf(r) > 0).map((r) => withheldOf(r.by_reason));
  const known = split.every((w) => w !== null);
  const withheld = known ? split.reduce((n: number, w) => n + (w ?? 0), 0) : null;
  const validation = rec(rec(ai?.usefulness).validation);
  const rate = num(errors.error_rate), pass = num(validation.pass_rate);
  const p50 = secs(latency.p50_seconds), p95 = secs(latency.p95_seconds);
  const rows: Row[] = [
    // UI refinement A4: errors and answer time, 24 h, are the KPI strip's tiles; this card keeps what the strip does not say
    {label: 'Calls, 24 h', value: fmtCount(errors.requests) ?? '—',
      sentence: `Errors in the last 24 h: ${fmtCount(errors.errors) ?? '—'}${rate === null ? '' : ` (${(rate * 100).toFixed(1)} %)`}; typical answer ${p50 ?? '—'} s, the slowest 1 in 20 ${p95 ?? '—'} s.`},
    {label: `Calls, ${days} days`, value: fmtCount(calls) ?? '0'},
    ...(withheld === null
      ? [{label: `No answer, ${days} days`, value: fmtCount(failed) ?? '0',
        sentence: `${fmtCount(failed) ?? 0} calls got no answer in ${days} days. This record does not say which were withheld for their wording and which were errors.`}]
      : [{label: `Withheld, ${days} days`, value: fmtCount(withheld) ?? '0',
        sentence: `${fmtCount(withheld) ?? 0} answers withheld in ${days} days: the output rules stopped their wording. Not errors.`},
      {label: `Errors, ${days} days`, value: fmtCount(failed - withheld) ?? '0',
        sentence: `${fmtCount(failed - withheld) ?? 0} calls failed in ${days} days: timeouts, the model unavailable or busy, a service error.`}]),
    {label: `Checked answers, ${days} days`, value: pass === null ? '—' : `${fixed(pass * 100, 0)} %${checkedOf(validation) ? ` (${checkedOf(validation)})` : ''}`,
      sentence: PASS_HELP},
  ];
  return {id: 'past', title: 'Past 24 h and 7 days', rows, footer: 'Past days’ record, not live'};
}

/** T-3623: the pullback read's record, read by read: the AI's own call and the verdict (numeric model or base rate), each
 * against saying 'fails' every time on the same reads, and how many AI answers stated a figure or fact not in the evidence. */
export function pullbackCard(ai: OpsBoardAi | undefined | null): AiCardSpec {
  const p = rec(ai?.pullback);
  const byProvider = rec(p.versus_fails), g = rec(p.grounding);
  const totals = Object.values(byProvider).map(rec).reduce<{n: number; right: number; fails: number}>((t, r) => ({n: t.n + (num(r.n) ?? 0), right: t.right + (num(r.right) ?? 0),
    fails: t.fails + (num(r.fails_right) ?? 0)}), {n: 0, right: 0, fails: 0});
  const rate = num(g.rate);
  const rows: Row[] = [
    // UI refinement A1 (review of 16 Nov 2026: "AI right 39 of 144 · "fails" every time 116 of 144", ranked watch): the
    // AI's hit rate beside the simple guess in words; below that guess the row is critical, so the card is act now
    ...(totals.n ? [
      {label: 'AI right', value: `${Math.round((100 * totals.right) / totals.n)} % (${totals.right} of ${totals.n})`,
        sentence: `${totals.right < totals.fails ? 'Worse than a simple guess: always saying "fails" would be right more often. ' : ''}${str(p.record_line) || ''}`.trim() || undefined},
      {label: 'Always saying "fails"', value: `${Math.round((100 * totals.fails) / totals.n)} % (${totals.fails} of ${totals.n})`,
        sentence: 'The simple guess the AI must beat: answer "fails" on every read.'},
    ] : [{label: 'AI right', value: 'No record yet'}]),
    {label: 'Verdict', value: str(p.verdict_record_line) || 'No record yet'},
    {label: 'Hallucinations', value: num(g.answers) ? `${fmtCount(g.hallucinations) ?? 0} of ${fmtCount(g.answers)}${rate === null ? '' : ` · ${(rate * 100).toFixed(1)} %`}` : 'No AI answer yet',
      tone: rate !== null && rate > 0 ? 'act' : undefined, sentence: str(p.hallucination_line) || undefined},
    ...(Array.isArray(p.prompts) ? p.prompts : []).map(rec).map((v): Row => {
      const n = num(v.called) ?? 0, h = num(v.hallucination_rate), b = num(v.brier), bb = num(v.brier_base_rate);
      return {label: `Prompt ${str(v.version)}${v.in_use ? ' (in use)' : ''}`,
        value: n ? `test set: right ${num(v.right) ?? 0} of ${n} · "fails" every time ${num(v.fails_right) ?? 0} of ${n}` : 'test set: no call made',
        tone: v.no_worse_than_base_rate === false ? 'act' : undefined,
        sentence: [b === null ? null : `Brier ${b.toFixed(3)}${bb === null ? '' : ` against ${bb.toFixed(3)} for the base rate`}`,
          h === null ? null : `hallucinations ${(h * 100).toFixed(1)} %`,
          num(v.p50_seconds) === null ? null : `p50 ${num(v.p50_seconds)} s, p90 ${num(v.p90_seconds)} s`,
          str(v.why) || null].filter(Boolean).join(' · ') || undefined};
    }),
  ];
  return {id: 'pullback', title: 'Pullback read record', rows, record: pullbackRecord(p, totals), footer: 'Verdict by numbers; AI explains'};
}

const versusOf = (right: number, fails: number, n: number): RecordFigure['versus'] => (!n ? null : right < fails ? 'worse' : right > fails ? 'better' : 'same');
const figure = (label: string, n: number, right: number, fails: number): RecordFigure => ({label, n, right, fails,
  pct: n ? roundHalfUp((100 * right) / n, 0) : null, failsPct: n ? roundHalfUp((100 * fails) / n, 0) : null, versus: versusOf(right, fails, n)});

/** T-3800: the pullback record as labelled figures (the same served counts as the rows): the AI's read and each verdict
 * source against always saying 'fails', the hallucinations and the prompt versions, and the card's level in one line. */
export function pullbackRecord(p: Rec, totals: {n: number; right: number; fails: number}): PullbackRecordSpec {
  const g = rec(p.grounding);
  const lines: RecordFigure[] = totals.n ? [figure('AI read', totals.n, totals.right, totals.fails)] : [];
  for (const [source, raw] of Object.entries(rec(p.verdict)).sort(([a], [b]) => a.localeCompare(b))) {
    const r = rec(raw), n = num(r.n) ?? 0;
    if (n) lines.push(figure(`Verdict · ${source.replace(/_/g, ' ')}`, n, num(r.right) ?? 0, num(r.fails_right) ?? 0));
  }
  const answers = num(g.answers) ?? 0, rate = num(g.rate);
  const hallucinations = answers ? {count: num(g.hallucinations) ?? 0, answers, pct: rate === null ? null : Math.round(rate * 1000) / 10} : null;
  const prompts: PromptFigure[] = list(p.prompts).map(rec).map((v) => {
    const h = num(v.hallucination_rate);
    return {version: str(v.version) || '?', inUse: Boolean(v.in_use), called: num(v.called) ?? 0, right: num(v.right), fails: num(v.fails_right),
      brier: num(v.brier), brierBase: num(v.brier_base_rate), hallucinationPct: h === null ? null : Math.round(h * 1000) / 10,
      flagged: v.no_worse_than_base_rate === false, why: str(v.why)};
  });
  const ai = lines[0]?.label === 'AI read' ? lines[0] : null;
  const notUseful = ai?.versus === 'worse';
  const level: PullbackRecordSpec['level'] = !notUseful && ((hallucinations && hallucinations.count > 0) || prompts.some((v) => v.flagged)) ? 'watch' : 'info';
  const levelWords = notUseful ? 'Worse than always saying "fails"' : level === 'watch' ? 'Check: wrong figures or weak prompt' : ai ? 'Beats always saying "fails"' : 'No record yet';
  const levelWhy = notUseful
    ? `Not useful yet: the AI read was right ${ai?.pct} % of the time; answering "fails" on every read would have been right ${ai?.failsPct} %. Do not lean on the AI read until it beats that.`
    : level === 'watch' ? 'Watch: some AI answers stated a figure or fact not in the evidence, or a prompt version does worse than the base rate.'
      : ai ? 'Info: the AI read beats answering "fails" every time on the same reads.' : 'Info: no scored read yet.';
  return {level, notUseful, levelWords, levelWhy, lines, hallucinations, prompts,
    sentences: [str(p.record_line), str(p.verdict_record_line), str(p.hallucination_line)].filter((x): x is string => Boolean(x))};
}

/** UI refinement A3: the model's one status in words. */
export function modelStatus(state: string | null, loaded: string[]): string {
  const s = String(state || '').toUpperCase();
  const answer = loaded.filter((m) => !isSearchModel(m));   // T-3814: the search model writes no answer
  if (answer.length) return `Loaded · ${modelName(answer[0], '')}`;
  if (s === 'READY' || s === 'IDLE') return 'Ready · loads on first question';
  return (state && RUNTIME_WORD[state]) || state || 'Not reported';
}

/** T-3578: what is true now: the runtime on or off, the model loaded, each GPU, and when this was last checked. */
function nowCard(ai: OpsBoardAi | undefined | null): AiCardSpec {
  const runtime = rec(ai?.runtime), state = str(runtime.state);
  const gpus = list(runtime.gpus).map(rec);
  return {id: 'model', title: 'Now: model and GPU', rows: [
    // UI refinement A3: ONE status for the model ("Ready · loads on the first question"), not Ready / no model / idle
    {label: 'Model', value: modelStatus(state, list(runtime.loaded).map(String)),
      sentence: `Runtime ${(state && RUNTIME_WORD[state]) || state || 'not reported'}; loaded: ${list(runtime.loaded).map(String).map((m) => `${modelName(m, '')}${isSearchModel(m) ? ' (the library’s search model; it writes no answer)' : ''}`).join(', ') || 'none'}.`},
    // T-3814 (live 17 Nov: "RTX 5070 Ti Laptop GPU busy 12 %"): what the figure is first, the card's name in the drawer
    ...gpus.map((g, i) => ({label: gpus.length > 1 ? `GPU ${i + 1} in use now` : 'GPU in use now', value: num(g.utilization_percent) === null ? '—' : `${g.utilization_percent} %`,
      sentence: `${gpuName(g.name) || `GPU ${i + 1}`}: ${num(g.utilization_percent) === null ? 'use not reported' : `${g.utilization_percent} % in use`}; free memory ${fmtBytes(g.vram_free) ?? '—'}${fmtBytes(g.vram_total) ? ` of ${fmtBytes(g.vram_total)}` : ''}.`})),
    {label: 'Last check', value: when(ai?.fetched_at) || '—'},
  ]};
}

/** T-2143 (owner 29 Oct: "RAG is not visible"): the knowledge index the AI searches: documents, the newest document's
 * own date, the last index refresh (after-close chain job knowledge_refresh) and the engine (ai.knowledge.index). */
export function libraryCard(ai: OpsBoardAi | undefined | null): AiCardSpec {
  const k = rec(ai?.knowledge), idx = rec(k.index);
  if (!Object.keys(k).length) return {id: 'library', title: 'Knowledge index', state: 'na', reason: 'the AI service sent no knowledge summary'};
  const status = str(idx.last_refresh_status);
  const refreshed = status === 'NO_RUNS' || !idx.last_refresh_at ? 'Not yet'
    : `${when(idx.last_refresh_at) || '—'}${status && status !== 'OK' ? ` · ${plainCode(status)}` : ''}`;
  return {id: 'library', title: 'Knowledge index', rows: [
    {label: 'Documents', value: `${fmtCount(k.documents) ?? '—'}${fmtCount(k.chunks) ? ` · ${fmtCount(k.chunks)} passages` : ''}`},
    {label: 'Newest document', value: when(idx.newest_document_at) || '—'},
    {label: 'Last added', value: when(k.last_ingest_at) || '—'},
    {label: 'Last index refresh', value: refreshed, ...(status && status !== 'OK' && status !== 'NO_RUNS' ? {tone: 'act' as const} : {}),
      ...(refreshed === 'Not yet' ? {sentence: 'Not refreshed yet: the index refresh runs after the close (after-close job knowledge_refresh).'} : {})},
    // T-2532: the engine's technical name is the drawer's, never the card face's
    ...(str(idx.engine) ? [{label: 'Search engine', value: 'How it searches', sentence: `Search engine: ${str(idx.engine)}`}] : []),
  ]};
}

/** T-2143: how often Idea answers used the library (7 days) and the newest answers' sources (title, date). */
export function sourcesCard(ai: OpsBoardAi | undefined | null): AiCardSpec {
  const r = rec(ai?.retrieval);
  if (!Object.keys(r).length) return {id: 'sources', title: 'Answers and their sources', state: 'na', reason: 'the AI service sent no retrieval summary'};
  const latest = list(r.latest).map(rec);
  // T-3814: the three figures of an idea answer said apart: asked (the task record), answered, and of those how many
  // used the library; the checker's pass share (Checked answers) is another count and says so
  const days = num(r.window_days) ?? 7, answers = num(r.answers) ?? 0, used = num(r.with_sources) ?? 0;
  const asked = list(rec(ai?.requests).by_task).map(rec).find((t) => t.task === 'market/answer_question');
  const askedWords = asked && num(asked.count) !== null ? `${fmtCount(asked.count)} asked, ` : '';
  const share = answers ? ` (${percentOf(used / answers)})` : '';
  const rows: Row[] = [{label: `Idea answers, ${days} days`, value: `${fmtCount(answers)} · ${fmtCount(used)} used the library${share}`,
    sentence: `Idea questions in ${days} days: ${askedWords}${fmtCount(answers)} answered (the rest were withheld or failed: What it did, by task); ${fmtCount(used)} of the ${fmtCount(answers)} answers used the library${share}. Checked answers is another count: written answers whose every number matched its evidence.`}];
  // UI refinement A8: one row per answer (its question, when it answered, how many sources); its sources in its sentence
  for (const a of latest) {
    const sources = list(a.sources).map(rec);
    const question = str(a.question) || str(a.title) || `Answer ${when(a.at) || ''}`.trim();
    rows.push({label: question, value: `${sources.length} source${sources.length === 1 ? '' : 's'}`,
      sentence: `${question} (${when(a.at) || 'time not recorded'}): ${sources.map((s) => `${str(s.title) || 'Untitled document'}, ${istDate(s.published_at) || 'no date'} (${sourceTypeLabel(s.source_type)})`).join('; ') || 'no source'}.`});
  }
  return {id: 'sources', title: 'Answers and their sources', rows,
    footer: latest.length ? 'Newest answers and what they read' : 'No answer used the library yet'};
}

/** the AI page cards: Start AI is drawn by the page (it has an action); these carry the facts. */
export function systemAiCards(ai: OpsBoardAi | undefined | null, model: ModelCheck | null = null): AiCardSpec[] {
  if (!aiIsOn(ai) && ai && (modelKnown(model) || model?.state === 'unavailable')) {
    // T-1329: the activity report is missing: say that, never "AI is off" (the model status above is its own check)
    return [
      {id: 'activity', title: 'Activity figures not available', w: 2, rows: [{label: 'Activity report', value: 'Not answering', tone: 'act',
        sentence: modelKnown(model) ? 'The activity report did not answer. The model status above comes from its own check.'
          : 'The activity report did not answer, and neither did the model check. Nothing here is guessed.'}]},
      {id: 'tasks', title: 'What it does', state: 'na', reason: 'the activity report is not available'},
    ];
  }
  if (!aiIsOn(ai)) {
    const why = ai ? (ai.message || AI_OFF_TEXT) : 'the operations board has not answered yet';
    return [
      {id: 'off', title: 'When the AI is off', w: 2, rows: [{label: 'Every page', value: 'Still works',
        sentence: 'The pages work without it: cards show the facts and say "AI is off". Start it with Start AI here or mm ai on.'}]},
      {id: 'tasks', title: 'What it does', state: 'na', reason: why},
    ];
  }
  const runtime = rec(ai?.runtime), queue = rec(ai?.queue), errors = rec(ai?.errors);
  const validation = rec(rec(ai?.usefulness).validation);
  return [
    nowCard(ai),
    {id: 'queue', title: 'Now: queue', rows: [
      {label: 'Waiting', value: fmtCount(queue.queued) ?? '—'}, {label: 'Running', value: fmtCount(queue.running) ?? '—'},
      {label: 'Timed out, last hour', value: fmtCount(errors.timeouts_expired_jobs) ?? '—'},
    ]},
    pastCard(ai),
    {id: 'tasks', title: 'What it did, by task', rows: taskRows(ai),
      footer: `Last ${num(rec(ai?.requests).window_days) ?? 7} days · AI's own record`},
    libraryCard(ai), readCard(ai), sourcesCard(ai), pullbackCard(ai),
    // T-3814 (live 17 Nov: "News briefing —", "Writing text 75% pass"): a task the checker does not check says so with
    // its runs; a checked one gives its counts
    {id: 'checked', title: 'Checked answers by task', rows: byTaskRows(list(validation.by_task), (r) => (num(r.pass_rate) === null
      ? `not checked${num(r.runs) ? ` · ${fmtCount(r.runs)} runs` : ''}`
      : `${percentOf(r.pass_rate)} pass${num(r.validated_pass) !== null && num(r.validated_fail) !== null
        ? ` (${fmtCount(r.validated_pass)} of ${fmtCount((r.validated_pass as number) + (r.validated_fail as number))})` : ''}`),
      (r) => (num(r.pass_rate) !== null && (r.pass_rate as number) < 0.5 ? 'crit' : undefined)), footer: 'Pass: every number matches evidence'},
    // T-2868: the cadence beside the job's name (a face row stays a few words); the full line is the row's sentence
    {id: 'jobs', title: 'AI jobs', rows: list(ai?.jobs).map(rec).map((j) => {
      const name = String(j.name ?? j.id ?? ''), cadence = cadenceWords(j.interval_seconds);
      const value = `${j.status ? plainCode(String(j.status)) : 'status not sent'} · ${when(j.last_run_at) || 'never run'}`;
      return {label: `${name} · ${cadence}`, value, sentence: `${name}: ${value}; ${cadence === 'on demand' ? 'no fixed interval: it runs when it is started' : `runs ${cadence}`}.`};
    })},   // T-2142: with the date: a run days ago never reads as today
    {id: 'admission', title: 'Where each task runs', rows: Object.entries(rec(runtime.admission)).map(([task, d]) => ({label: plainTask(task),
      // UI refinement A7: the model in words ("Qwen 2.5 (7B)") on the face, where it runs in the row's sentence
      value: str(rec(d).model_id) ? modelName(str(rec(d).model_id) as string, '') : str(rec(d).action) || '—',
      sentence: [str(rec(d).action), str(rec(d).model_id) ? modelName(str(rec(d).model_id) as string, '') : null].filter(Boolean).join(' · ') || undefined}))},
  ];
}

/** News › Knowledge cards. */
/** Plain words for ai's knowledge source types. ai sends `sourceTypes: [{sourceType, count}]`
 * (ai/knowledge/store.py); the card read `type` / `name`, so live it showed 14,343 and 4,521 with no label (23 Oct). */
const SOURCE_TYPE_WORDS: Record<string, string> = {
  news: 'News', market_event: 'Market events', orchestrator_evidence: 'Idea evidence', evidence: 'Idea evidence',
  research: 'Research notes', report: 'Reports', daily_report: 'Daily reports', document: 'Documents', note: 'Notes',
  // T-2143: what the live library holds (29 Oct: market_news, news, orchestrator_decision, orchestrator_review).
  // T-2493: ai now writes and reads one 'news' name; documents stored earlier as market_news are the same news: one label
  market_news: 'News', orchestrator_decision: 'Idea decisions', orchestrator_review: 'Idea reviews',
  orchestrator_daily_report: 'Session reports',
};
export function sourceTypeLabel(value: unknown): string {
  const key = String(value ?? '').trim();
  if (!key) return 'Source not named';
  const known = SOURCE_TYPE_WORDS[key.toLowerCase()];
  if (known) return known;
  const words = key.replace(/[_-]+/g, ' ').toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** T-2868 (live 5 Nov: the AI jobs named no cadence): how often a job runs, from the interval the AI service publishes
 *  ("every 2 min", "every 6 h"); a job with none published runs when it is started: "on demand" (no fixed interval). */
export function cadenceWords(seconds: unknown): string {
  const s = num(seconds);
  if (s === null || s <= 0) return 'on demand';
  if (s < 60) return `every ${Math.round(s)} s`;
  if (s < 3600 || s % 3600) return `every ${Math.round(s / 60)} min`;
  return `every ${s / 3600} h`;
}

/** A GPU's name without the vendor words that every card repeats ("NVIDIA GeForce RTX 2060 SUPER" -> "RTX 2060 SUPER"). */
export function gpuName(name: unknown): string {
  return String(name ?? '').replace(/^\s*(NVIDIA|AMD|Intel\(R\))\s+(GeForce\s+|Radeon\s+)?/i, '').trim();
}

/** T-2448: what the library holds by kind of source (was News › Knowledge, now the AI page only). */
export function readCard(ai: OpsBoardAi | undefined | null): AiCardSpec {
  const k = rec(ai?.knowledge);
  if (!Object.keys(k).length) return {id: 'read', title: 'What it has read', state: 'na', reason: 'the AI service sent no knowledge summary'};
  // T-2493: source types with one label (news + market_news) are one row, their counts added
  const merged = new Map<string, {n: number | null; any: boolean}>();
  for (const t of list(k.source_types)) {
    const r = rec(t);
    const label = sourceTypeLabel(typeof t === 'string' ? t : r.sourceType ?? r.source_type ?? r.type ?? r.name);
    const n = typeof t === 'string' ? null : num(r.documents ?? r.count);
    const prev = merged.get(label) || {n: null, any: false};
    merged.set(label, {n: n === null ? prev.n : (prev.n ?? 0) + n, any: prev.any || n !== null});
  }
  return {id: 'read', title: 'What it has read', rows: [...[...merged].map(([label, m]) => ({label, value: m.any ? fmtCount(m.n) ?? '' : ''})),
    ...(str(k.reason) ? [{label: 'Note', value: '', sentence: str(k.reason)!}] : [])],
    footer: fmtCount(k.chunks) ? `${fmtCount(k.chunks)} passages` : undefined};   // T-3814: one word, as the Knowledge index card
}
