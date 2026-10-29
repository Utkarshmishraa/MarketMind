// T-1403 (T-1394 section 6.9; owner 23 Oct ~04:00 "do the AI screens next"): the KPI strips and cards of System › AI
// and News › Knowledge, from the operations board's AI slice (GET /api/operations/board `ai`, built by
// mia/orchestrator/ops_board.py). Pure (unit-tested in tests/t1403-ai-screens.test.ts). Formatting and colour rules only:
// every state (runtime ready, AI off, validation) comes from the server; nothing here approves, sizes or places a trade.
import type {OpsBoardAi} from '@/hooks/useOpsBoard';
import {AI_OFF_TEXT, aiStatus, fmtAge, fmtBytes, fmtCount, type AiStatusView} from './model';
import {istDate, istDateTime} from '@/lib/ist-format';
import {plainCode} from '@/lib/plain-words';

const when = (v: unknown) => (istDateTime(v) ? `${istDateTime(v)} IST` : '');

type Rec = Record<string, unknown>;
const rec = (v: unknown): Rec => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Rec) : {});
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === 'string' && v ? v : null);
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const pct = (rate: unknown): string | null => (num(rate) === null ? null : String(Math.round((rate as number) * 100)));
const secs = (v: unknown): string | null => {
  const n = num(v);
  return n === null ? null : n >= 10 ? n.toFixed(0) : n.toFixed(1);
};

/** The AI slice's age stamp and the stale limit for AI figures (the activity report is cached for minutes, not seconds). */
export const AI_STALE_AFTER_S = 600;
const RUNTIME_WORD: Record<string, string> = {READY: 'Ready', NO_MODEL: 'No model', BLOCKED: 'Blocked'};

export interface AiKpi {
  id: string; label: string; value: string | null; unit?: string; change?: string; reason?: string; asOf?: string | null; staleAfterS?: number; loading?: boolean;
  numeric?: number | null; rules?: {op: '>' | '>=' | '<' | '<=' | '==' | '!='; value: number; state: 'ok' | 'act' | 'crit' | 'dec' | 'info'}[];
  state?: 'ok' | 'act' | 'crit' | 'dec' | 'info'; help: string; source: string;
}
export interface Row { label: string; value: string; tone?: 'ok' | 'act' | 'crit' }
export interface AiCardSpec { id: string; title: string; rows?: Row[]; text?: string; w?: number; h?: number; state?: 'ok' | 'stale' | 'na'; reason?: string; footer?: string }

