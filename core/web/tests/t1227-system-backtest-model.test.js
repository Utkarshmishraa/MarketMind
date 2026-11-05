// T-1227: the System and Backtest pages are containers (hook -> mapper -> components/ui). These are the mappers: words,
// groups and formatted numbers only, every state and figure from the server. Fixture bodies only (SIMULATED).
import {describe, expect, it} from 'vitest';
import {accountsView, settingsGroups} from '../components/system/model.js';
import {buildControls} from '../lib/session-controls.js';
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

  // T-2507: Every setting is the one list: each registry row carries its enforcement chip; the Checks controls are its
  // first group and the alerts-per-day cap is found by searching for it (old code: three lists, no cap here)
  it('every row carries its enforcement chip; the controls lead; "alerts per day" finds the writable cap', () => {
    const rows = [...SETTINGS, {id: 'rules.risk_gate_details', group: 'Rules', value: {non_overridable_checks: ['fo_ban'], min_override_chars: 20}},
      {id: 'rules.max_spread_pct', group: 'Rules', label: 'Bid-ask spread', enforcement: 'ENFORCED', value: 5}];
    const controls = buildControls({overview: {settings: rows}, alertCap: {value: 10, choices: [5, 10, 20]}});
    const all = settingsGroups(rows, '', controls);
    expect(all[0].group).toBe('Controls');
    const spread = all.find(g => g.group === 'Rules').rows.find(r => r.key === 'rules.max_spread_pct');
    expect(spread.chip).toMatchObject({code: 'OVERRIDE', label: 'ENFORCED · override with written reason (20+ characters)'});
    const found = settingsGroups(rows, 'alerts shown per day', controls);
    expect(found.map(g => g.group)).toEqual(['Controls']);
    expect(found[0].rows[0]).toMatchObject({key: 'control-alert-cap', control: {id: 'alert-cap', selected: '10', choices: ['', '5', '10', '20']}});
    expect(settingsGroups(rows, 'ENFORCED · override').flatMap(g => g.rows.map(r => r.key))).toContain('rules.max_spread_pct');   // search by chip
  });

  it('accounts group by broker; an unreadable body is an empty list, not a crash (the Accounts status table is gone)', () => {
    const view = accountsView([{id: 1, broker: 'zerodha'}, {id: 2, broker: 'groww'}, {id: 3}]);
    expect(Object.fromEntries(Object.entries(view.brokerGroups).map(([k, v]) => [k, v.length]))).toEqual({zerodha: 1, groww: 1, unknown: 1});
    expect(accountsView(undefined)).toEqual({accounts: [], brokerGroups: {}});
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
    expect(staged).toMatchObject({name: 'Staged breakout', trades: '49,514', net: '−₹439', netTone: 'loss', t1: '56%', verdict: 'Not passed yet', sessions: '2016–2026', examplesLabel: '1 wins · 1 stops'});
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
    // Part 9 (one path): the option's own chart on Charts, its premium never drawn on the index chart
    const w = new URL(win.chart, 'http://x');
    expect([w.pathname, w.searchParams.get('symbol'), w.searchParams.get('entry')]).toEqual(['/chart', 'NIFTY', null]);
    expect(w.searchParams.get('contract')).toMatch(/^NIFTY/);
    const q = new URL(loss.chart, 'http://x').searchParams;
    expect([q.get('symbol'), q.get('entry'), q.get('stop'), q.get('t1')]).toEqual(['RELIANCE', '1400', '1388', '1424']);
    expect(chartLink({symbol: 'TCS', entry: 1}, '2026-10-16T11:40:00+05:30', 'STOP_HIT')).toMatch(/^\/chart\?symbol=TCS&kind=stock/);
  });

  it('T-2869: each example names its lot and the lot basis (historical NSE lot, today\'s lot, the real contract\'s, or not recorded)', () => {
    const one = t => exampleRows({wins: [{rank: 0, entry_at: '2026-10-01T10:00:00+05:30', symbol: 'NIFTY', outcome: 'T1_BEFORE_STOP', ...t}], losses: []})[0].lot;
    expect(one({lot_size: 75, lot_size_basis: 'DATED_LOT'})).toBe('Lot 75 · historical NSE lot of that expiry');
    expect(one({lot_size: 25, lot_size_basis: 'DATED_LOT_UNVALIDATED'})).toBe('Lot 25 · historical NSE lot of that expiry, source not yet verified');
    expect(one({lot_size: 1250, lot_size_basis: 'CURRENT_CATALOGUE'})).toBe('Lot 1,250 · today’s lot (no historical lot on record)');
    expect(one({lot_size: 8000, layer: 'REAL_OPTION'})).toBe('Lot 8,000 · the real contract’s lot');
    expect(one({lot_size: 75, layer: 'MODELLED'})).toBe('Lot 75 · lot basis not recorded in this run (stored from the next nightly run)');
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
