// T-1217 / T-1219: the AI board's mapper. It turns GET /api/ideas/operations/board (mm.operations_board.v1, typed in
// hooks/useOpsBoard.ts, built by core/orchestrator/ops_board.py) into the words and formatted numbers the dumb
// primitives show. Formatting only: every state (health, DEGRADING, freshness over budget, AI UNAVAILABLE) is decided
// by the server and passed through; nothing here compares, sums or thresholds a number.
import type {ChipState} from '@/components/ui';
import {istClockLabel, istDateWeekday} from '@/lib/ist-format';
import {durationOrNull} from '@/lib/ui-core/age.js';
import {percentOf} from '@/lib/ui-core/money.js';

// T-2507 audit M5: the shared percent rule (lib/ui-core/money.js), null when the value is missing
const percentOrNull = (rate: unknown, digits: number): string | null => (num(rate) === null ? null : percentOf(rate as number, digits));
import type {BoardHealth, OpsBoard, OpsBoardHeader, OpsSystemCard} from '@/hooks/useOpsBoard';

export const AI_OFF_TEXT = 'AI is off (on demand; trading never waits on it)';
/** T-1296: the server's words when AIAD is running but its status read took too long (ops_board AI_SLOW_MESSAGE). */
export const AI_SLOW_PREFIX = 'AI is running but its status read was too slow';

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


// ── AI on / busy / off (T-1296) ─────────────────────────────────────────────────────────────────────────────

export type AiKind = 'on' | 'busy' | 'off' | 'unknown';
export interface AiStatusView { kind: AiKind; text: string }

/**
 * T-1296 (live 22 Oct: News said 'AI is off: not analysed' while the model answered): a slow status read is AI busy,
 * never AI off. `lastOkAt` = fetched_at of the last read that answered, so the trader sees how old the facts are.
 */
export function aiStatus(ai: {state?: unknown; message?: unknown} | null | undefined, lastOkAt: string | null = null, now = Date.now(),
  model: {state?: unknown} | null = null): AiStatusView {
  if (ai?.state === 'OK') return {kind: 'on', text: 'AI on'};
  // T-3953 (live 17 Nov: News 'Stored · AI is off' while the AI page said 'Ready qwen3 8b'): when the activity report is
  // not OK, the model's own check (GET /ai/model) decides, as on the AI page (ai-screens systemAiKpis). Unavailable or
  // unread falls through to the activity report's words.
  const word = typeof model?.state === 'string' ? model.state : '';
  if (word === 'loaded') return {kind: 'on', text: 'AI on'};
  if (word === 'idle') return {kind: 'on', text: 'AI on · the model loads on the first question'};
  if (word === 'loading') return {kind: 'busy', text: 'AI starting'};
  if (!ai) return {kind: 'unknown', text: 'AI status not read yet'};
  const message = str(ai.message);
  if (message && message.startsWith(AI_SLOW_PREFIX)) {
    const at = lastOkAt ? Date.parse(lastOkAt) : NaN;
    const age = Number.isFinite(at) ? durationOrNull((now - at) / 1000) : null;
    return {kind: 'busy', text: age ? `AI busy · status ${age} old` : 'AI busy · status not read yet'};
  }
  return {kind: 'off', text: message || AI_OFF_TEXT};
}

// ── header strip ──────────────────────────────────────────────────────────────────────────────────────────────

export interface HeaderView {
  overall: {state: ChipState; label?: string};
  degrading: string[];
  session: string | null;
  watchdog: {state: ChipState; detail: string | null; title: string | null; memory: string | null};
  incidents: {state: ChipState; count: string | null; detail: string | null; latest: string | null};
  computedAt: string | null;
}

