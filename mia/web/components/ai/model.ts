// T-1217 / T-1219: the AI board's mapper. It turns GET /api/operations/board (mm.operations_board.v1, typed in
// hooks/useOpsBoard.ts, built by mia/orchestrator/ops_board.py) into the words and formatted numbers the dumb
// primitives show. Formatting only: every state (health, DEGRADING, freshness over budget, AI UNAVAILABLE) is decided
// by the server and passed through; nothing here compares, sums or thresholds a number.
import type {ChipState} from '@/components/ui';
import type {BoardHealth, OpsBoard, OpsBoardAi, OpsBoardHeader, OpsSystemCard} from '@/hooks/useOpsBoard';

export const AI_OFF_TEXT = 'AI is off (on demand; trading never waits on it)';
export const AI_ON_COMMAND = 'mm ai on';
export const DASH = null;   // StatTile shows null as an em dash read as "unavailable"

type Rec = Record<string, unknown>;
const rec = (v: unknown): Rec => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Rec) : {});
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === 'string' && v ? v : null);
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);

/** Server health word -> chip state. Unknown words show as UNAVAILABLE, never as healthy. */
export function healthChip(health: unknown): ChipState {
  return health === 'OK' || health === 'WARN' || health === 'FAULT' ? health : 'UNAVAILABLE';
}

/** Header overall (OK / DEGRADED / FAULT / UNAVAILABLE) -> chip state. */
export function overallChip(overall: unknown): {state: ChipState; label?: string} {
  if (overall === 'OK') return {state: 'OK'};
  if (overall === 'DEGRADED') return {state: 'WARN', label: 'DEGRADED'};
  if (overall === 'FAULT') return {state: 'FAULT'};
  return {state: 'UNAVAILABLE'};
}

export function fmtMs(v: unknown): string | null {
  const n = num(v);
  if (n === null) return null;
  return n >= 1000 ? `${(n / 1000).toFixed(n >= 10_000 ? 0 : 1)} s` : `${Math.round(n)} ms`;
}

export function fmtPercent(rate: unknown, digits = 1): string | null {
  const n = num(rate);
  return n === null ? null : `${(n * 100).toFixed(digits)} %`;
}

export function fmtBytes(v: unknown): string | null {
  const n = num(v);
  if (n === null) return null;
  if (n >= 1024 ** 3) return `${(n / 1024 ** 3).toFixed(1)} GB`;
  return `${Math.round(n / 1024 ** 2)} MB`;
}

export function fmtCount(v: unknown): string | null {
  const n = num(v);
  return n === null ? null : n.toLocaleString('en-IN', {maximumFractionDigits: 2});
}

export function fmtAge(seconds: unknown): string | null {
  const n = num(seconds);
  if (n === null) return null;
  if (n < 120) return `${Math.max(0, Math.round(n))} s`;
  if (n < 5400) return `${Math.round(n / 60)} min`;
  if (n < 172_800) return `${Math.round(n / 3600)} h`;
  return `${Math.round(n / 86_400)} d`;
}

/** 'HH:MM IST' for an ISO time, or null. */
export function fmtIst(iso: unknown): string | null {
  const s = str(iso);
  if (!s) return null;
  const at = new Date(s);
  if (Number.isNaN(at.getTime())) return null;
  return `${at.toLocaleTimeString('en-IN', {hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Kolkata'})} IST`;
}

// ── header strip ──────────────────────────────────────────────────────────────────────────────────────────────

export interface HeaderView {
  overall: {state: ChipState; label?: string};
  degrading: string[];
  session: string | null;
  kite: {state: ChipState; label: string; detail: string | null};
  watchdog: {state: ChipState; detail: string | null; title: string | null};
  incidents: {state: ChipState; count: string | null; detail: string | null; latest: string | null};
  computedAt: string | null;
}

const KITE_CHIP: Record<string, ChipState> = {OK: 'OK', NEAR_LIMIT: 'WARN', AT_LIMIT: 'FAULT'};