/** The model the runtime reports as loaded (the provider label of local answers), or null. */
export function loadedModel(ai: OpsBoardAi | undefined | null): string | null {
  return list(rec(ai?.runtime).loaded).map(String).filter(Boolean)[0] || null;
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

/** System › AI KPIs (spec 6.9): AI, Answer time, Slowest answers, Errors 24 h, Answers that pass, GPU memory free. */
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
      ? {id: 'ai', label: 'AI', value: MODEL_WORD[m.state!] || m.state!, change: m.state === 'loaded' ? shortModel(m.models?.[0]?.name || null) || 'model loaded'
        : m.state === 'idle' ? 'start on need' : undefined, state: m.state === 'loaded' ? 'ok' : 'info',
        help: 'Is the local AI ready (its own model check). Trading never waits on it.', source: 'GET /ai/model state', asOf: null}
      : model?.state === 'unavailable'   // T-1329: neither the activity report nor the model check answered: not "Off"
        ? {id: 'ai', label: 'AI', value: null, reason: 'the AI status check did not answer', state: 'info',
          help: 'Is the local AI ready. Trading never waits on it.', source: 'GET /ai/model state', asOf: null}
        : {id: 'ai', label: 'AI', value: ai ? 'Off' : null, change: ai ? 'on demand' : undefined, state: 'info', loading: !ai,
          help: 'Is the local AI ready. Trading never waits on it.', source: 'ai.runtime.state', asOf: null};
    const off = (id: string, label: string, help: string, source: string): AiKpi =>
      ({...offKpi(id, label, help, source, ai), ...(activityWhy ? {reason: activityWhy, loading: false} : {})});
    return [
      aiKpi,
      off('p50', 'Answer time', 'How long a typical answer takes', 'ai.latency.p50_seconds'),
      off('p95', 'Slowest answers', 'The slowest 1 in 20 answers', 'ai.latency.p95_seconds'),
      off('errors', 'Errors, 24 h', 'Share of AI requests that failed in the last 24 h', 'ai.errors.error_rate'),
      off('pass', 'Answers that pass', 'Share of checked answers whose numbers match their evidence, 7 days', 'ai.usefulness.validation.pass_rate'),
      off('gpu', 'GPU memory free', 'Free graphics memory for the model', 'ai.runtime.gpus[0].vram_free'),
    ];
  }
  const state = str(runtime.state);
  const errRate = num(errors.error_rate);
  const pass = num(validation.pass_rate);
  const total = fmtBytes(gpu.vram_total);
  return [
    {id: 'ai', label: 'AI', value: (state && RUNTIME_WORD[state]) || state || 'Unknown', change: shortModel(loadedModel(ai)) || 'no model',
      state: state === 'READY' ? 'ok' : 'act', help: 'Is the local AI ready. Trading never waits on it.', source: 'ai.runtime.state', ...base},
    {id: 'p50', label: 'Answer time', value: secs(latency.p50_seconds), unit: 's', change: 'typical', help: 'How long a typical answer takes',
      source: 'ai.latency.p50_seconds', ...base},
    {id: 'p95', label: 'Slowest answers', value: secs(latency.p95_seconds), unit: 's', change: '1 in 20', numeric: num(latency.p95_seconds),
      rules: [{op: '>', value: 20, state: 'act'}], help: 'The slowest 1 in 20 answers', source: 'ai.latency.p95_seconds', ...base},
    {id: 'errors', label: 'Errors, 24 h', value: errRate === null ? null : (errRate * 100).toFixed(1), unit: '%',
      change: num(errors.errors) !== null && num(errors.requests) !== null ? `${fmtCount(errors.errors)} of ${fmtCount(errors.requests)}` : undefined,
      numeric: errRate === null ? null : errRate * 100, rules: [{op: '>', value: 5, state: 'act'}],
      reason: errRate === null ? 'the activity report has no error rate' : undefined,
      help: 'Share of AI requests that failed in the last 24 h', source: 'ai.errors.error_rate', ...base},
    {id: 'pass', label: 'Answers that pass', value: pct(pass), unit: '%', change: '7 days', numeric: pass === null ? null : pass * 100,
      rules: [{op: '<', value: 50, state: 'crit'}, {op: '<', value: 70, state: 'act'}],
      reason: pass === null ? 'no answer was checked in 7 days' : undefined,
      help: 'Share of checked answers whose numbers match their evidence, 7 days', source: 'ai.usefulness.validation.pass_rate', ...base},
    {id: 'gpu', label: 'GPU memory free', value: fmtBytes(gpu.vram_free)?.replace(/ (GB|MB)$/, '') ?? null,
      unit: fmtBytes(gpu.vram_free) ? (/MB$/.test(fmtBytes(gpu.vram_free) || '') ? 'MB' : 'GB') : undefined, change: total ? `of ${total}` : undefined,
      reason: gpu.vram_free === undefined ? 'no GPU reported' : undefined, help: 'Free graphics memory for the model', source: 'ai.runtime.gpus[0].vram_free', ...base},
  ];
}

const byTaskRows = (rows: unknown[], value: (r: Rec) => string, tone?: (r: Rec) => Row['tone']): Row[] =>
  rows.map((r) => rec(r)).map((r) => ({label: plainTask(String(r.task ?? '')), value: value(r), ...(tone ? {tone: tone(r)} : {})}));

