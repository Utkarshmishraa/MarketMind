// The Desk's KPI strip (moved out of DeskApp.jsx for T-2507 wave 1, so the fact-homes guard counts its tiles from the
// builder itself). T-2113 (owner request 22): the Desk's own facts with the one day net KPI second (monitorDayNetKpi, the
// same figure, date and label as Trades and the Dashboard, read from the /monitor day block the Desk already loads).
import {monitorDayNetKpi} from '@/lib/personal-trades';
import {M} from './desk-core';

export function deskKpis(desk, reads, now) {
  const [first, ...rest] = M.deskKpiFacts(desk, reads || {}, now);
  return [first, monitorDayNetKpi(reads?.monitor, reads?.monitorError), ...rest];
}
