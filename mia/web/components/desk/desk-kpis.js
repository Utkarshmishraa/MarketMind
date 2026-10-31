// The Desk's KPI strip (moved out of DeskApp.jsx for T-2507 wave 1, so the fact-homes guard counts its tiles from the
// builder itself). T-2507 wave 2 (design 8.2 Desk): Ready, Not takeable now, Alerts today, Favoured side (desk-model.js
// deskKpiFacts) and Room today (lib/room-today.js: the server's room_today on the risk-day read the Desk already loads,
// T-2509). The day net, open trades and losses in a row are Trades facts and left this strip.
import {roomToday} from '@/lib/room-today';
import {M} from './desk-core';

export function roomTodayKpi(reads) {
  const r = reads || {}, at = r.at || {}, err = r.err || {};
  const room = roomToday(r.riskDay);
  return {id: 'room', label: 'Room today', loading: !r.riskDay && !at.riskDay && !err.riskDay, value: room.value,
    reason: room.reason, change: room.change, state: room.tone, asOf: at.riskDay || null, staleAfterS: 120,
    source: 'GET /risk-day room_today (your own daily-loss limit; advisory, nothing is blocked)',
    help: 'Today’s loss against your own daily-loss limit (set in System › Storage and settings › Every setting). It only warns: amber near the limit, red past it. The app never blocks, gates or sizes a trade.', room};
}

export function deskKpis(desk, reads, now) {
  return [...M.deskKpiFacts(desk, reads || {}, now), roomTodayKpi(reads)];
}