// task ids from AIAD's task registry and its request capabilities, in plain words (an unknown id is shown as it is)
const TASK_WORDS: Record<string, string> = {
  'market-explain-decision': 'Explaining an idea', 'knowledge-publish': 'Publishing knowledge', 'text-generation': 'Writing text',
  'news-summary': 'News summaries', 'market-debrief': 'Day debrief',
  'market/answer_question': 'Desk answers and explanations', 'market/explain_decision': 'Explaining a decision',
  'text/generate': 'Writing text', 'knowledge/intake': 'Reading MIA evidence into the library',
  'knowledge/publish': 'Publishing knowledge', 'knowledge/search': 'Library searches', 'knowledge/purge': 'Library clean-up',
};
export const plainTask = (task: string) => TASK_WORDS[task] || task.replace(/[-_/]/g, ' ');

/** T-2142: "What it does" from AIAD's own 7-day request record (ai.requests.by_task: {task, count, by_status}). It read
 * the server's in-memory usage, empty after every server restart (live 29 Oct: no row while AIAD had 1,929 requests). */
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
function taskRows(ai: OpsBoardAi | undefined | null): Row[] {
  return list(rec(ai?.requests).by_task).map(rec).map((r) => {
    const failed = Object.entries(rec(r.by_status)).reduce((n, [s, c]) => n + (FAILED_STATUSES.has(s) ? (num(c) ?? 0) : 0), 0);
    const why = failed ? reasonWords(r.by_reason) : '';
    return {label: plainTask(String(r.task ?? '')), value: `${fmtCount(r.count) ?? 0} calls · ${fmtCount(failed) ?? 0} failed${why}`};
  });
}

/** T-2143 (owner 29 Oct: "RAG is not visible"): the knowledge index the AI searches: documents, the newest document's
 * own date, the last index refresh (after-close chain job knowledge_refresh) and the engine (ai.knowledge.index). */
export function libraryCard(ai: OpsBoardAi | undefined | null): AiCardSpec {
  const k = rec(ai?.knowledge), idx = rec(k.index);
  if (!Object.keys(k).length) return {id: 'library', title: 'Knowledge index', state: 'na', reason: 'AIAD sent no knowledge summary'};
  const status = str(idx.last_refresh_status);
  const refreshed = status === 'NO_RUNS' || !idx.last_refresh_at ? 'not refreshed yet (runs after the close)'
    : `${when(idx.last_refresh_at) || '—'}${status && status !== 'OK' ? ` · ${status}` : ''}`;
  return {id: 'library', title: 'Knowledge index', rows: [
    {label: 'Documents', value: `${fmtCount(k.documents) ?? '—'}${fmtCount(k.chunks) ? ` · ${fmtCount(k.chunks)} passages` : ''}`},
    {label: 'Newest document', value: when(idx.newest_document_at) || '—'},
    {label: 'Last added', value: when(k.last_ingest_at) || '—'},
    {label: 'Last index refresh', value: refreshed, ...(status && status !== 'OK' && status !== 'NO_RUNS' ? {tone: 'act' as const} : {})},
  ], footer: str(idx.engine) || undefined};
}

/** T-2143: how often Desk answers used the library (7 days) and the newest answers' sources (title, date). */
export function sourcesCard(ai: OpsBoardAi | undefined | null): AiCardSpec {
  const r = rec(ai?.retrieval);
  if (!Object.keys(r).length) return {id: 'sources', title: 'Answers and their sources', state: 'na', reason: 'AIAD sent no retrieval summary'};
  const latest = list(r.latest).map(rec);
  const rows: Row[] = [{label: `Desk answers, ${num(r.window_days) ?? 7} days`, value: `${fmtCount(r.answers) ?? 0} · ${fmtCount(r.with_sources) ?? 0} used the library`}];
  for (const a of latest) {
    for (const s of list(a.sources).map(rec)) {
      rows.push({label: str(s.title) || 'Untitled document', value: `${istDate(s.published_at) || 'date not recorded'} · ${sourceTypeLabel(s.source_type)} · answer ${when(a.at) || '—'}`});
    }
  }
  return {id: 'sources', title: 'Answers and their sources', rows,
    footer: latest.length ? 'The newest answers that used the library, with what they read' : 'No answer used the library yet'};
}

