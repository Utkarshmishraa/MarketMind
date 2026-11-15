// T-3553 (owner 14 Nov 2026, the multi-leg strategy platform): the multi-leg package block of a Test a day report
// (GET /api/ideas/test-day/runs/<id>/report `packages`, core/backtest/sandbox/package_replay.py block): the day's Strategy
// ideas and held strategies entered and exited over the recorded order books. Pure: every count and rupee figure is the
// server's; this only names them as glance rows in plain words. SIMULATED, paper: never an order.
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const count = v => num(v) ?? 0;
import {exactMoney} from '../../lib/ui-core/money.js';
const netText = v => (num(v) === null ? 'Not priced' : exactMoney(v, {sign: true, digits: 0}));
const EXIT_WORDS = {TARGET: 'target hit', STOP: 'stop hit', TIME: 'time stop', EXPIRY: 'settled at expiry', OPEN: 'still open',
  INCOMPLETE_LEG_DATA: 'exit books incomplete', NOT_PRICED: 'exit not priced'};
const STATE_WORDS = {FILLED: 'Filled', PARTIALLY_FILLED: 'Partly filled', NO_FILL: 'No fill', INCOMPLETE_LEG_DATA: 'Leg data incomplete'};
export const PACKAGE_LABEL = 'SIMULATED';

function packageRow(p, i) {
  const exit = p.exit || null;
  const net = num(exit?.net);
  const state = STATE_WORDS[p.state] || 'Unknown';
  const words = p.state === 'INCOMPLETE_LEG_DATA' ? `Not priced: ${p.reason || 'a leg had no recorded book'}.`
    : `${state} ${count(p.units_filled)} of ${count(p.units_wanted)} units`
      + (exit ? `; ${EXIT_WORDS[exit.outcome] || 'exit unknown'}${exit.exit_day ? ` on ${exit.exit_day}` : ''}` : '')
      + (net !== null ? `, net after costs ${netText(net)} (charges ${exactMoney(count(exit.charges), {digits: 0})})` : exit?.reason ? ` (${exit.reason})` : '')
      + '.';
  return {key: `pkg:${p.id ?? i}`, testId: 'test-day-package', label: p.label || 'Package',
    value: net !== null ? netText(net) : state, level: p.state === 'INCOMPLETE_LEG_DATA' || (net !== null && net < 0) ? 'watch' : undefined,
    sentence: `${words} SIMULATED on the recorded order books; never an order.`};
}

/** {state, rows} of the block: `none` before a report, `na` when the block could not be built (with `reason`). */
export function packageModel(block) {
  if (!block) return {state: 'none', rows: []};
  if (block.state !== 'OK') return {state: 'na', reason: block.reason || 'the package block was not built', rows: []};
  const c = block.counts || {};
  const packages = Array.isArray(block.packages) ? block.packages : [];
  if (!packages.length) return {state: 'empty', rows: []};
  const summary = [
    {key: 'filled', label: 'Filled', value: String(count(c.FILLED)), sentence: `${count(c.FILLED)} packages filled every leg in full on the recorded books.`},
    {key: 'partial', label: 'Partly filled', value: String(count(c.PARTIALLY_FILLED)), level: count(c.PARTIALLY_FILLED) ? 'watch' : undefined,
      sentence: `${count(c.PARTIALLY_FILLED)} packages filled only some lots; the lots beyond whole units were left unhedged.`},
    {key: 'incomplete', label: 'Leg data incomplete', value: String(count(c.INCOMPLETE_LEG_DATA)), level: count(c.INCOMPLETE_LEG_DATA) ? 'watch' : undefined,
      sentence: `${count(c.INCOMPLETE_LEG_DATA)} packages had a leg with no recorded book, not listed that day or out of step with the others; counted apart, never priced.`},
    {key: 'net', label: 'Net after costs', value: netText(block.net_after_costs), level: num(block.net_after_costs) !== null && block.net_after_costs < 0 ? 'watch' : undefined,
      sentence: `Net after costs of the exited packages: ${netText(block.net_after_costs)} (${block.net_basis || 'basis not stated'}).`},
  ];
  return {state: 'ok', rows: [...summary, ...packages.map(packageRow)]};
}