export function mapHeader(header: OpsBoardHeader | undefined, computedAt?: string, labels: Record<string, string> = {}): HeaderView {
  const h = header || ({} as OpsBoardHeader);
  const kite = rec(h.kite_usage);
  const kiteStatus = str(kite.status);
  const families = Object.entries(rec(kite.families))
    .map(([name, f]) => `${name} ${fmtCount(rec(f).requests_last_hour) ?? '—'}/h`);
  const wd = rec(h.watchdog);
  const inc = rec(h.incidents_today);
  const latest = rec(list(inc.latest)[0]);
  return {
    overall: overallChip(h.overall),
    degrading: list(h.degrading).map((id) => labels[String(id)] || String(id)),
    session: str(h.market_session),
    kite: {state: (kiteStatus && KITE_CHIP[kiteStatus]) || 'UNAVAILABLE', label: kiteStatus ? kiteStatus.replace('_', ' ') : 'UNAVAILABLE',
      detail: families.length ? families.join(' · ') : str(kite.reason)},
    watchdog: {state: healthChip(wd.status), detail: fmtAge(wd.age_seconds) ? `checked ${fmtAge(wd.age_seconds)} ago` : null,
      title: str(wd.reason)},
    incidents: {state: healthChip(inc.status), count: fmtCount(inc.count),
      detail: num(inc.needs_human) !== null ? `${fmtCount(inc.needs_human)} need you` : null,
      latest: str(latest.title) ? `${latest.title}${fmtIst(latest.at) ? ` · ${fmtIst(latest.at)}` : ''}` : null},
    computedAt: fmtIst(computedAt),
  };
}

// ── one system card ───────────────────────────────────────────────────────────────────────────────────────────

export interface Stat { key: string; label: string; value: string | null; unit?: string }

export interface SystemCardView {
  id: string;
  title: string;
  service: string;
  health: ChipState;
  degrading: boolean;
  reasons: string[];
  message: string | null;
  stats: Stat[];
  sparkline: Array<number | null>;
  sparklineLabel: string;
  freshness: {state: ChipState; detail: string} | null;
  footer: string;
}

export function mapSystemCard(card: OpsSystemCard): SystemCardView {
  const fresh = card.freshness;
  const freshAge = fresh ? fmtAge(fresh.age_seconds) : null;
  const ai = card.id === 'ai';
  const stats: Stat[] = [
    {key: 'p50', label: 'p50', value: fmtMs(card.p50_ms)},
    {key: 'p95', label: 'p95', value: fmtMs(card.p95_ms)},
    ai ? {key: 'errors', label: 'Errors', value: fmtPercent(card.error_rate)}
      : {key: '5xx', label: '5xx', value: fmtPercent(card.rate_5xx, 2)},
    {key: 'throughput', label: 'Throughput', value: fmtCount(card.throughput_per_min), unit: '/min'},
  ];
  if (!ai) {
    stats.push({key: 'cpu', label: 'CPU', value: num(card.cpu_percent) === null ? null : `${card.cpu_percent} %`, unit: 'one core'});
    stats.push({key: 'rss', label: 'Memory', value: fmtBytes(card.rss_bytes), unit: 'RSS'});
    stats.push({key: 'restarts', label: 'Restarts', value: fmtCount(card.restarts_24h), unit: '24 h'});
  } else {
    stats.push({key: 'requests', label: 'Requests', value: fmtCount(card.requests_24h), unit: '24 h'});
  }
  if (card.id === 'jobs') stats.push({key: 'failures', label: 'Failed jobs', value: fmtCount(card.batch_failures_24h), unit: '24 h'});
  return {
    id: card.id,
    title: card.label || card.id,
    service: card.service,
    health: healthChip(card.health as BoardHealth),
    degrading: card.degrading === true,
    reasons: list(card.degrading_reasons).map(String),
    message: str(card.message),
    stats,
    sparkline: list(card.sparkline).map((v) => num(v)),
    sparklineLabel: `${card.label || card.id}: ${str(card.sparkline_metric) || 'mean latency per hour, last 24 h'}`,
    freshness: fresh
      ? {state: fresh.over_budget || (num(fresh.age_seconds) !== null && num(fresh.budget_seconds) !== null
          && fresh.age_seconds! > fresh.budget_seconds!) ? 'STALE' : freshAge === null ? 'UNAVAILABLE' : 'LIVE',
        detail: freshAge === null ? 'no data age' : `data ${freshAge} old${num(fresh.budget_seconds) !== null ? ` (budget ${fmtAge(fresh.budget_seconds)})` : ''}`}
      : null,
    footer: [card.window || 'last hour', card.baseline_comparable === false && !ai ? 'too few requests to compare with the 7-day baseline' : null]
      .filter(Boolean).join(' · '),
  };
}

