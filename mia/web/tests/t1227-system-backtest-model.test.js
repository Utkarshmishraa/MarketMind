// T-1227: the System and Backtest pages are containers (hook -> mapper -> components/ui). These are the mappers: words,
// groups and formatted numbers only, every state and figure from the server. Fixture bodies only (SIMULATED).
import {describe, expect, it} from 'vitest';
import {accountsView, cashLine, freshness, jobRow, overviewView, readStamp, serviceRow, settingsGroups} from '../components/system/model.js';
import {
  activeLimitReached, chartLink, exampleRows, familiesView, publishLine, replayView, resultView, runList, runMetrics, runRequest,
  testReplayReportView,
  savedRun, strategyRuns,
} from '../components/backtesting/model.js';

const stamp = iso => `IST(${iso})`;

describe('System overview mapper', () => {
  const SETTINGS = [
    {key: 'limits.max_trades', label: 'Max trades', value: 3, group: 'Risk'},
    {key: 'kite.api_secret', label: 'Kite secret', secret: true, secret_set: true, group: 'Kite'},
    {key: 'alerts.cap', value: {per_day: 5, quiet: 'yes'}, group: 'Risk', where: 'config/alerts.yaml'},
    {key: 'misc.flag', value: ''},
  ];

  it('groups settings in server order, never shows a secret and filters by any field or value', () => {
    const groups = settingsGroups(SETTINGS);
    expect(groups.map(g => [g.group, g.rows.length])).toEqual([['Risk', 2], ['Kite', 1], ['Other settings', 1]]);
    expect(groups[1].rows[0].text).toBe('set');
    expect(groups[0].rows[1].lines).toEqual([['per day', '5'], ['quiet', 'yes']].map(([k, v]) => [expect.stringContaining(k.split(' ')[0]), v]));
    expect(groups[0].rows[1].hover).toBe('From config/alerts.yaml');
    expect(groups[2].rows[0].text).toBe('Not recorded');
    expect(settingsGroups(SETTINGS, 'kite').map(g => g.group)).toEqual(['Kite']);
    expect(settingsGroups(SETTINGS, 'nothing like this')).toEqual([]);
  });

  it('a service shows its status word only when it is not UP or DEGRADED; a job shows its IST run time', () => {
    expect(serviceRow({name: 'Orchestrator', status: 'UP', ms: 12})).toMatchObject({name: 'Orchestrator', word: '', ms: '12 ms', status: 'up'});
    expect(serviceRow({name: 'AI app', status: 'NOT_DEPLOYED'})).toMatchObject({word: 'Not deployed', ms: null});
    expect(serviceRow({name: 'X'})).toMatchObject({status: 'unknown', word: 'Unknown'});
    expect(jobRow({job: 'backtest_run', status: 'SUCCESS', finished_at: '2026-10-19T01:40:00Z'})).toMatchObject({name: 'backtest run', tone: 'ok', ran: expect.stringMatching(/^Last run /)});
    expect(jobRow({job: 'certify', status: 'FAILED'})).toMatchObject({tone: 'critical', ran: 'Last run not recorded'});
  });

  it('carries the stale-backtest warning, the missing ban list and each section stamp from the server', () => {
    const view = overviewView({
      links: {items: [{name: 'Watchdog', status: 'UP'}], observed_at: 'L'},
      batch: {observed_at: 'B', jobs: [{job: 'a', status: 'OK'}], alerts: [{kind: 'BACKTEST_RESULTS_STALE', summary: 'Backtest 2 days old', message: 'why'}]},
      settings: {settings: SETTINGS, generated_at: 'S'},
    });
    expect(view.services).toHaveLength(1);
    expect(view.jobs).toHaveLength(1);
    expect(view.staleBacktest).toEqual({text: 'Backtest 2 days old', title: 'why'});
    expect(view.stamps).toEqual({health: 'B', jobs: 'B', settings: 'S'});
    expect(overviewView({}).stamps).toEqual({health: null, jobs: null, settings: null});
    expect(overviewView({}).services).toEqual([]);
    expect(freshness(null)).toEqual({text: 'Freshness unavailable', title: 'Read time not available'});
  });

  it('the cash line says why it is unavailable, never a number it does not have', () => {
    expect(cashLine(null, 'timed out')).toBe('UNAVAILABLE: timed out');
    expect(cashLine(null)).toBe('UNAVAILABLE');
    expect(cashLine({equity: null, unavailable: {base: 'no capital row'}})).toBe('UNAVAILABLE: no capital row');
  });

  it('a group of reads is stamped only once every read has settled', () => {
    expect(readStamp([{status: 'pending', fetchStatus: 'fetching'}, {status: 'success', dataUpdatedAt: 5}])).toBeNull();
    expect(readStamp([{status: 'error', errorUpdatedAt: Date.parse('2026-10-19T05:00:00Z')}, {status: 'success', dataUpdatedAt: Date.parse('2026-10-19T04:00:00Z')}]))
      .toBe('2026-10-19T05:00:00.000Z');
  });

  it('accounts group by broker; an unreadable body is an empty list, not a crash', () => {
    const view = accountsView([{id: 1, broker: 'zerodha'}, {id: 2, broker: 'groww'}, {id: 3}], {settings: [{key: 'k', value: 1}]});
    expect(Object.fromEntries(Object.entries(view.brokerGroups).map(([k, v]) => [k, v.length]))).toEqual({zerodha: 1, groww: 1, unknown: 1});
    expect(view.sysSettings).toHaveLength(1);
    expect(accountsView(undefined, null)).toEqual({accounts: [], sysSettings: [], brokerGroups: {}});
  });
});

