// T-1697: the header strip on every page needs a few facts of the operations board (GET /api/operations/board on
// decisions, mm.operations_board.v1). The whole board is ~57 KB (10 KB gzip) of cards, sparklines and the AI section and
// was read by every page every 15 s; the web server's GET /api/shell/health (app/api/shell/health/route.js) answers only
// this lean view of it (under 1 KB). T-2507 (design 8.1 / 8.2): the view feeds the Ready chip (header.overall and
// header.causes, lib/readiness.js headerReadiness) and the Data chip's capture part (the collector and market-data cards,
// lib/data-freshness.js). Interim until the board serves header.readiness and header.data itself (T-2509): those two
// blocks are passed through as they come, and the chips read them first. Pure, no imports (the shell loads it everywhere).

export const OPS_BOARD_SCHEMA = 'mm.operations_board.v1';
export const SHELL_HEALTH_SCHEMA = 'mm.shell_health.v1';
export const SHELL_HEALTH_PATH = '/api/shell/health';
/** The board cards the Data chip reads: the collector (live-signals) and the market data service. */
export const CAPTURE_CARDS = Object.freeze(['live-signals', 'market-data']);

const obj = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : null);
const text = v => (typeof v === 'string' ? v : null);

/** The lean view of one operations board body, or null when it is not a board (an unknown schema is never "OK"). */
export function shellHealth(board) {
  if (!board || typeof board !== 'object' || board.schema !== OPS_BOARD_SCHEMA) return null;
  const header = obj(board.header) || {};
  const count = header.incidents_today && Number.isFinite(header.incidents_today.count) ? header.incidents_today.count : null;
  const causes = (Array.isArray(header.causes) ? header.causes : []).filter(obj)
    .map(c => ({id: text(c.id), label: text(c.label), status: text(c.status), reason: text(c.reason)}));
  const capture = Object.fromEntries((Array.isArray(board.cards) ? board.cards : []).filter(c => obj(c) && CAPTURE_CARDS.includes(c.id))
    .map(c => [c.id, {label: text(c.label), health: text(c.health), resting: c.resting === true, message: text(c.message),
      freshness: obj(c.freshness) ? {age_seconds: Number.isFinite(c.freshness.age_seconds) ? c.freshness.age_seconds : null,
        over_budget: c.freshness.over_budget === true, market_trading: typeof c.freshness.market_trading === 'boolean' ? c.freshness.market_trading : null} : null}]));
  return {schema: SHELL_HEALTH_SCHEMA, computed_at: text(board.computed_at),
    header: {overall: text(header.overall), incidents_today: {count}, causes,
      ...(obj(header.readiness) ? {readiness: header.readiness} : {}), ...(obj(header.data) ? {data: header.data} : {})},
    capture};
}

/** The shell's reading of its answer: the lean view when it is one, else null (the chips then say not known). */
export const shellHealthOf = (body) => (body && body.schema === SHELL_HEALTH_SCHEMA ? body : null);
