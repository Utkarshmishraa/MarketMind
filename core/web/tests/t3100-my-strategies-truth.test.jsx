import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {cellFigures} from '../components/paper-ledger/paper-board.js';
import {REVIEW} from '../lib/desk-shared';
import StatusChip from '../components/ui/StatusChip';
const base = {live: {state: 'INSUFFICIENT', cells: []}, shadow: {observed: 0}, trend: {state: 'INSUFFICIENT'}, evidence: {}, changelog: []};
const status = (state, short, next_short, extra = {}) => ({state, short, next_short, why: `${short} because`, next: `${next_short} next`, owner: null, ...extra});
const STAGED = {...base, family: 'STAGED_BREAKOUT', label: 'Staged', stage: 'UNCALIBRATED', rule_version: {label: 'staged-v1', hash: '353e037b8f27'},
  backtest: {state: 'OLDER_VERSION', sides: [{side: 'CE', basis: 'LONG_RUN', trades: 1755, expectancy_rs: -293.2, certification: 'NOT_CERTIFIED', from_session: '2016-10-18', to_session: '2024-08-01'}]},
  test_status: status('LONG_RUN', 'Tested on older rules', 'Rebuild running')};
const RECENT = {...base, family: 'BREAKOUT', label: 'Breakout', stage: 'UNCALIBRATED', rule_version: {label: 'equity-breakout-v1', hash: '33c10b48900f'},
  backtest: {state: 'RECENT_ONLY', sides: [{side: 'SELL', basis: 'RECENT_ONLY', trades: 403, expectancy_rs: 58.68, sessions: 16, enough: false, minimum: {min_trades: 200, min_sessions: 40}, certification: 'NOT_CERTIFIED'}]},
  test_status: status('RECENT_ONLY', 'Tested, recent sessions only', 'Your data step', {owner: 'Your step: the files'})};
const WATCHED = {...base, family: 'S01_ORB', label: 'Opening range', stage: 'SHADOW', rule_version: {label: 's01-orb-1'},
  backtest: {state: 'NOT_APPLICABLE', reason: 'not part', sides: []}, shadow: {observed: 116, outcomes: {n: 100, hit_1r: 40, rate: 0.4}},
  test_status: status('WATCHED_ONLY', 'Watched live only', 'Keep recording')};
const BODY = {families: [STAGED, RECENT, WATCHED, {...base, family: 'INDEX_LEVELS', label: 'Index plan', stage: 'UNCALIBRATED', backtest: {state: 'NONE', sides: []},
  rule_version: {label: 'index-levels-v1'}, test_status: status('NO_ENGINE', 'Cannot be tested yet', 'Needs building')}]};

describe('the paper score says the backtest check in words', () => {
  const cell = {family: 'BREAKOUT', rule_version: 'equity-breakout-v1@33c10b48900f', gate_verdict: 'HOLD', split: 'development', status: 'INSUFFICIENT_SAMPLE', n: 1};
  it('HOLD and the version id become words; the check is said to be advisory', () => {
    const c = cellFigures(cell);
    expect(c.gateText).toBe('Backtest check: not supported');
    expect(c.gateWhy).toContain('advisory');
    expect(c.rule).toBe('equity-breakout-v1');
    expect(JSON.stringify([c.gateText, c.gateWhy, c.rule])).not.toMatch(/HOLD|33c10b48900f/);
  });
  it('an old row without a verdict says so', () => {
    expect(cellFigures({...cell, gate_verdict: null}).gateText).toBe('No backtest check recorded');
  });
});

describe('Test a day shows every recorded day', () => {
  const CLOSED = {available: true, enabled: true, active: true};
  const body = {configured: true, runs: [], days: ['2026-11-06', '2026-11-05', '2026-11-04', '2026-11-03'], daily: [
    {session: '2026-11-06', state: 'DONE', run_id: 'a', window: {start: 's', end: 'e'}, desk_store: true, summary: {alerts: 77, watch_only: 42, status: 'DATA_GAP'}},
    {session: '2026-11-05', state: 'FAILED', run_id: 'b', error: 'stopped after 60 minutes'},
    {session: '2026-11-04', state: 'NOT_RUN', reason: 'before the daily test started'},
    {session: '2026-11-03', state: 'DONE', run_id: 'c', window: {start: 's', end: 'e'}, desk_store: false},
  ]};
  it('a day with no run says why, a failure says its reason, a finished day what it found', () => {
    const rows = REVIEW.testDayView(body, CLOSED, false).dayRows;
    expect(rows.map(r => r.state)).toEqual(['DONE', 'FAILED', 'NOT_RUN', 'DONE']);
    expect(rows[0].text).toContain('77 alerts');
    expect(rows[1].text).toContain('stopped after 60 minutes');
    expect(rows[2].text).toContain('not run: before the daily test started');
  });
  it('only a run that kept its store opens in Ideas', () => {
    expect(REVIEW.testDayView(body, CLOSED, false).dayRows.map(r => r.canShow)).toEqual([true, false, false, false]);
  });
  it('the empty text says it runs by itself', () => {
    expect(REVIEW.TEST_DAY_TEXT.none).toContain('by itself');
  });
});
