// The Desk's KPI strip (moved out of DeskApp.jsx for T-2507 wave 1, so the fact-homes guard counts its tiles from the
// builder itself). T-2507 wave 2 (design 8.2 Desk): Ready, Not takeable now, Alerts today, Favoured side (desk-model.js
// deskKpiFacts) and Room today (lib/room-today.js: the server's room_today on the risk-day read the Desk already loads,
// T-2509). The day net, open trades and losses in a row are Trades facts and left this strip.
import {roomToday, sessionToday} from '@/lib/room-today';
import {M} from './desk-core';

/** T-2568: each KPI tile's (?) text, the one place: what the number is and where it comes from, then what to do when it
 *  is amber or red. Plain words only (tests/t2567-kpi-help.test.js). */
export const DESK_KPI_HELP = Object.freeze({
  decide: 'Ideas on which every check passes now, from the ideas service’s checks; nothing else is listed here. It is never red; each one is on the Desk with its levels for you to take, watch or reject.',
  watch: 'Ideas you cannot take now, each with the one reason that blocks it, from the ideas service. It is never red; open an idea to see what has to change before it can be taken.',
  alerts: 'Alerts that needed you today (the ones the bell rings for), from the same alert record as the bell; information alerts are counted beside it. It is never red; Review › Alert history lists every one with its time.',
  nifty: 'Which side, calls or puts, the NIFTY trend rule favours today, from closed five-minute candles. It is context only and never red: not a price and not a signal.',
  room: 'Today’s loss against your own daily loss limit (System › Every setting), from the trades service. Amber means you are near the limit and red that you are past it; it only warns and never blocks a trade.',
});

export function roomTodayKpi(reads, now) {
  const r = reads || {}, at = r.at || {}, err = r.err || {};
  const room = roomToday(r.riskDay, {session: sessionToday(r.sessionDays, now)});   // T-2624: the served calendar says if today is a session
  return {id: 'room', label: 'Room today', loading: !r.riskDay && !at.riskDay && !err.riskDay, value: room.value,
    reason: room.reason, change: room.change, state: room.tone, asOf: at.riskDay || null, staleAfterS: 120,
    source: 'The trades service: today’s loss against your own daily loss limit (a warning only, nothing is blocked)',
    help: DESK_KPI_HELP.room, room};
}

export function deskKpis(desk, reads, now) {
  return [...M.deskKpiFacts(desk, reads || {}, now).map(k => ({...k, help: DESK_KPI_HELP[k.id]})), roomTodayKpi(reads, now)];
}
