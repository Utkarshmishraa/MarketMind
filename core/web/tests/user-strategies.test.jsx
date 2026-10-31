import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import MyStrategies, {blankSpec, conditionText, steps, timeSteps} from '../components/backtesting/MyStrategies.jsx';
import {StrategyRefused, USER_STRATEGY_KEYS, postUserStrategy} from '../hooks/useUserStrategies';

// T-1245: the user's own strategies on the Backtest page. Fixture data only (shape of
// orchestrator/user_strategies_router.py); every number below is the server's, the page only formats it.
const CAT = {
  label: 'RESEARCH · USER STRATEGY · replay on development data only · never an alert or a trade · UNPROVEN',
  indicators: [
    {id: 'close', label: 'Close price', scale: 'price', params: {}},
    {id: 'ema', label: 'EMA', scale: 'price', params: {length: [9, 21, 44]}},
    {id: 'vwap', label: 'Session VWAP', scale: 'price', params: {}, unavailable: 'VWAP is unavailable on an index'},
    {id: 'rsi', label: 'RSI (Wilder)', scale: 'oscillator', params: {length: [7, 14]}, value_range: [0, 100]},
  ],
  comparators: ['>', '<', '>=', '<=', 'crosses_above', 'crosses_below'], condition_kinds: ['compare_value', 'compare_indicator'],
  instruments: ['NIFTY 50', 'NIFTY BANK'], directions: ['CE', 'PE'], timeframes: ['1m', '5m', '15m'],
  session: {earliest_entry: '09:20', latest_entry: '15:00', latest_exit: '15:20'},
  stop_atr: [0.5, 3], target_r: [0.5, 4], max_active: 5, max_conditions: 5,
};
const SPEC = {name: 'EMA cross', instrument: 'NIFTY 50', direction: 'CE', timeframe: '5m', entry_from: '09:30', entry_until: '14:30',
  exit_by: '15:10', stop_atr: 1, target_r: 1.5, conditions: [
    {kind: 'compare_indicator', left: {indicator: 'close'}, op: 'crosses_above', right: {indicator: 'ema', length: 21}},
    {kind: 'compare_value', left: {indicator: 'rsi', length: 14}, op: '>', value: 55}]};
const LIST = {label: CAT.label, active: 1, max_active: 5, strategies: [
  {strategy_id: 'usr_1', active: true, updated_at: '2026-10-21T18:00:00+00:00', label: CAT.label,
    latest: {version: 2, name: 'EMA cross', spec: SPEC, fingerprint: 'f2', created_at: '2026-10-21T18:00:00+00:00'},
    versions: [{version: 2, name: 'EMA cross', spec: SPEC, fingerprint: 'f2', created_at: '2026-10-21T18:00:00+00:00'},
      {version: 1, name: 'EMA cross', spec: {...SPEC, target_r: 1}, fingerprint: 'f1', created_at: '2026-10-20T18:00:00+00:00'}]},
  {strategy_id: 'usr_2', active: false, updated_at: '2026-10-20T10:00:00+00:00', label: CAT.label,
    latest: {version: 1, name: 'RSI dip', spec: {...SPEC, name: 'RSI dip', direction: 'PE'}, fingerprint: 'g1', created_at: '2026-10-20T10:00:00+00:00'},
    versions: [{version: 1, name: 'RSI dip', spec: SPEC, fingerprint: 'g1', created_at: '2026-10-20T10:00:00+00:00'}]},
]};
const RUNS = {label: CAT.label, note: 'n', runs: [{run_id: 'usr_1-2026-10-21', strategy_id: 'usr_1', version: 2, night: '2026-10-21', status: 'COMPLETE',
  split: 'DEVELOPMENT', finished_at: '2026-10-21T21:05:00+00:00', label: CAT.label,
  result: {trades: 42, sessions: 42, target_rate: 0.4762, mean_r: 0.1905, mean_r_ci95: [-0.12, 0.51], basis: 'UNDERLYING ONLY · gross R',
    split: {development: ['2025-11-03', '2026-07-31'], development_sessions: 180, holdout_sessions_excluded: 60}}}]};

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
// T-2532: a glance row's sentence is its tooltip (and its drawer): reachable text = the visible text with each tooltip
const reachable = html => text(html.replace(/<[^>]*\stitle="([^"]*)"[^>]*>/g, (tag, title) => `${tag} ${title} `));

