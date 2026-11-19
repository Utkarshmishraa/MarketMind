// T-2079 (live 29 Oct 03:20): the Desk banner read "⚠ Backtest results from 28 Oct · not current" with no reason while
// 28 Oct was the last session, and the Backtest page said "older rules". Now ONE wording (lib/ui-core/backtest-status.ts):
// current / rules changed (rebuild running, done ~HH:MM) / partial (which series). T-2507 (design 8.1): the Desk's banner
// is gone; T-3266: so is the old Desk's Past results chip, so the wording is checked on the status and the page
// (T-3273: the Backtest page's header line).
// SIMULATED verdicts, fixed clock.
import {describe, expect, it} from 'vitest';
import {backtestStatus} from '../lib/ui-core/backtest-status';
import {runLine} from '../components/backtesting/view-model.js';

const NOW = Date.parse('2026-10-29T03:35:00+05:30');
const SHORT = ['COROMANDEL', 'CUB', 'DATAPATTNS', 'KARURVYSYA', 'NAVINFLUOR', 'RESPONIND', 'SYRMA'];
const base = {covered_through: '2026-10-28', expected_session: '2026-10-27', message: 'server sentence'};
const MINOR = {...base, state: 'PARTIAL', stale: false,
  partial_series: {symbols: SHORT, count: 7, layers: ['stock 5-minute bars'], minor: true}, rules: {state: 'CURRENT'}};
const RULES = {...MINOR, rules: {state: 'CHANGED', finished_at: '2026-10-28T11:33:52+00:00',
  rebuild: {started_at: '2026-10-28T22:00:00+00:00', done: 50, total: 200, eta: '2026-10-28T22:40:00+00:00'}}};
const PARTIAL = {...base, state: 'PARTIAL', stale: true, partial_series: {symbols: ['NIFTY 50'], count: 1, layers: ['option prices'], minor: false}};

describe('T-2079 one backtest wording for the Desk and the Backtest page', () => {
  it('current with a few short series: the page says current and names them', () => {
    const st = backtestStatus(MINOR, {now: NOW});
    expect(st).toMatchObject({kind: 'current', short: 'current', tone: 'ok'});
    expect(st.text).toBe('Backtest results current through 28 Oct · 7 series a few bars short (COROMANDEL, CUB, DATAPATTNS and 4 more)');
  });
  it('rules changed: says so with the rebuild finish time, on both', () => {
    // T-3273: the Backtest page's header line carries the same sentence behind its status word
    const head = runLine({backtest: {state: 'OLDER_VERSION', freshness: RULES, finished_at: RULES.rules.finished_at}, research: {state: 'OK', built_at: '2026-10-28T17:00:00Z'}}, NOW);
    expect(head.word).toBe('Being rebuilt');   // UI spec RR8
    expect(head.title).toContain('Rules changed since the last run (28 Oct): rebuild running, done ~04:10');
    const noRun = {...RULES, rules: {state: 'CHANGED', finished_at: RULES.rules.finished_at, rebuild: null}};
    expect(backtestStatus(noRun, {now: NOW}).text).toBe('Rules changed since the last run (28 Oct): no rebuild is running, the previous results are shown');
  });
  it('partial and not current: names the layer and the series', () => {
    const text = v => backtestStatus(v, {now: NOW}).text;
    expect(text(PARTIAL)).toBe('Backtest results through 28 Oct are partial: option prices short for NIFTY 50');
    expect(text({...base, state: 'STALE', stale: true})).toBe('Backtest results are from 28 Oct: the after-close run did not finish');
    expect(text({state: 'UNAVAILABLE', stale: true, message: 'Backtest results unavailable: no gate cache.'}))
      .toBe('Backtest results not available: no gate cache.');
  });
  it('T-1738: the exact partial layer line is exposed to the page card', () => {
    const lineOfLayers = 'Fri 23 Oct for stock daily bars and stock 5-minute bars; index 5-minute bars and option prices only to Thu 22 Oct';
    const fixture = {...base, state: 'PARTIAL', stale: true, covered_through: '2026-10-23', run_covered_through: '2026-10-23',
      message: `Backtest results are partial: ${lineOfLayers}.`, data_coverage: {newest_session: '2026-10-23', as_of_session: '2026-10-22', line: lineOfLayers}};
    expect(backtestStatus(fixture, {now: NOW}).text).toBe(`Backtest results through 23 Oct are partial: ${lineOfLayers}`);
    const head = runLine({backtest: {state: 'OK', freshness: fixture, finished_at: '2026-10-24T03:30:00Z'}, research: {state: 'OK', built_at: '2026-10-23T17:00:00Z'}}, NOW);
    expect(head.word).toBe('Not current');
    expect(head.title).toBe(`Backtest results through 23 Oct are partial: ${lineOfLayers}`);
  });
  it('T-3273: the Backtest header says Done only when current, and a research night that could not be read says so', () => {
    const ok = runLine({backtest: {state: 'OK', freshness: MINOR, finished_at: '2026-10-28T11:33:52+00:00'}, research: {state: 'OK', built_at: '2026-10-28T17:00:00Z', failed: 0, waiting: 3}}, NOW);
    expect(ok).toMatchObject({word: 'Done', tone: 'ok'});
    expect(ok.text).toBe('Backtest Wed 28 Oct 17:03 · rules last run Wed 28 Oct (3 run next night)');   // UI spec RR8
    const bad = runLine({backtest: {state: 'OK', freshness: MINOR, finished_at: '2026-10-28T11:33:52+00:00'}, research: {state: 'UNAVAILABLE', reason: 'not run yet'}}, NOW);
    expect(bad).toMatchObject({word: 'Check', tone: 'act'});
    expect(bad.text).toContain('research rules could not be read');
    expect(bad.title).toContain('not run yet');
  });
});