/** System › AI cards: Start AI is drawn by the page (it has an action); these carry the facts. */
export function systemAiCards(ai: OpsBoardAi | undefined | null, model: ModelCheck | null = null): AiCardSpec[] {
  if (!aiIsOn(ai) && ai && (modelKnown(model) || model?.state === 'unavailable')) {
    // T-1329: the activity report is missing: say that, never "AI is off" (the model status above is its own check)
    return [
      {id: 'activity', title: 'Activity figures not available', text: modelKnown(model)
        ? 'The activity report did not answer. The model status above comes from its own check.'
        : 'The activity report did not answer, and neither did the model check. Nothing here is guessed.', w: 2},
      {id: 'tasks', title: 'What it does', state: 'na', reason: 'the activity report is not available'},
    ];
  }
  if (!aiIsOn(ai)) {
    const why = ai ? (ai.message || AI_OFF_TEXT) : 'the operations board has not answered yet';
    return [
      {id: 'off', title: 'When the AI is off', text: 'The pages work without it: cards show the facts and say "AI is off". Start it with Start AI here or mm ai on.', w: 2},
      {id: 'tasks', title: 'What it does', state: 'na', reason: why},
    ];
  }
  const runtime = rec(ai?.runtime), queue = rec(ai?.queue), errors = rec(ai?.errors);
  const validation = rec(rec(ai?.usefulness).validation);
  const gpus = list(runtime.gpus).map(rec);
  return [
    {id: 'model', title: 'Model and GPU', rows: [
      {label: 'Loaded', value: list(runtime.loaded).map(String).join(', ') || 'none'},
      ...gpus.flatMap((g, i) => [{label: `${gpuName(g.name) || `GPU ${i}`} free`, value: `${fmtBytes(g.vram_free) ?? '—'}${fmtBytes(g.vram_total) ? ` of ${fmtBytes(g.vram_total)}` : ''}`},
        {label: `${gpuName(g.name) || `GPU ${i}`} busy`, value: num(g.utilization_percent) === null ? '—' : `${g.utilization_percent} %`}]),
    ]},
    {id: 'queue', title: 'Queue', rows: [
      {label: 'Waiting', value: fmtCount(queue.queued) ?? '—'}, {label: 'Running', value: fmtCount(queue.running) ?? '—'},
      {label: 'Timed out, last hour', value: fmtCount(errors.timeouts_expired_jobs) ?? '—'},
    ]},
    {id: 'tasks', title: 'What it does', rows: taskRows(ai),
      footer: `last ${num(rec(ai?.requests).window_days) ?? 7} days · AIAD's own request record`},
    libraryCard(ai), sourcesCard(ai),
    {id: 'checked', title: 'Checked answers by task', rows: byTaskRows(list(validation.by_task), (r) => (num(r.pass_rate) === null ? '—' : `${pct(r.pass_rate)} % pass`),
      (r) => (num(r.pass_rate) !== null && (r.pass_rate as number) < 0.5 ? 'crit' : undefined)), footer: 'Pass: every number matches its evidence'},
    {id: 'jobs', title: 'AI jobs', rows: list(ai?.jobs).map(rec).map((j) => ({label: String(j.name ?? j.id ?? ''), value: `${String(j.status ?? '—')} · ${when(j.last_run_at) || 'never run'}`}))},   // T-2142: with the date: a run days ago never reads as today
    {id: 'admission', title: 'Where each task runs', rows: Object.entries(rec(runtime.admission)).map(([task, d]) => ({label: plainTask(task),
      value: [str(rec(d).action), str(rec(d).model_id)].filter(Boolean).join(' · ') || '—'}))},
  ];
}

