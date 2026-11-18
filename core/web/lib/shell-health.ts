// T-1697: the header strip on every page needs a few facts of the operations board (GET /api/ideas/operations/board on
// decisions, mm.operations_board.v1). The whole board is ~57 KB (10 KB gzip) of cards, sparklines and the AI section and
// was read by every page every 15 s; the web server's GET /api/shell/health (app/api/shell/health/route.js) answers only
// this lean view of it. T-2509 W: the view is the board's two server-built header facts, passed through as they come:
// header.readiness (the Ready chip, lib/readiness.ts) and header.data (the Data chip, lib/data-freshness.ts). Nothing is
// computed here or in the chips. Pure, no imports (the shell loads it everywhere).

export const OPS_BOARD_SCHEMA = 'mm.operations_board.v1';
export const SHELL_HEALTH_SCHEMA = 'mm.shell_health.v1';
export const SHELL_HEALTH_PATH = '/api/shell/health';

type Obj = Record<string, unknown>;
const obj = (v: unknown): Obj | null => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Obj) : null);

/** The lean view of one operations board body, or null when it is not a board (an unknown schema is never "OK"). An
 *  older board without the two blocks gives a header without them (the chips then say "Not checked"). */
export type ShellHealth = {schema: string; computed_at: string | null; header: {readiness?: unknown; data?: unknown}};
export function shellHealth(input: unknown): ShellHealth | null {
  const board = obj(input);
  if (!board || board.schema !== OPS_BOARD_SCHEMA) return null;
  const header = obj(board.header) || {};
  return {schema: SHELL_HEALTH_SCHEMA, computed_at: typeof board.computed_at === 'string' ? board.computed_at : null,
    header: {...(obj(header.readiness) ? {readiness: header.readiness} : {}), ...(obj(header.data) ? {data: header.data} : {})}};
}

/** The shell's reading of its answer: the lean view when it is one, else null (the chips then say not known). */
export const shellHealthOf = (body: unknown): ShellHealth | null => (body && (body as Obj).schema === SHELL_HEALTH_SCHEMA ? (body as ShellHealth) : null);
