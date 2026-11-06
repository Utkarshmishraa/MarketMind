import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {registerCards} from '../components/backtesting/StrategyRegister.jsx';
import {cellFigures} from '../components/paper-ledger/paper-board.js';
import {timeframeRow} from '../components/backtesting/tuning-progress.js';
import {registerView} from '../lib/strategy-register.js';
import {REVIEW} from '../components/desk/desk-core';

// T-3100 / T-3101 (owner 6 Nov 2026): "why many says not tested and watch only", "Gate HOLD Rule
// equity-breakout-v1@33c10b48900f: why?", "why it shows nothing are you not running it daily?". SIMULATED fixtures,
// behaviour only. Fails on the old code: every card reaching the inbox without a certificate read NOT YET TESTED and a
// family with only recent rows read "No backtest yet"; the paper cell showed the code and the hash; a live row with no
// trades read "unknown unknown Not proven"; a recorded day with no run was simply absent.
vi.mock('@/hooks/useBacktest', () => ({useStrategyRegister: () => ({data: null, error: null})}));
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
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

describe('My strategies says what was tested', () => {
  const html = () => renderToStaticMarkup(<>{registerCards({data: BODY, error: ''}).map(c => <section key={c.id}>{c.chip}{c.body}</section>)}</>);

  it('never says NOT YET TESTED: each card says what was tested, with its result, sample and next step', () => {
    const face = text(html());
    expect(face).not.toContain('NOT YET TESTED');
    expect(face).toContain('TESTED ON OLDER RULES');
    expect(face).toContain('RECENT SESSIONS ONLY');
    expect(face).toContain('CANNOT BE TESTED YET');
    expect(face).toContain('WATCHED ONLY');
    expect(face).toContain('−₹293 a trade');
    expect(face).toContain('403 trades · 16 days');
    expect(face).toContain('Rebuild running');
    expect(face).toContain('Your data step');
    expect(face).toContain('1R first 40');
    expect(face).not.toContain('No backtest yet');
  });

  it('counts the chips the cards show, not the stage codes', () => {
    expect(registerView(BODY).counts.map(([k, n]) => [k, n])).toEqual([['TESTED ON OLDER RULES', 1], ['RECENT SESSIONS ONLY', 1], ['SHADOW', 1], ['CANNOT BE TESTED YET', 1]]);
  });

  it('a recent-only side offers no go-live button: it can never hold a certificate', () => {
    const owner = renderToStaticMarkup(<>{registerCards({data: BODY, error: '', owner: true}).map(c => <section key={c.id}>{c.body}</section>)}</>);
    expect(owner.match(/data-go-live="[^"]+"/g)).toEqual(['data-go-live="STAGED_BREAKOUT-CE"']);
  });

  it('shows no rule hash anywhere, tooltips included', () => {
    expect(html()).not.toMatch(/33c10b48900f|353e037b8f27/);
  });

  it('each strategy is its own card of the page grid, no card wider than a column', () => {
    const cards = registerCards({data: BODY, error: ''});
    expect(cards.map(c => c.id)).toEqual(['register', 'register-STAGED_BREAKOUT', 'register-BREAKOUT', 'register-S01_ORB', 'register-INDEX_LEVELS']);
    expect(cards.every(c => !c.w)).toBe(true);
  });
});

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

describe('a live idea type with no development trades in the timeframe study', () => {
  const row = {timeframe: '60m', variant: 'LIVE|INTRADAY_BREAKDOWN PE|60m', live_family: true, status: 'NOT PROVEN', selection_r: null, oos_r: null, trades: 0, oos_trades: 0};
  it('says no trades and not tested here, never unknown or a verdict', () => {
    const v = timeframeRow(row);
    expect([v.earlier, v.newest, v.status]).toEqual(['no trades', 'no trades', 'Not tested here']);
    expect(v.sentence).not.toMatch(/unknown|not proven/i);
  });
  it('a row with figures keeps its verdict', () => {
    expect(timeframeRow({...row, selection_r: 0.07, oos_r: -0.04, trades: 659, oos_trades: 545}).status).toBe('Not proven');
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
  it('only a run that kept its store opens on the Desk', () => {
    expect(REVIEW.testDayView(body, CLOSED, false).dayRows.map(r => r.canShow)).toEqual([true, false, false, false]);
  });
  it('the empty text says it runs by itself', () => {
    expect(REVIEW.TEST_DAY_TEXT.none).toContain('by itself');
  });
});
