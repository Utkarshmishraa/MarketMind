// T-1227: the System and Backtest pages are containers (hook -> mapper -> components/ui). These are the mappers: words,
// groups and formatted numbers only, every state and figure from the server. Fixture bodies only (SIMULATED).
import {describe, expect, it} from 'vitest';
import {accountsView, cashLine, freshness, jobRow, overviewView, readStamp, settingsGroups} from '../components/system/model.js';
import {
  activeLimitReached, chartLink, exampleRows, familiesView, strategyRuns,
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

  it('a job shows its IST run time and a clear state word', () => {
    expect(jobRow({job: 'backtest_run', status: 'SUCCESS', finished_at: '2026-10-19T01:40:00Z'})).toMatchObject({name: 'backtest run', tone: 'ok', ran: expect.stringMatching(/^Last run /)});
    expect(jobRow({job: 'certify', status: 'FAILED'})).toMatchObject({tone: 'critical', ran: 'Last run not recorded'});
  });

  it('carries the stale-backtest warning, the missing ban list and each section stamp from the server', () => {
    const view = overviewView({
      batch: {observed_at: 'B', jobs: [{job: 'a', status: 'OK'}], alerts: [{kind: 'BACKTEST_RESULTS_STALE', summary: 'Backtest 2 days old', message: 'why'}]},
      settings: {settings: SETTINGS, generated_at: 'S'},
    });
    expect(view.jobs).toHaveLength(1);
    expect(view.staleBacktest).toEqual({text: 'Backtest 2 days old', title: 'why'});
    expect(view.stamps).toEqual({health: 'B', jobs: 'B', settings: 'S'});
    expect(overviewView({}).stamps).toEqual({health: null, jobs: null, settings: null});
    expect(freshness(null)).toEqual({text: 'Freshness unavailable', title: 'Read time not available'});
  });

  it('the cash line says why it is unavailable, never a number it does not have', () => {
    expect(cashLine(null, 'timed out')).toBe('not available: timed out');
    expect(cashLine(null)).toBe('not available');
    expect(cashLine({equity: null, unavailable: {base: 'no capital row'}})).toBe('not available: no capital row');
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

  it('the user strategies', () => {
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
