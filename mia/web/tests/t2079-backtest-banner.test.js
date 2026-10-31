// T-2079 (live 29 Oct 03:20): the Desk banner read "⚠ Backtest results from 28 Oct · not current" with no reason while
// 28 Oct was the last session, and the Backtest page said "older rules". Now ONE wording (lib/ui-core/backtest-status.js):
// current / rules changed (rebuild running, done ~HH:MM) / partial (which series). T-2507 (design 8.1): the Desk's banner
// is gone; each idea's Past results chip carries the same words ("not current" on its face, the reason as its tooltip).
// SIMULATED verdicts, fixed clock.
import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';
import {backtestStatus} from '../lib/ui-core/backtest-status.js';
import {familyKpis} from '../components/backtesting/backtest-screens.js';
import {familiesView} from '../components/backtesting/model.js';

const M = createRequire(import.meta.url)('../lib/desk-logic/desk-model.js');
const NOW = Date.parse('2026-10-29T03:35:00+05:30');
const SHORT = ['COROMANDEL', 'CUB', 'DATAPATTNS', 'KARURVYSYA', 'NAVINFLUOR', 'RESPONIND', 'SYRMA'];
const base = {covered_through: '2026-10-28', expected_session: '2026-10-27', message: 'server sentence'};
const MINOR = {...base, state: 'PARTIAL', stale: false,
  partial_series: {symbols: SHORT, count: 7, layers: ['stock 5-minute bars'], minor: true}, rules: {state: 'CURRENT'}};
const RULES = {...MINOR, rules: {state: 'CHANGED', finished_at: '2026-10-28T11:33:52+00:00',
  rebuild: {started_at: '2026-10-28T22:00:00+00:00', done: 50, total: 200, eta: '2026-10-28T22:40:00+00:00'}}};
const PARTIAL = {...base, state: 'PARTIAL', stale: true, partial_series: {symbols: ['NIFTY 50'], count: 1, layers: ['option prices'], minor: false}};
// the Past results chip of one idea whose backtest made +₹120 / lot over 340 trades, under the given results status
const ITEM = {payload: {backtest_gate: {expectancy: 120, n: 340, as_of: '2026-10-28'}}};
const line = v => { const p = M.pastResults(ITEM, backtestStatus(v, {now: NOW})); return p.stale ? {text: `⚠ ${p.tip.split('. ')[1]}`, chip: p.text} : null; };

describe('T-2079 one backtest wording for the Desk and the Backtest page', () => {
  it('current with a few short series: the Desk says nothing, the page says current and names them', () => {
    expect(line(MINOR)).toBeNull();
    const st = backtestStatus(MINOR, {now: NOW});
    expect(st).toMatchObject({kind: 'current', short: 'current', tone: 'ok'});
    expect(st.text).toBe('Backtest results current through 28 Oct · 7 series a few bars short (COROMANDEL, CUB, DATAPATTNS and 4 more)');
  });
  it('rules changed: says so with the rebuild finish time, on both', () => {
    expect(line(RULES).text).toBe('⚠ Rules changed since the last run (28 Oct): rebuild running, done ~04:10');
    expect(line(RULES).chip).toBe('Past results +₹120/lot after costs · 340 trades · to Wed 28 Oct · not current');
    const kpi = familyKpis({families: {state: 'OLDER_VERSION', families: [], freshness: RULES}, paper: undefined}).find(k => k.id === 'through');
    expect(kpi.change).toBe('rules changed');
    expect(kpi.help).toContain('Rules changed since the last run (28 Oct): rebuild running, done ~04:10');
    const noRun = {...RULES, rules: {state: 'CHANGED', finished_at: RULES.rules.finished_at, rebuild: null}};
    expect(line(noRun).text).toBe('⚠ Rules changed since the last run (28 Oct): rebuild not running yet (it runs after the close)');
  });
  it('partial and not current: names the layer and the series', () => {
    expect(line(PARTIAL).text).toBe('⚠ Backtest results through 28 Oct are partial: option prices short for NIFTY 50');
    expect(line({...base, state: 'STALE', stale: true}).text).toBe('⚠ Backtest results are from 28 Oct: the after-close run did not finish');
    expect(line({state: 'UNAVAILABLE', stale: true, message: 'Backtest results unavailable: no gate cache.'}).text)
      .toBe('⚠ Backtest results not available: no gate cache.');
  });
  it('T-1738: the exact partial layer line is exposed to the page card and the Desk banner', () => {
    const lineOfLayers = 'Fri 23 Oct for stock daily bars and stock 5-minute bars; index 5-minute bars and option prices only to Thu 22 Oct';
    const fixture = {...base, state: 'PARTIAL', stale: true, covered_through: '2026-10-23', run_covered_through: '2026-10-23',
      message: `Backtest results are partial: ${lineOfLayers}.`, data_coverage: {newest_session: '2026-10-23', as_of_session: '2026-10-22', line: lineOfLayers}};
    expect(line(fixture).text).toBe(`⚠ Backtest results through 23 Oct are partial: ${lineOfLayers}`);
    const page = familiesView({state: 'OK', families: [], freshness: fixture}, () => '24 Oct 09:00');
    expect(page.partial).toBe(lineOfLayers);
    expect(page.status.text).toBe(`Backtest results through 23 Oct are partial: ${lineOfLayers}`);
    const current = familiesView({state: 'OK', families: [], freshness: {...fixture, state: 'CURRENT', stale: false, data_coverage: {...fixture.data_coverage, line: null}}}, () => '24 Oct 09:00');
    expect(current.partial).toBeNull();
  });
  it('the Backtest page run stamp uses the same short word', () => {
    const view = familiesView({state: 'OLDER_VERSION', older_note: 'These results were built for an older version of the rules or code.', families: [],
      run: {finished_at: '2026-10-28T11:33:52+00:00'}, freshness: RULES}, () => '28 Oct 17:03');
    expect(view.status).toMatchObject({kind: 'rules', short: 'rules changed'});
    expect(view.status.text).toBe('Rules changed since the last run (28 Oct): rebuild running, done ~04:10');
    expect(view.status.text).not.toContain('older rules');
    expect(view.runStamp.text).toBe('Rules changed · run 28 Oct 17:03');
    expect(familiesView({state: 'OK', families: [], run: {finished_at: 'x'}, freshness: MINOR}, () => 'x').runStamp.text).toBe('run x');
  });
});