/** News › Knowledge KPIs (spec 6.9): Documents, Added today, Last update, Answers that pass, Explaining ideas, Your ratings. */
/** T-1632: a slow status read says 'AI busy · status N s old' (the News rule, model.aiStatus), not the board's slow text. */
const busyText = (status: AiStatusView) => (status.kind === 'busy' ? status.text : '');

export function knowledgeKpis(ai: OpsBoardAi | undefined | null, status: AiStatusView = aiStatus(ai)): AiKpi[] {
  const on = aiIsOn(ai);
  const k = rec(ai?.knowledge);
  const useful = rec(ai?.usefulness), validation = rec(useful.validation), ratings = rec(useful.ratings);
  const explain = rec(list(validation.by_task).map(rec).find((r) => r.task === 'market-explain-decision'));
  const base = {asOf: str(ai?.fetched_at), staleAfterS: AI_STALE_AFTER_S};
  if (!on || !Object.keys(k).length) {
    const why = on ? 'AIAD sent no knowledge summary' : busyText(status) || undefined;
    const off = (id: string, label: string, help: string, source: string): AiKpi => ({...offKpi(id, label, help, source, ai), ...(why ? {reason: why, loading: false} : {})});
    return [
      off('docs', 'Documents', 'Documents the local AI can search', 'ai.knowledge.documents'),
      off('today', 'Added today', 'News and notes added today', 'ai.knowledge.indexed_today'),
      off('last', 'Last update', 'When the AI last added something', 'ai.knowledge.last_ingest_age_seconds'),
      off('pass', 'Answers that pass', 'Checked answers whose numbers match their evidence, 7 days', 'ai.usefulness.validation.pass_rate'),
      off('explain', 'Explaining ideas', 'Pass rate of the answers that explain an idea', 'validation.by_task[market-explain-decision]'),
      off('ratings', 'Your ratings', 'Whether your ratings of answers are collected', 'ai.usefulness.ratings.state'),
    ];
  }
  const age = fmtAge(k.last_ingest_age_seconds);
  const pass = num(validation.pass_rate), ex = num(explain.pass_rate);
  return [
    {id: 'docs', label: 'Documents', value: fmtCount(k.documents), change: 'in the library', help: 'Documents the local AI can search', source: 'ai.knowledge.documents', ...base},
    {id: 'today', label: 'Added today', value: fmtCount(k.indexed_today), change: 'news and notes', help: 'News and notes added today', source: 'ai.knowledge.indexed_today', ...base},
    {id: 'last', label: 'Last update', value: age ? age.split(' ')[0] : null, unit: age ? `${age.split(' ')[1]} ago` : undefined,
      numeric: num(k.last_ingest_age_seconds), rules: [{op: '>', value: 6 * 3600, state: 'act'}],
      reason: age ? undefined : 'no ingest time reported', help: 'When the AI last added something', source: 'ai.knowledge.last_ingest_age_seconds', ...base},
    {id: 'pass', label: 'Answers that pass', value: pct(pass), unit: '%', change: '7 days', numeric: pass === null ? null : pass * 100,
      rules: [{op: '<', value: 50, state: 'crit'}, {op: '<', value: 70, state: 'act'}], reason: pass === null ? 'no answer was checked in 7 days' : undefined,
      help: 'Checked answers whose numbers match their evidence, 7 days', source: 'ai.usefulness.validation.pass_rate', ...base},
    {id: 'explain', label: 'Explaining ideas', value: pct(ex), unit: '% pass', change: num(explain.runs) !== null ? `${fmtCount(explain.runs)} answers` : undefined,
      numeric: ex === null ? null : ex * 100, rules: [{op: '<', value: 50, state: 'crit'}, {op: '<', value: 70, state: 'act'}],
      reason: ex === null ? 'no idea explanation was checked' : undefined, help: 'Pass rate of the answers that explain an idea',
      source: 'validation.by_task[market-explain-decision]', ...base},
    {id: 'ratings', label: 'Your ratings', value: ratings.state === 'NOT_RECORDED' || !ratings.state ? 'None' : String(ratings.state),
      change: ratings.state === 'NOT_RECORDED' || !ratings.state ? 'not collected' : undefined, help: 'Whether your ratings of answers are collected',
      source: 'ai.usefulness.ratings.state', ...base},
  ];
}

