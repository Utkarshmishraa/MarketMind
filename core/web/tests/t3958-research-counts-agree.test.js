// T-3958 (live 17 Nov 2026, Research › Results), web part: the Research rules card said 'Lines scored 265 of 5,479' beside
// 'Lines not scored yet 4,976' (238 short of the total), 'Rules 233' while the page's tile said '0 of 211', and 'Last run
// Mon 16 Nov' while the status line said 'rules last run Tue 17 Nov'. Root causes: the lines scored came from the run's
// coverage and the lines not scored from the read's rows (two bases); the card counted the owner's setups among the
// rules and the tile did not; the card named the session the run covers and the line the day it was built. Fails on
// the old code: 4,976, 'Rules' 233, 'Tue 17 Nov'. The service's shapes, SIMULATED values.
import {describe, expect, it} from 'vitest';
import {libraryCounts} from '../components/backtesting/research-rules.js';
import {countFacts} from '../components/backtesting/ResearchRulesCard.jsx';
import {runLine} from '../components/backtesting/view-model.js';

const tier = t => ({tier: t});
const rule = (name, tiers, state = 'OK') => ({name, state, tiers: Object.fromEntries(tiers.map((t, i) => [`l${i}`, tier(t)]))});
// 5 library rules (2 of them the owner's setups, 1 that did not run and so has no lines in the read) and the run's coverage
const BODY = {state: 'OK', session: '2026-11-16', minutes: 87, built_at: '2026-11-17T01:27:00+05:30',
  rules: [rule('R1_GAP', ['PROVEN', 'NO EDGE', 'NOT SCORED YET']), rule('R2_ORB', ['NO EDGE', 'NOT SCORED YET']), rule('R3_LATE', [], 'FAILED'),
    rule('MY_EMA_9_20', ['SMALL EDGE']), rule('MY_DEMA_10_20', ['NOT SCORED YET']), rule('CONTROL_EVERY3_INDEX', ['NO EDGE'])],
  coverage: {lines_scored: 265, lines_registered: 5479}, fired: []};

describe('T-3958 the Research rules card adds up and agrees with the page', () => {
  const c = libraryCounts(BODY);
  const facts = Object.fromEntries(countFacts(c).map(t => [t.key, t]));
  it('scored + not scored = the lines registered (one basis: the run\'s coverage)', () => {
    expect([c.linesScored, c.waiting, c.linesRegistered]).toEqual([265, 5214, 5479]);
    expect(c.linesScored + c.waiting).toBe(c.linesRegistered);
    expect(facts.scored.value).toBe('265 of 5,479');
    expect(facts.waiting.value).toBe('5,214');
  });
  it('without a coverage the read\'s own rows are the one basis', () => {
    const own = libraryCounts({...BODY, coverage: undefined});
    expect(own.linesScored + own.waiting).toBe(own.linesRegistered);
  });
  it('the rule count is the research rules, as the tile counts them; your setups are named beside it', () => {
    expect(facts.rules.label).toBe('Research rules');
    expect(facts.rules.value).toBe('3');   // 5 library rules less your 2 setups; the no-signal control is never a rule
    expect(facts.rules.foot).toBe('and 2 of your setups · 1 did not run');
  });
  it('one last-run day: the session the run covers, on the card and on the status line', () => {
    expect(facts.night.value).toBe('Mon 16 Nov');
    const line = runLine({backtest: {state: 'OK', freshness: {state: 'CURRENT'}, finished_at: '2026-11-16T19:54:00+05:30'},
      research: {state: 'OK', session: BODY.session, built_at: BODY.built_at, failed: 0, waiting: 200}}, Date.parse('2026-11-17T11:37:00+05:30'));
    expect(line.text).toContain('rules last run Mon 16 Nov (200 run next night)');
    expect(line.text).not.toContain('Tue 17 Nov');
  });
});
