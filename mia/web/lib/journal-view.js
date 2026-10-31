// Session control "Today's trades" (user, 5 Oct 2026): personal trades already in the Kite account fill the panel
// automatically, so the user never types a trade Kite already has. Pure view helpers over the Trade Tracker's personal
// endpoints (read-only; nothing here talks to Kite or places, modifies or cancels an order). Unknown values stay "—".
import {DASH, LEVELS_LABEL, displayNameOf, getPersonalPositions, getPersonalTrades, isNum, istDate} from './personal-trades';
import {exactMoney, fixed} from '@/lib/ui-core/money.js';

export const KITE_EMPTY = 'No positions or fills in the Kite account today';
export const REFRESH_MS = 30000;

/** The journal's Kite-today read (useLiveQuery options): a market poll, so it slows off-market (lib/poll-cadence). */
export const kiteTodayRead = fetcher => ({key: ['journal', 'kite-today'], queryFn: () => loadKiteToday(fetcher),
  intervalMs: REFRESH_MS, market: true});

const num = v => (isNum(v) ? Number(v) : null);

// "SL 80.00 · T1 120.00 · T2 140.00" from rule levels, or null when MIA has no levels for the row.
export function levelsSummary(levels) {
  if (!levels) return null;
  const targets = (Array.isArray(levels.targets) ? levels.targets : []).filter(isNum);
  const stop = isNum(levels.current_stop) ? levels.current_stop : levels.stop;
  if (!isNum(stop) && !targets.length) return null;
  return [isNum(stop) ? `SL ${fixed(stop)}` : null, ...targets.map((t, i) => `T${i + 1} ${fixed(t)}`)]
    .filter(Boolean).join(' · ');
}

// One table row for an open Kite position (Tracker /api/tracker/personal/positions item).
export function positionRow(p = {}) {
  const levels = levelsSummary(p.levels);
  return {
    key: `pos-${p.id ?? p.tradingsymbol}`, state: 'OPEN', name: p.tradingsymbol ? displayNameOf(p) : DASH,
    symbol: p.tradingsymbol || null, exchange: p.exchange || null, product: p.product || null,
    quantity: num(p.quantity), entry: num(p.avg_price), mark: num(p.ltp), markLabel: 'LTP',
    pnl: num(p.pnl), pnlBasis: 'Unrealised P&L reported by Kite', at: p.opened_at || null,
    levels, levelsLabel: levels ? (p.levels?.label || LEVELS_LABEL) : null,
  };
}

// One table row for a closed personal trade (Tracker /api/tracker/personal/trades item = one completed leg). The shown P&L
// is the leg's GROSS fills-basis figure so the rows add up to the day's realised total; the net figure (when costs are
// known) is carried separately. Closed rows never get a verdict: BOOK / EXIT only apply to a position that is open.
export function closedRow(t = {}) {
  const levels = levelsSummary(t.levels_at_entry);
  const net = num(t.net_pnl);
  return {
    key: `closed-${t.id ?? `${t.tradingsymbol}-${t.exit_at}`}`, state: 'CLOSED', name: t.tradingsymbol ? displayNameOf(t) : DASH,
    symbol: t.tradingsymbol || null, exchange: t.exchange || null, product: t.product || null,
    quantity: num(t.quantity), entry: num(t.entry_price), mark: num(t.exit_price), markLabel: 'Exit',
    pnl: num(t.gross_pnl), net,
    pnlBasis: net != null ? `Gross per completed leg; net of estimated costs ${exactMoney(net, {sign: true})}` : 'Gross per completed leg, before brokerage and taxes',
    at: t.exit_at || null, levels, levelsLabel: levels ? (t.levels_at_entry?.label || LEVELS_LABEL) : null,
  };
}

// Today's Kite view. Open rows come from the positions feed (open only); closed legs come from /trades. Counts and every
// rupee total come from the Tracker's `day` block (T-256) and are never re-added here, so Session control cannot disagree
// with the Dashboard or the Orchestrator. A missing block leaves the total unknown (null), not 0.
export function kiteTodayView(positions, trades) {
  const open = (positions?.items || []).filter(p => String(p.status || 'OPEN').toUpperCase() !== 'CLOSED').map(positionRow);
  const closed = (trades?.items || []).map(closedRow);
  const day = positions?.day || null;
  return {
    open, closed, rows: [...open, ...closed], day, asOf: positions?.as_of || null, syncNote: syncNote(positions?.sync),
    totals: { open: isNum(day?.open_legs) ? Number(day.open_legs) : open.length, closed: isNum(day?.trades) ? Number(day.trades) : closed.length,
      count: open.length + closed.length, pnl: num(day?.day_net?.gross) },   // T-2260: the day net's gross (own average)
  };
}

// Load today's Kite rows. Each request fails on its own: one error still shows the other half.
export async function loadKiteToday(fetcher, now = Date.now()) {
  const today = istDate(now);
  const [pos, trd] = await Promise.allSettled([getPersonalPositions(fetcher), getPersonalTrades({ from: today, to: today }, fetcher)]);
  const errors = [pos, trd].filter(r => r.status === 'rejected').map(r => kiteProblem(r.reason));
  if (errors.length === 2) throw new Error(errors[0]);
  const view = kiteTodayView(pos.status === 'fulfilled' ? pos.value : null, trd.status === 'fulfilled' ? trd.value : null);
  return { ...view, today, error: errors[0] || '' };
}

// The Tracker's own detail (e.g. 503 "Kite not logged in on this machine"), else a plain fallback.
export function kiteProblem(error) {
  return error instanceof Error && error.message ? error.message : 'Kite trades unavailable';
}

// The Tracker's last Kite read: a DEGRADED read (e.g. Kite not logged in on this machine) explains an empty list.
export function syncNote(sync) {
  if (!sync || String(sync.last_sync_status || '').toUpperCase() !== 'DEGRADED') return '';
  return `Last Kite read failed${sync.last_error ? `: ${sync.last_error}` : ''}`;
}

// Message after "Sync from Kite" (POST /api/tracker/personal/sync returns the Tracker's sync state).
export function syncResult(state) {
  const status = String(state?.last_sync_status || state?.status || '').toUpperCase();
  if (status === 'DEGRADED') return syncNote(state);
  return status ? `Synced from Kite (${status})` : 'Sync requested';
}

// Header counts: Kite and manual separately.
export function headerCounts(kite, manualSummary) {
  const k = kite?.totals;
  return {
    kite: k ? `Kite ${k.open} open · ${k.closed} closed` : null,
    kitePnl: k ? k.pnl : null,
    manual: manualSummary ? `Manual ${manualSummary.count}${manualSummary.open ? ` (${manualSummary.open} open)` : ''}` : null,
    manualPnl: manualSummary ? num(manualSummary.gross_pnl_rupees) : null,
  };
}