// ── AI section ────────────────────────────────────────────────────────────────────────────────────────────────

export interface KnowledgeView {
  state: ChipState;
  reason: string | null;
  stats: Stat[];
  sources: string;
}

export function mapKnowledge(ai: OpsBoardAi | undefined): KnowledgeView {
  const on = ai?.state === 'OK';
  const k = rec(ai?.knowledge);
  if (!on || !Object.keys(k).length) {
    return {state: 'UNAVAILABLE', reason: on ? 'AIAD sent no knowledge summary' : (ai?.message || AI_OFF_TEXT), stats: [
      {key: 'documents', label: 'Documents', value: null}, {key: 'chunks', label: 'Chunks', value: null},
      {key: 'today', label: 'Indexed today', value: null}, {key: 'last', label: 'Last ingest', value: null},
    ], sources: ''};
  }
  const age = fmtAge(k.last_ingest_age_seconds);
  return {
    state: k.state === 'OK' ? 'LIVE' : 'UNAVAILABLE',
    reason: str(k.reason),
    stats: [
      {key: 'documents', label: 'Documents', value: fmtCount(k.documents)},
      {key: 'chunks', label: 'Chunks', value: fmtCount(k.chunks)},
      {key: 'today', label: 'Indexed today', value: fmtCount(k.indexed_today)},
      {key: 'last', label: 'Last ingest', value: age, unit: age ? 'ago' : undefined},
    ],
    sources: list(k.source_types).map((t) => (typeof t === 'string' ? t : str(rec(t).type) || str(rec(t).name) || '')).filter(Boolean).join(' · '),
  };
}

export interface HelpedRow { task: string; calls: string; ok: string; failed: string }
export interface UsefulRow { task: string; runs: string; passed: string; failed: string; rate: string }
export interface JobRow { id: string; name: string; status: string; last: string; every: string }

export interface AiSectionView {
  on: boolean;
  message: string;
  reason: string | null;
  fetchedAt: string | null;
  runtime: {state: ChipState; label: string; models: string; installed: string; gpus: Stat[]; admission: string};
  queue: Stat[];
  answers: Stat[];
  usefulness: {note: string; rate: string | null; judged: string | null; rows: UsefulRow[]};
  helped: {state: ChipState; reason: string | null; window: string | null; rows: HelpedRow[]};
  jobs: JobRow[];
  knowledge: KnowledgeView;
}

const RUNTIME_CHIP: Record<string, ChipState> = {READY: 'OK', BLOCKED: 'WARN', NO_MODEL: 'WARN'};

function fmtInterval(seconds: unknown): string {
  const n = num(seconds);
  if (n === null) return '—';
  if (n >= 86_400) return `${Math.round(n / 86_400)} d`;
  if (n >= 3600) return `${Math.round(n / 3600)} h`;
  if (n >= 60) return `${Math.round(n / 60)} min`;
  return `${n} s`;
}

