// Owner 8 Nov 2026 (Trades rebuild): the Trades page's ONE read, GET /api/trades/personal/view (core/trades/trades_view.py).
// The trades service builds the whole first view when its data changes and serves it from memory; after the first read
// the page asks `?since=<rev>` and gets only the parts that changed (an unchanged view is a few bytes). Pure helpers:
// the read and the merge. Read-only: nothing here places, modifies or cancels an order.
import {trackerBaseUrl} from '@/lib/backend-transport';
import {problem} from '@/lib/personal-trades';
import {DEFAULT_ACCOUNT, withAccount} from '@/lib/account-choice';

export const VIEW_PATH = '/api/trades/personal/view';
// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
export const PARTS = Object.freeze(['open', 'totals', 'closed', 'kite', 'sync']);

/** One read of the view; `since` = the rev the page already holds (null = the whole view); `account` = the viewer's
 *  Kite account choice (T-3419: a, b or both; lib/account-choice), whose rows and figures the server answers. */
export async function getTradesView(since: string | null | undefined, fetcher?: typeof fetch | null, account: string = DEFAULT_ACCOUNT): Promise<Served> {
  const url = withAccount(`${trackerBaseUrl()}${VIEW_PATH}${since ? `?since=${encodeURIComponent(since)}` : ''}`, account);
  let res: Response;
  try { res = await (fetcher || globalThis.fetch)(url, {cache: 'no-store'}); }
  catch { throw new Error('Your trade record could not be reached'); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { const e = new Error(problem(data, res.status, 'Your trade record')) as Error & {status?: number}; e.status = res.status; throw e; }
  return data || {};
}

/** The view the page holds after an answer: a full answer replaces it, a delta replaces only the parts it names. */
export type TradesView = {rev: string | null; builtAt: string | null; parts: Served; choices?: unknown[]; served?: Served[]};
export function mergeView(prev: TradesView | null | undefined, body: Served | null | undefined): TradesView | null {
  if (!body || typeof body !== 'object' || !body.parts) return prev || null;
  const parts = body.full || !prev ? {...body.parts} : {...prev.parts, ...body.parts};
  return {rev: body.rev || prev?.rev || null, builtAt: body.built_at || prev?.builtAt || null, parts,
    choices: Array.isArray(body.account_choices) ? body.account_choices : prev?.choices || [],
    served: Array.isArray(body.accounts) ? body.accounts : prev?.served || []};
}

/** T-3419: whose figures the view holds: 'book' (the main book alone, or a one-account machine), 'both', or 'other'
 *  (a tracked account alone). */
export function viewScope(view: Partial<TradesView> | null | undefined): 'book' | 'both' | 'other' {
  const served = view?.served || [];
  if (served.length > 1) return 'both';
  return served.length === 1 && served[0]?.role !== 'book' && (view?.choices || []).length > 1 ? 'other' : 'book';
}

/** The rows of a part, or [] while it is not ok (the part's own state line says why). */
export const rowsOf = (part: Served | null | undefined): Served[] => (part && part.state === 'ok' && Array.isArray(part.rows) ? part.rows : []);

/** True while an open position is listed (the page then reads the changes every second in session). */
export const hasOpen = (view: Partial<TradesView> | null | undefined): boolean => rowsOf(view?.parts?.open).length > 0;
