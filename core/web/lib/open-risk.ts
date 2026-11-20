// T-2507 (owner 31 Oct 2026, design 8.1 / 8.2): the ONE reader of the money at risk at your stops.
//   openRiskTotal: the header's "3 open · ₹16,394 at stops" (GET /api/ideas/risk-day open_risk and its open legs;
//                  the server sums, nothing is added here). Its link opens Trades sorted by risk.
//   tradeRisk:     one open trade's "₹4,200 to stop" (the Tracker's risk_now on the leg: from your average entry to the
//                  stop in force, charges and slippage included). The breakdown of the header total, on the Trades rows.
//   byRiskAtStop:  Trades' ?sort=risk order (no stop first: its loss is not bounded; then the most money at risk).
// Pure: no fetch, no React. Open risk only, never a P&L figure (owner 22 Oct). A missing input is "not known" with its
// reason, never ₹0. Decision support only: nothing here places, modifies or cancels an order.
import {kpiMoney, sentenceMoney} from './ui-core/money.js';

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
const num = (v: unknown): number | null => (v === null || v === undefined || v === '' || typeof v === 'boolean' ? null : Number.isFinite(Number(v)) ? Number(v) : null);

/** The Trades page sorted by the money at risk (the header total links here). */
export const OPEN_RISK_HREF = '/trades?sort=risk';

/** The header total from /risk-day: {text, open, risk, tone, state, title, href}. */
export type OpenRiskTotal = {text: string; tone: string; state: string; href?: string; title?: string; open?: number | null; risk?: number;
  unknown?: unknown[]};
export function openRiskTotal(riskDay: Served | null | undefined, {loading = false, error = ''}: {loading?: boolean; error?: unknown} = {}): OpenRiskTotal {
  const href = OPEN_RISK_HREF;
  if (loading && !riskDay) return {text: 'Open risk …', tone: 'info', state: 'loading', href};
  const why = String((error as {message?: unknown} | null)?.message ?? error ?? '');
  // T-1981: the front door refused the owner's risk read (not the owner): private, not a fault
  if (!riskDay && /private to the account owner/i.test(why)) return {text: 'Trades private', title: why, tone: 'info', state: 'private'};
  if (!riskDay || typeof riskDay !== 'object') return {text: 'Open risk not known', title: why || 'risk-day unreadable', tone: 'act', state: 'unavailable', href};
  const legs = Array.isArray(riskDay.legs) ? riskDay.legs : null;
  const open = legs ? legs.length : null;
  // committee review 13 Nov 2026 (action 6): with two Kite accounts the total covers one (the main book's, served as
  // `scope`); the text names it, so it is never read as both accounts together
  const who = typeof riskDay.scope?.label === 'string' && riskDay.scope.label.trim() ? riskDay.scope.label.trim() : '';
  if (open === 0) return {text: who ? `${who}: no open trades` : 'No open trades', tone: 'info', state: 'none', open: 0, href};
  const count = `${who ? `${who}: ` : ''}${open ?? '?'} open`;
  // T-4317 (live 20 Nov: the total omitted Account A's hedged futures without saying so): the title says whose legs it counts
  const only = who ? ` Counts ${who} only; the other account's open legs are not in this total.` : '';
  // a leg without a stop has no loss at its stop: the total is not known, whatever the server summed (T-885 rule)
  const noStop = (legs || []).find((l: Served) => l && 'current_stop' in l && num(l.current_stop) === null);
  // committee review 13 Nov 2026 (action 2): never a blank. The server's floor (the legs it could measure) is shown as
  // "at least", and the legs it could not measure are named; it is never shown as the whole total.
  const floor = num(riskDay.open_risk_at_least);
  if ((noStop || num(riskDay.open_risk) === null) && floor !== null) {
    const unknown = (Array.isArray(riskDay.open_risk_unknown) ? riskDay.open_risk_unknown : []).filter(Boolean);
    const named = unknown.length ? unknown.join(', ') : (noStop?.name || 'a trade');
    const why = riskDay.unavailable?.open_risk;
    return {text: `${count} · at least ${kpiMoney(floor)} at stops`, open, risk: floor, unknown, tone: 'act', state: 'partial', href,
      title: `At least: not counted ${named}${why ? ` (${why})` : ''}. If every other open stop fills, from your entry, charges and slippage included`};
  }
  if (noStop) {
    return {text: `${count} · risk not known`, title: `${noStop.name || 'a trade'} has no stop, so the loss if every stop fills is not known`,
      tone: 'act', state: 'unavailable', open, href};
  }
  const risk = num(riskDay.open_risk);
  if (risk === null) {
    const reason = riskDay.unavailable?.open_risk || riskDay.unavailable?.used || 'the server could not compute it';
    return {text: `${count} · risk not known`, title: reason, tone: 'act', state: 'unavailable', open, href};
  }
  return {text: `${count} · ${kpiMoney(risk)} at stops`, open, risk, tone: risk > 0 ? 'crit' : 'info', state: 'ok', href,
    title: `If every open stop fills, from your entry, charges and slippage included. Open risk only, never P&L.${only} Click: Trades by risk`};
}