/** News › Knowledge cards. */
/** Plain words for AIAD's knowledge source types. AIAD sends `sourceTypes: [{sourceType, count}]`
 * (aiad/knowledge/store.py); the card read `type` / `name`, so live it showed 14,343 and 4,521 with no label (23 Oct). */
const SOURCE_TYPE_WORDS: Record<string, string> = {
  news: 'News stories', market_event: 'Market events', orchestrator_evidence: 'Desk evidence', evidence: 'Desk evidence',
  research: 'Research notes', report: 'Reports', daily_report: 'Daily reports', document: 'Documents', note: 'Notes',
  // T-2143: what the live library holds (29 Oct: market_news, news, orchestrator_decision, orchestrator_review)
  market_news: 'News stories (older server copy)', orchestrator_decision: 'Desk decisions', orchestrator_review: 'Idea reviews',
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

/** A GPU's name without the vendor words that every card repeats ("NVIDIA GeForce RTX 2060 SUPER" -> "RTX 2060 SUPER"). */
export function gpuName(name: unknown): string {
  return String(name ?? '').replace(/^\s*(NVIDIA|AMD|Intel\(R\))\s+(GeForce\s+|Radeon\s+)?/i, '').trim();
}

export function knowledgeCards(ai: OpsBoardAi | undefined | null, status: AiStatusView = aiStatus(ai)): AiCardSpec[] {
  const on = aiIsOn(ai);
  const k = rec(ai?.knowledge);
  const validation = rec(rec(ai?.usefulness).validation);
  const why = !ai ? 'the operations board has not answered yet' : !on ? (busyText(status) || ai.message || AI_OFF_TEXT) : !Object.keys(k).length ? 'AIAD sent no knowledge summary' : '';
  const read: AiCardSpec = why ? {id: 'read', title: 'What it has read', state: 'na', reason: why}
    : {id: 'read', title: 'What it has read', rows: list(k.source_types).map((t) => {
      const r = rec(t);
      return typeof t === 'string' ? {label: sourceTypeLabel(t), value: ''}
        : {label: sourceTypeLabel(r.sourceType ?? r.source_type ?? r.type ?? r.name), value: fmtCount(r.documents ?? r.count) ?? ''};
    }), footer: [fmtCount(k.chunks) ? `${fmtCount(k.chunks)} chunks` : null, str(k.reason)].filter(Boolean).join(' · ') || undefined};
  return [
    read,
    on ? {id: 'checked', title: 'Checked answers by task', rows: byTaskRows(list(validation.by_task), (r) => (num(r.pass_rate) === null ? '—' : `${pct(r.pass_rate)} % pass`),
      (r) => (num(r.pass_rate) !== null && (r.pass_rate as number) < 0.5 ? 'crit' : undefined)), footer: 'Pass: every number matches its evidence'}
      : {id: 'checked', title: 'Checked answers by task', state: 'na', reason: why},
    {id: 'where', title: 'Where its answers appear', rows: [
      {label: 'Desk: AI note on a card', value: 'labelled'}, {label: 'News: story summaries', value: 'labelled'},
      {label: 'Dashboard: research on a stock', value: 'labelled'}], footer: 'Each names its provider · not advice'},
    {id: 'off', title: 'When the AI is off', text: 'The pages work without it: cards show the facts and say "AI is off". Start it on System › AI or with mm ai on.'},
  ];
}