// T-3855: Kite API use is not mapped here. The header's top-level kite_usage.families are ONE account's counts
// (kite_limiter.usage_by_key keeps them for a one-key machine); the one reader is System › Kite and accounts
// (components/system/kite-usage.js), which shows every key by its account.
export function mapHeader(header: OpsBoardHeader | undefined, computedAt?: string, labels: Record<string, string> = {}): HeaderView {
  const h = header || ({} as OpsBoardHeader);
  const wd = rec(h.watchdog);
  const inc = rec(h.incidents_today);
  const latest = rec(list(inc.latest)[0]);
  return {
    overall: overallChip(h.overall),
    degrading: list(h.degrading).map((id) => labels[String(id)] || String(id)),
    session: str(h.market_session),
    watchdog: {state: healthChip(wd.status), detail: durationOrNull(wd.age_seconds) ? `checked ${durationOrNull(wd.age_seconds)} ago` : null,
      title: str(wd.reason), memory: str(wd.memory)},   // T-1665: the dev memory guard's plain line
    incidents: {state: healthChip(inc.status), count: fmtCount(inc.count),
      detail: num(inc.needs_human) !== null ? `${fmtCount(inc.needs_human)} need you` : null,
      latest: str(latest.title) ? `${latest.title}${istClockLabel(latest.at) ? ` · ${istClockLabel(latest.at)}` : ''}` : null},
    computedAt: istClockLabel(computedAt),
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
  freshness: {state: ChipState; detail: string; age: string | null; closed?: boolean; glance?: string} | null;
  footer: string;
}

/** System 14 Nov ("market data 18 h · late" against a 5 min budget on a Saturday): the data age only counts against its
 *  budget while the market trades. Off-market (the server's `market_trading` false, from the session owner) the card says
 *  when the market last updated it ("Last market update Fri 13 Nov · market closed"), never late. `computedAt`: the
 *  board's computed_at, the instant the age is counted back from. */
function cardFreshness(fresh: OpsSystemCard['freshness'], computedAt?: string | null): SystemCardView['freshness'] {
  if (!fresh) return null;
  const freshAge = durationOrNull(fresh.age_seconds);
  if (fresh.market_trading === false && !fresh.over_budget) {
    const at = computedAt && num(fresh.age_seconds) !== null ? Date.parse(computedAt) - fresh.age_seconds! * 1000 : NaN;
    const day = Number.isFinite(at) ? istDateWeekday(at) : '';
    const when = day || (freshAge ? `${freshAge} ago` : 'not known');
    return {state: 'OFF', detail: `Last market update ${when} · market closed`, glance: `${when} · closed`, age: freshAge, closed: true};
  }
  return {state: fresh.over_budget || (num(fresh.age_seconds) !== null && num(fresh.budget_seconds) !== null
      && fresh.age_seconds! > fresh.budget_seconds!) ? 'STALE' : freshAge === null ? 'UNAVAILABLE' : 'LIVE',
    detail: freshAge === null ? 'no data age' : `data ${freshAge} old${num(fresh.budget_seconds) !== null ? ` (budget ${durationOrNull(fresh.budget_seconds)})` : ''}`, age: freshAge};
}

export function mapSystemCard(card: OpsSystemCard, computedAt: string | null = null): SystemCardView {
  const fresh = card.freshness;
  const ai = card.id === 'ai';
  const stats: Stat[] = [
    // T-2507 L (design 8.3: p95 -> "Slow replies"): plain labels where the card shows them ("more"); the keys keep the terms
    {key: 'p50', label: 'Typical reply', value: fmtMs(card.p50_ms)},
    {key: 'p95', label: 'Slow replies', value: fmtMs(card.p95_ms)},
    ai ? {key: 'errors', label: 'Errors', value: percentOrNull(card.error_rate, 1)}
      : {key: '5xx', label: 'Server errors', value: percentOrNull(card.rate_5xx, 2)},
    // T-3960: plain labels in the drawer (it prints "label (unit)"): no '5xx', 'Throughput', 'RSS' or 'one core'
    {key: 'throughput', label: 'Requests a minute', value: fmtCount(card.throughput_per_min)},
  ];
  if (!ai) {
    stats.push({key: 'cpu', label: 'Processor use', value: num(card.cpu_percent) === null ? null : `${card.cpu_percent} % of one core`});
    stats.push({key: 'rss', label: 'Memory', value: fmtBytes(card.rss_bytes)});
    // T-4164: a deploy restarts the whole app; the board counts that apart from the service's own restarts, so both are said
    stats.push({key: 'restarts', label: 'Own restarts', value: fmtCount(card.restarts_24h), unit: 'last 24 h'});
    if (num(card.stack_restarts_24h) !== null) stats.push({key: 'stack_restarts', label: 'Restarts with the whole app', value: fmtCount(card.stack_restarts_24h), unit: 'last 24 h'});
  } else {
    stats.push({key: 'requests', label: 'Requests', value: fmtCount(card.requests_24h), unit: '24 h'});
  }
  // T-3960: the server counts every failed RUN in 24 h (a retried or re-run job counts each time), not the jobs whose
  // latest run failed ("1 job failed"), so the figure is named for what it counts
  if (card.id === 'jobs') stats.push({key: 'failures', label: 'Failed runs, retries included', value: fmtCount(card.batch_failures_24h), unit: '24 h'});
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
    freshness: cardFreshness(fresh, computedAt),
    footer: [card.window || 'last hour', card.baseline_comparable === false && !ai ? 'too few requests to compare with the 7-day baseline' : null]
      .filter(Boolean).join(' · '),
  };
}

// ── the whole board ───────────────────────────────────────────────────────────────────────────────────────────

export interface BoardView {
  header: HeaderView;
  cards: SystemCardView[];
}

export function mapBoard(board: OpsBoard): BoardView {
  const cards = list(board.cards).map((c) => mapSystemCard(c as OpsSystemCard, board.computed_at || null));
  const labels = Object.fromEntries(cards.map((c) => [c.id, c.title]));
  return {header: mapHeader(board.header, board.computed_at, labels), cards};   // T-1403: the AI figures are the AI page (./ai-screens)
}