const isSell = (p: Served | null | undefined): boolean => String(p?.side || '').toUpperCase() === 'SELL' || (num(p?.quantity) as number) < 0;

/**
 * One open trade's money at risk at its stop in force, from the Tracker's risk_now (works for option buy and sell,
 * futures and stocks: the side sets the direction). state: 'ok' (value > 0 is lost at the stop) | 'locked' (the stop
 * is past the entry: it keeps a gain, value ≤ 0) | 'unknown' (charges or an input unknown; `gross` = the Tracker's
 * before-charges figure when it sent one) | 'nostop'. `passed` = the price is already beyond the stop.
 */
export type TradeRisk = {state: 'ok' | 'locked' | 'unknown' | 'nostop'; value: number | null; stop: number | null; source: unknown;
  passed: boolean; text: string; title: string; gross?: number | null; reason?: unknown; entryCharges?: number | null;
  exitCharges?: number | null; exitSlippage?: number | null};
export function tradeRisk(p: Served = {}): TradeRisk {
  const r = p?.risk_now && typeof p.risk_now === 'object' ? p.risk_now : {};
  const stop = num(r.stop);
  const source = r.stop_source || null;
  if (stop === null) {
    return {state: 'nostop', value: null, stop: null, source: null, passed: false, text: 'No stop',
      title: 'No stop is set, so the possible loss cannot be measured and no stop alert can fire'};
  }
  const ltp = num(p?.ltp);
  const passed = ltp !== null && (isSell(p) ? ltp > stop : ltp < stop);
  const base = {stop, source, passed, entryCharges: num(r.entry_charges), exitCharges: num(r.exit_charges), exitSlippage: num(r.exit_slippage)};
  const value = num(r.risk_at_stop);
  if (value === null) {
    const gross = num(r.gross_at_stop);
    return {...base, state: 'unknown', value: null, gross, reason: r.reason || r.text || 'the Tracker did not send the risk at the stop',
      text: 'Risk not known', title: `Risk at the stop not known${r.reason ? `: ${r.reason}` : ''}`};
  }
  if (value <= 0) {
    return {...base, state: 'locked', value,
      text: `Stop keeps ${sentenceMoney(-value)}`, title: 'The stop is past your entry: if it fills you keep this, charges and slippage included'};
  }
  return {...base, state: 'ok', value, text: `${sentenceMoney(value)} to stop`,
    title: 'Lost if the stop in force fills, from your average entry, charges and slippage included'};
}

const RISK_RANK: Record<TradeRisk['state'], number> = {nostop: 0, unknown: 1, ok: 2, locked: 3};
/** Rows (or positions; `leg` picks the position from a row) by money at risk: no stop, not known, then the biggest. */
export function byRiskAtStop<R>(rows: readonly R[] | null | undefined, leg: (row: R) => Served = x => x as Served): R[] {
  const risk = new Map<R, TradeRisk>((rows || []).map(r => [r, tradeRisk(leg(r))]));
  return [...(rows || [])].sort((a, b) => {
    const x = risk.get(a) as TradeRisk, y = risk.get(b) as TradeRisk;
    return (RISK_RANK[x.state] - RISK_RANK[y.state]) || ((y.value ?? 0) - (x.value ?? 0));
  });
}