function render(node, data = {catalogue: CAT, list: LIST, results: RUNS}) {
  const client = new QueryClient({defaultOptions: {queries: {retry: false, staleTime: Infinity}}});
  if (data.catalogue) client.setQueryData(USER_STRATEGY_KEYS.catalogue, data.catalogue);
  if (data.list) client.setQueryData(USER_STRATEGY_KEYS.list, data.list);
  if (data.results) client.setQueryData(USER_STRATEGY_KEYS.results, data.results);
  return renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('builder choices come only from the catalogue', () => {
  it('times and multiples are dropdown steps inside the bounds', () => {
    expect(timeSteps('09:20', '09:40')).toEqual(['09:20', '09:25', '09:30', '09:35', '09:40']);
    expect(steps([0.5, 1.5])).toEqual([0.5, 0.75, 1, 1.25, 1.5]);
  });

  it('a new strategy starts valid: close crosses above EMA 21', () => {
    const spec = blankSpec(CAT);
    expect(spec).toMatchObject({instrument: 'NIFTY 50', direction: 'CE', timeframe: '5m'});
    expect(conditionText(CAT, spec.conditions[0])).toBe('Close price crosses above EMA(21)');
    expect(conditionText(CAT, SPEC.conditions[1])).toBe('RSI (Wilder)(14) above 55');
  });

  it('renders selects, never a formula box, and VWAP is offered disabled with its reason', () => {
    const html = render(<MyStrategies />);
    expect(html).not.toMatch(/<textarea/);
    expect(html).toMatch(/<option value="vwap" disabled=""[^>]*title="VWAP is unavailable on an index"/);
    expect(text(html)).toContain('Series vs series');
    expect(html).toMatch(/aria-label="Condition 1 comparator"/);
  });
});

describe('My strategies shows the server state', () => {
  it('labels everything RESEARCH · USER and never ranks', () => {
    const html = render(<MyStrategies />);
    const t = text(html);
    expect(t).toContain('RESEARCH · USER');
    expect(t).toContain('Active 1 of 5');
    expect(t).not.toContain('never an alert or a trade');   // T-2532: the label sentence is the row's drawer, not the face
    expect(reachable(html)).toContain('never an alert or a trade');
    expect(reachable(html)).toContain('1 of 5 active · results are never ranked against the idea families');
  });

  it('a card shows active state, rules, versions and the server-computed night result', () => {
    const t = reachable(render(<MyStrategies />));
    expect(t).toMatch(/EMA cross .*ACTIVE .*replayed each night/);
    expect(t).toContain('Close price crosses above EMA(21)');
    expect(t).toContain('2 versions');
    expect(t).toContain('v1 · saved 2026-10-20 18:00 UTC');
    expect(t).toContain('night of 2026-10-21');
    expect(t).toContain('Trades 42');
    expect(t).toContain('Target first 48%');
    expect(t).toContain('Mean +0.19 R');
    expect(t).toContain('−0.12 R to +0.51 R');
    expect(t).toContain('60 holdout sessions never looked at');
    expect(t).toMatch(/RSI dip .*OFF .*No night run yet/);
  });

  it('off this PC (and before the check runs) writes are not offered', () => {
    const html = render(<MyStrategies />);
    expect(html).not.toMatch(/>Activate</);
    expect(html).toMatch(/<fieldset disabled=""/);
  });

  it('nothing saved and a failed read each say so', () => {
    expect(text(render(<MyStrategies />, {catalogue: CAT, list: {...LIST, strategies: [], active: 0}, results: {runs: []}})))
      .toContain('No strategies saved yet');
    expect(text(render(<MyStrategies />, {}))).toContain('Loading the strategy builder');
  });
});

describe('writes', () => {
  it('a refusal carries every problem from the server', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({detail: {message: 'strategy refused',
      problems: ['stop_atr must be a number from 0.5 to 3', 'direction must be CE or PE']}}), {status: 422})));
    await expect(postUserStrategy('/api/ideas/strategy-lab/user-strategies', {spec: {}})).rejects.toSatisfy(
      e => e instanceof StrategyRefused && e.problems.length === 2 && e.problems[1] === 'direction must be CE or PE');
  });

  it('the active limit comes back as its own reason', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({detail: 'at most 5 strategies can be active; deactivate one first'}), {status: 409})));
    await expect(postUserStrategy('/x/usr_1/activate')).rejects.toThrow('at most 5 strategies');
  });
});
