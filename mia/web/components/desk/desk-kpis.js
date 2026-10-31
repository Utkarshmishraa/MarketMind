// The Desk's KPI strip (moved out of DeskApp.jsx for T-2507 wave 1, so the fact-homes guard counts its tiles from the
// builder itself). T-2507 wave 2 (design 8.2 Desk): Ready, Not takeable now, Alerts today, Favoured side (desk-model.js
// deskKpiFacts) and Room today (lib/room-today.js, from the risk-day read the Desk already loads). The day net, open trades
// and losses in a row are Trades facts and left this strip.
import {roomToday} from '@/lib/room-today';
import {M} from './desk-core';

export function roomTodayKpi(reads) {
  const r = reads || {}, at = r.at || {}, err = r.err || {};
  const room = roomToday(r.riskDay);
  return {id: 'room', label: 'Room today', loading: !r.riskDay && !at.riskDay && !err.riskDay, value: room.value,
    reason: room.reason, change: room.change, state: room.state, asOf: at.riskDay || null, staleAfterS: 120,
    source: 'GET /risk-day realised_net and pattern.facts.losses_in_a_row (advisory, nothing is blocked)',
    help: 'What you lost today and your losing streak; advisory only, the app never blocks or sizes a trade', room};
}

export function deskKpis(desk, reads, now) {
  return [...M.deskKpiFacts(desk, reads || {}, now), roomTodayKpi(reads)];
}