export function mapAiSection(ai: OpsBoardAi | undefined): AiSectionView {
  const on = ai?.state === 'OK';
  const runtime = rec(ai?.runtime);
  const queue = rec(ai?.queue);
  const latency = rec(ai?.latency);
  const errors = rec(ai?.errors);
  const useful = rec(ai?.usefulness);
  const validation = rec(useful.validation);
  const ratings = rec(useful.ratings);
  const helped = ai?.helped || {state: 'UNAVAILABLE', by_task: []};
  const runtimeState = str(runtime.state);
  return {
    on,
    message: on ? '' : (ai?.message || AI_OFF_TEXT),
    reason: str(ai?.reason),
    fetchedAt: fmtIst(ai?.fetched_at),
    runtime: {
      state: on ? (runtimeState && RUNTIME_CHIP[runtimeState]) || 'UNAVAILABLE' : 'UNAVAILABLE',
      label: on && runtimeState ? runtimeState.replace('_', ' ') : 'UNAVAILABLE',
      models: list(runtime.loaded).map(String).join(', ') || (on ? 'none loaded' : '—'),
      installed: list(runtime.installed).map(String).join(', '),
      gpus: list(runtime.gpus).flatMap((g, i) => {
        const gpu = rec(g);
        const name = str(gpu.name) || `GPU ${i}`;
        return [
          {key: `vram-${i}`, label: `${name} VRAM free`, value: fmtBytes(gpu.vram_free), unit: fmtBytes(gpu.vram_total) ? `of ${fmtBytes(gpu.vram_total)}` : undefined},
          {key: `util-${i}`, label: `${name} busy`, value: num(gpu.utilization_percent) === null ? null : `${gpu.utilization_percent} %`},
        ];
      }),
      admission: Object.entries(rec(runtime.admission))
        .map(([cap, d]) => `${cap}: ${str(rec(d).action) || '—'}${str(rec(d).model_id) ? ` (${rec(d).model_id})` : ''}`).join(' · '),
    },
    queue: [
      {key: 'queued', label: 'Queued', value: on ? fmtCount(queue.queued) : null},
      {key: 'running', label: 'Running', value: on ? fmtCount(queue.running) : null},
      {key: 'expired', label: 'Timed out', value: on ? fmtCount(errors.timeouts_expired_jobs) : null, unit: 'last hour'},
    ],
    answers: [
      {key: 'requests', label: 'Answers', value: on ? fmtCount(errors.requests) : null, unit: '24 h'},
      {key: 'p50', label: 'p50', value: on ? fmtMs(num(latency.p50_seconds) === null ? null : (latency.p50_seconds as number) * 1000) : null},
      {key: 'p95', label: 'p95', value: on ? fmtMs(num(latency.p95_seconds) === null ? null : (latency.p95_seconds as number) * 1000) : null},
      {key: 'errors', label: 'Errors', value: on ? fmtPercent(errors.error_rate) : null, unit: on && num(errors.errors) !== null ? `${errors.errors} failed` : undefined},
    ],
    usefulness: {
      note: str(ratings.note) || 'No usefulness rating is collected yet; the validator pass rate is shown instead.',
      rate: on ? fmtPercent(validation.pass_rate, 0) : null,
      judged: on ? fmtCount(validation.judged) : null,
      rows: list(validation.by_task).map((r) => {
        const row = rec(r);
        return {task: String(row.task ?? ''), runs: fmtCount(row.runs) ?? '—', passed: fmtCount(row.validated_pass) ?? '—',
          failed: fmtCount(row.validated_fail) ?? '—', rate: fmtPercent(row.pass_rate, 0) ?? '—'};
      }),
    },
    helped: {
      state: helped.state === 'OK' ? 'LIVE' : 'UNAVAILABLE',
      reason: str(helped.reason),
      window: str(helped.window),
      rows: list(helped.by_task).map((r) => {
        const row = rec(r);
        return {task: String(row.task ?? ''), calls: fmtCount(row.calls) ?? '0', ok: fmtCount(row.ok) ?? '0', failed: fmtCount(row.failed) ?? '0'};
      }),
    },
    jobs: list(ai?.jobs).map((j) => {
      const job = rec(j);
      return {id: String(job.id ?? job.name ?? ''), name: String(job.name ?? job.id ?? ''), status: String(job.status ?? '—'),
        last: fmtIst(job.last_run_at) || '—', every: fmtInterval(job.interval_seconds)};
    }),
    knowledge: mapKnowledge(ai),
  };
}

// ── the whole board ───────────────────────────────────────────────────────────────────────────────────────────

export interface BoardView {
  header: HeaderView;
  cards: SystemCardView[];
  ai: AiSectionView;
}

export function mapBoard(board: OpsBoard): BoardView {
  const cards = list(board.cards).map((c) => mapSystemCard(c as OpsSystemCard));
  const labels = Object.fromEntries(cards.map((c) => [c.id, c.title]));
  return {header: mapHeader(board.header, board.computed_at, labels), cards, ai: mapAiSection(board.ai)};
}