describe('Backtest mapper', () => {
  const FAMILIES = {
    state: 'OK', run: {finished_at: '2026-10-17T19:50:00Z'}, freshness: {stale: false}, basis: 'Replay data.',
    families: [
      {family: 'STAGED_BREAKOUT', side: 'CE', trades: 49514, expectancy_rs: -438.7, t1_rate: 0.5622, from_session: '2016-10-21', to_session: '2026-10-01', certification: 'NOT_CERTIFIED',
        examples: {wins: [{rank: 0, symbol: 'NIFTY', contract: 'NIFTY26OCT25200CE', strike: 25200, entry_at: '2026-10-01T10:15:00+05:30', entry: 120, stop: 108, t1: 140, outcome: 'T1_BEFORE_STOP', net_rupees: 1210}],
          losses: [{rank: 0, symbol: 'RELIANCE', contract: 'RELIANCE', entry_at: '2026-09-30T11:00:00+05:30', entry: 1400, stop: 1388, t1: 1424, outcome: 'STOP_FIRST', exit_reason: 'STOP', net_rupees: -840}]}},
      {family: 'NEW_FAMILY', side: 'PE', trades: 0, expectancy_rs: null, t1_rate: null, certification: 'REJECTED'},
    ],
  };

  it('formats each family; unknown stays unknown (never 0)', () => {
    const view = familiesView(FAMILIES, stamp);
    expect(view.runStamp).toMatchObject({text: 'run IST(2026-10-17T19:50:00Z)', stale: false});
    const [staged, other] = view.rows;
    expect(staged).toMatchObject({name: 'Staged breakout', trades: '49,514', net: '−₹439', netTone: 'loss', t1: '56%', verdict: 'Unproven', sessions: '2016–2026', examplesLabel: '1 wins · 1 stops'});
    expect(other).toMatchObject({name: 'New family', net: 'unknown', t1: 'unknown', sessions: 'unknown', verdict: 'Failed holdout', examplesLabel: 'Examples', examples: []});
    expect(familiesView({...FAMILIES, freshness: {}}, stamp).runStamp.text).toBe('Not current · run IST(2026-10-17T19:50:00Z)');
    expect(familiesView({state: 'UNAVAILABLE', reason: 'no cache'}, stamp).unavailable).toBe('Backtest results unavailable: no cache');
    expect(familiesView({state: 'OLDER_VERSION', older_note: 'older rules'}, stamp).older).toBe('older rules');
    expect(familiesView({state: 'OK'}, stamp).older).toBeNull();
    expect(familiesView(null, stamp)).toBeNull();
  });

  it('examples are newest first; an option premium is never drawn on the index chart', () => {
    const [win, loss] = exampleRows(FAMILIES.families[0].examples);
    expect([win.kind, loss.kind]).toEqual(['win', 'loss']);
    expect(loss).toMatchObject({result: 'Stop first · stop', net: '−₹840', levels: '1400.00 · 1388.00 · 1424.00'});
    expect(win.levels).toBe('120.00 · 108.00 · 140.00 (premium)');
    expect(win.chart.startsWith('/market-insight?view=pvo&index=NIFTY')).toBe(true);
    const q = new URL(loss.chart, 'http://x').searchParams;
    expect([q.get('symbol'), q.get('entry'), q.get('stop'), q.get('t1')]).toEqual(['RELIANCE', '1400', '1388', '1424']);
    expect(chartLink({symbol: 'TCS', entry: 1}, '2026-10-16T11:40:00+05:30', 'STOP_HIT')).toMatch(/^\/chart\?symbol=TCS&kind=stock/);
  });

  it('the replay card: progress capped at 95 %, the summary in words and the rows mapped', () => {
    const view = replayView({days: ['2026-10-16'], seconds_per_day: 211, running: {session: '2026-10-16', elapsed_s: 42, expected_s: 211},
      last: {sessions: ['2026-10-16'], result: 'FAIL', failing: 1, ideas: 4, raised: 1, expected: 2, state_checks: {ok: 1, total: 2}, elapsed_s: 211.4, quiet_rows: 1,
        outcomes: {target: 1, stopped: 0, open_at_end: 0, other: 0},
        rows: [{time: '2026-10-16 14:00:00 IST', symbol: 'INFY', event: 'STOP_HIT', verdict: 'MISSING', expected: 'FIRED', expected_tier: 'critical', raised: 'NOT_ALERT', differences: ['a', 'b']}],
        idea_list: [{idea_id: 'i3', symbol: 'APOLLO', family: 'BREAKOUT', side: 'BUY', fired_at: '2026-10-16 14:00:00 IST', outcome: 'OPEN_AT_END', alerted: false, held_out: 'min_score'}]}});
    expect(view.minutesPerDay).toBe(3.5);
    expect(view.firstDay).toBe('2026-10-16');
    expect(view.running.text).toMatch(/· 42 s of about 3 min 31 s$/);
    expect(view.running.progress).toBe(20);
    expect(replayView({running: {elapsed_s: 500, expected_s: 211}}).running.progress).toBe(95);
    expect(view.last.verdict).toBe('1 problem found');
    expect(view.last.summary).toBe('4 ideas · the alert service raised 1 alert, the rules expected 2 · end-of-day states 1/2 right · took 3 min 31 s');
    expect(view.last.quiet).toBe('1 other alert-queue row correctly raised no alert.');
    expect(view.last.rows[0]).toMatchObject({time: '14:00', expected: 'Alert · critical', raised: 'No alert', verdictText: 'Missing alert', bad: true, differences: 'a; b'});
    expect(view.last.ideas[0]).toMatchObject({ended: 'Still open when the day ended (result unknown)', alerted: 'no (min score)', levels: 'unknown'});
    expect(replayView(null)).toMatchObject({days: [], running: null, last: null, firstDay: '', freeze: false});
  });

  it('maps TEST replay report facts from the response without inventing aggregates', () => {
    const view = testReplayReportView({sessions: ['2026-10-20'], symbols_with_data: 14,
      new_ideas_per_session: {'2026-10-20': 3}, outcomes: {T1_BEFORE_STOP: 1, OPEN: 2},
      reference_comparison: [{session: '2026-10-20', symbol: 'TCS', alert_id: 'a1', reproduced: true}],
      validation: {missed_triggers: [{symbol: 'INFY'}], point_in_time_and_ordering_problems: [], duplicate_ideas: [{idea_id: 'd1'}]}});
    expect(view).toMatchObject({
      sessions: '2026-10-20', symbols: 14,
      ideasBySession: ['2026-10-20: 3'],
      outcomes: ['t1 before stop: 1', 'open: 2'],
      reference: [{label: '2026-10-20 · TCS · a1', result: 'Reproduced'}],
      missed: [{symbol: 'INFY'}], duplicates: [{idea_id: 'd1'}],
    });
    expect(testReplayReportView(null)).toBeNull();
  });

  it('daily-engine runs: fraction or legacy percent win rate, unknowns say Unavailable', () => {
    expect(runMetrics({metrics: {win_rate: 0.5, total_trades: 12, profit_factor: 1.234}}).map(m => m.value)).toEqual(['50.0%', '12', '1.23']);
    expect(runMetrics({winRate: 40, trades: [1, 2]}).map(m => m.value)).toEqual(['40%', '2', 'Unavailable']);
    expect(runMetrics({}).map(m => m.value)).toEqual(['Unavailable', 'Unavailable', 'Unavailable']);
    expect(runList({items: [1]})).toEqual([1]);
    expect(runList(null)).toEqual([]);
    expect(savedRun({id: 7, symbol: 'TCS', runTime: 't'}, 0, stamp)).toMatchObject({key: 7, strategy: 'Strategy unavailable', span: 'Start unavailable → End unavailable · Saved IST(t)', metrics: null});
    expect(resultView({title: 'Latest run', data: {}, request: {symbol: 'TCS', start_date: 'a', end_date: 'b', config: {strategy_name: 's'}}})).toMatchObject({symbol: 'TCS', span: 'a → b · s'});
  });

  it('the run form is checked before anything is sent', () => {
    const ok = {symbol: ' tcs ', strategy: '', startDate: '2026-01-01', endDate: '2026-02-01', configText: '{"horizon_days": 5}'};
    expect(runRequest(ok).request).toEqual({symbol: 'TCS', start_date: '2026-01-01', end_date: '2026-02-01', config: {horizon_days: 5, strategy_name: 'default'}});
    expect(runRequest({...ok, configText: '[]'}).error).toBe('Configuration must be a JSON object.');
    expect(runRequest({...ok, endDate: '2025-01-01'}).error).toBe('Choose a symbol and a valid start/end date range.');
    expect(runRequest({...ok, configText: '{'}).error).toBeTruthy();
  });

  it('the publish line and the user strategies', () => {
    expect(publishLine(null)).toBeNull();
    expect(publishLine({status: 'publishing'})).toBe('Publishing to AIAD…');
    expect(publishLine({status: 'ok', published: 3, rejected: 0})).toBe('Publish: ok · accepted 3 · rejected 0. AIAD indexes them for search.');
    expect(publishLine({})).toBe('Publish: unknown · accepted Unavailable · rejected Unavailable. AIAD indexes them for search.');
    const runs = [{strategy_id: 'a', night: '2'}, {strategy_id: 'a', night: '1'}, {strategy_id: 'b', night: '2'}];
    expect(strategyRuns(runs)).toEqual({a: runs[0], b: runs[2]});
    expect(activeLimitReached({active: 5, max_active: 5})).toBe(true);
    expect(activeLimitReached({active: 1, max_active: 5})).toBe(false);
    expect(activeLimitReached(undefined)).toBe(false);
  });
});

describe('React Query hands results to the page without a timer (T-1227 root cause)', () => {
  it('a frozen clock does not hold a finished read back from the page', async () => {
    const {vi} = await import('vitest');
    const {notifyManager} = await import('@tanstack/react-query');
    vi.useFakeTimers();   // like Playwright's clock.pauseAt: setTimeout(0) never fires
    try {
      await import('../components/QueryProvider.jsx');
      const seen = vi.fn();
      notifyManager.schedule(seen);
      await Promise.resolve();
      expect(seen).toHaveBeenCalledTimes(1);
    } finally { vi.useRealTimers(); }
  });
});
