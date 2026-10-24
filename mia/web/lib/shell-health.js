// T-1697: the Market panel's System pill on every page needs three facts of the operations board (GET /api/operations/
// board on decisions, mm.operations_board.v1): its overall verdict, today's incident count and when it was computed. The
// whole board is ~57 KB (10 KB gzip) of cards, sparklines and the AI section and was read by every page every 15 s; the
// web server's GET /api/shell/health (app/api/shell/health/route.js) answers only this lean view of it (~0.2 KB). The
// System and News pages still read the full board for their own cards. Pure, no imports (the shell loads it everywhere).

export const OPS_BOARD_SCHEMA = 'mm.operations_board.v1';
export const SHELL_HEALTH_SCHEMA = 'mm.shell_health.v1';
export const SHELL_HEALTH_PATH = '/api/shell/health';

/** The lean view of one operations board body, or null when it is not a board (an unknown schema is never "OK"). */
export function shellHealth(board) {
  if (!board || typeof board !== 'object' || board.schema !== OPS_BOARD_SCHEMA) return null;
  const header = board.header && typeof board.header === 'object' ? board.header : {};
  const count = header.incidents_today && Number.isFinite(header.incidents_today.count) ? header.incidents_today.count : null;
  return {schema: SHELL_HEALTH_SCHEMA, computed_at: typeof board.computed_at === 'string' ? board.computed_at : null,
    header: {overall: typeof header.overall === 'string' ? header.overall : null, incidents_today: {count}}};
}

/** The shell's reading of its answer: the lean view when it is one, else null (the pill then says UNAVAILABLE). */
export const shellHealthOf = (body) => (body && body.schema === SHELL_HEALTH_SCHEMA ? body : null);
