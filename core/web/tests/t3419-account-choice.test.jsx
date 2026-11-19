// T-3419 (owner 12 Nov 2026 23:00: "Performance showed 0 closed for B with no way to see A; both users' data managed
// properly with an A/B option"): ONE account selector (A, B, Both), remembered per viewer (default B, the main book), and
// every money read on Trades (Today, History, Performance, the day review, the range) and Holdings follows it. Both =
// each account's own figures side by side, never one mixed total; each card names its account under Both. The figures
// are the server's (never added here). Also owner 12 Nov 23:40 "Trades in a range - ui not proper": the range's rows
// are whole two-line rows (not the alerts list's 44 px column) in a list that scrolls inside the card. Fixture values
// only; no network, no clock of its own.
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DEFAULT_ACCOUNT, ACCOUNT_KEY, readAccountChoice, saveAccountChoice, withAccount} from '../lib/account-choice';
import AccountSelector from '../components/ui/AccountSelector.jsx';
import {totalsKpis, TODAY_LABEL} from '../lib/trade-totals';
import {getTradesView, mergeView, viewScope} from '../lib/trades-view';
import {extraKpis} from '../components/trades/trades-extras.js';
import Results from '../components/trades/Results.jsx';
import {OpenRow} from '../components/trades/TradesList.jsx';
import {DAY_REVIEW_PATH} from '../components/trades/history/DayAndAlerts.jsx';
import {historyCards} from '../components/trades/history/history-cards.jsx';
import {ANALYTICS_PATH} from '../components/trades/history/history-model.js';
import {RANGE_PATH, rangeView} from '../components/trades/history/RangeTrades.jsx';
import {chosenHoldings} from '../components/portfolio/PortfolioPage.jsx';

const CHOICES = [{id: 'primary', letter: 'a', label: 'Account A', role: 'tracked'},
  {id: 'second', letter: 'b', label: 'Account B (main)', role: 'book'}];
const store = new Map();
beforeEach(() => {
  store.clear();
  vi.stubGlobal('localStorage', {getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v))});
});
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const wrap = node => renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>);

describe('T-3419 the one account selector', () => {
  it('defaults to B, remembers the viewer\'s pick, and survives a blocked store', () => {
    expect(DEFAULT_ACCOUNT).toBe('b');
    expect(readAccountChoice()).toBe('b');
    saveAccountChoice('a');
    expect(store.get(ACCOUNT_KEY)).toBe('a');
    expect(readAccountChoice()).toBe('a');
    saveAccountChoice('nonsense');                     // ignored: never a choice the server does not know
    expect(readAccountChoice()).toBe('a');
    vi.stubGlobal('localStorage', {getItem: () => { throw new Error('blocked'); }, setItem: () => { throw new Error('blocked'); }});
    saveAccountChoice('both');                         // remembered for this tab when the store throws
    expect(readAccountChoice()).toBe('both');
    saveAccountChoice('b');
  });
  it('draws A, B and Both with two accounts, nothing with one', () => {
    const html = renderToStaticMarkup(<AccountSelector choices={CHOICES} />);
    expect(html).toContain('data-testid="account-selector"');
    expect(html.match(/data-account="(a|b|both)"/g)).toEqual(['data-account="a"', 'data-account="b"', 'data-account="both"']);
    expect(html).toMatch(/aria-pressed="true"[^>]*data-account="b"/);          // default B pressed
    expect(html).toContain('title="Account B (main)"');
    expect(renderToStaticMarkup(<AccountSelector choices={[CHOICES[0]]} />)).toBe('');
  });
  it('every money read carries the choice', async () => {
    expect(withAccount('/x', 'a')).toBe('/x?account=a');
    expect(withAccount('/x?y=1', 'both')).toBe('/x?y=1&account=both');
    expect(ANALYTICS_PATH('month', 'a')).toBe('/api/trades/analytics?period=month&account=a');
    expect(DAY_REVIEW_PATH('2026-11-12', 'both')).toBe('/api/ideas/personal/day-review?date=2026-11-12&account=both');
    expect(RANGE_PATH('2026-11-01', '2026-11-12', 'a')).toBe('/api/trades/personal/closed?from=2026-11-01&to=2026-11-12&account=a');
    const asked = [];
    await getTradesView('r-1', async url => { asked.push(url); return {ok: true, json: async () => ({})}; }, 'a');
    expect(asked[0]).toMatch(/\/api\/trades\/personal\/view\?since=r-1&account=a$/);
  });
});

describe('T-3419 Trades honours the choice', () => {
  const one = (net, open) => ({today: {net, open, is_today: true, trades: 1, won: 1, lost: 0}, week: {net: net * 2, trades: 2}});
  it('A or B: one account\'s three tiles; Both: each account\'s own tiles, named, never one total', () => {
    expect(totalsKpis({state: 'ok', ...one(300, 100)}).map(t => t.label)).toEqual([TODAY_LABEL, 'Open P&L', 'Net this week']);
    const both = totalsKpis({state: 'ok', accounts: [{account: CHOICES[0], ...one(-700, 9000)}, {account: CHOICES[1], ...one(3400, 1500)}]});
    // T-3811 (19 Nov): the account's letter LEADS the label (a name at the end was cut off the tile); its name leads the help
    expect(both.map(t => t.label)).toEqual([`A: ${TODAY_LABEL}`, 'A: Open P&L', 'A: Net this week',
      `B: ${TODAY_LABEL}`, 'B: Open P&L', 'B: Net this week']);
    expect(both.map(t => t.help.split('. ')[0])).toEqual(['Account A', 'Account A', 'Account A', 'Account B (main)', 'Account B (main)', 'Account B (main)']);
    expect(both.map(t => t.numeric)).toEqual([-700, 9000, -1400, 3400, 1500, 6800]);   // the server's figures, none added
    expect(new Set(both.map(t => t.id)).size).toBe(6);
  });
  it('the view knows whose figures it holds, and the book-only tiles leave a tracked account and Both', () => {
    const view = mergeView(null, {rev: 'e-1', parts: {}, account_choices: CHOICES, accounts: [CHOICES[0]]});
    expect(view.choices).toEqual(CHOICES);
    expect(viewScope(view)).toBe('other');
    expect(viewScope({choices: CHOICES, served: [CHOICES[1]]})).toBe('book');
    expect(viewScope({choices: CHOICES, served: CHOICES})).toBe('both');
    expect(viewScope({choices: [], served: []})).toBe('book');                        // one account: as before
    const ids = scope => extraKpis({scope}).map(t => t.id);
    expect(ids('book')).toEqual(['wonlost', 'givenback', 'broken', 'room']);
    expect(ids('other')).toEqual(['wonlost', 'givenback', 'broken']);   // T-3432: its own best and close
    expect(ids('both')).toEqual(['broken']);
  });
  it('T-3432: Given back is each account\'s own best against its own figure now; Both = one tile per account', () => {
    const notes = {state: 'ok', accounts: [{account: CHOICES[0], state: 'ok', given_back: 45002, best: 75002},
      {account: CHOICES[1], state: 'ok', given_back: 83207, best: 2500}]};
    const tiles = extraKpis({scope: 'both', notes}).filter(t => t.id.startsWith('givenback'));
    expect(tiles.map(t => [t.id, t.label])).toEqual([['givenback-a', 'A: Given back'], ['givenback-b', 'B: Given back']]);   // T-3811
    expect(tiles[1].value).not.toBe(tiles[0].value);                                        // never one account's best for the other
    expect(tiles[1].change).toContain('2,500');                                              // B's own best, not A's 75,002
    const one = extraKpis({scope: 'other', notes: {state: 'ok', given_back: 45002, best: 75002}}).find(t => t.id === 'givenback');
    expect(one.change).toContain('75,002');
  });
  it('under Both each trade card names its account; Results shows each account\'s own row', () => {
    const row = {id: 'o1', name: 'NIFTY 24500 CE', account: CHOICES[0], now: {}, chips: []};
    expect(wrap(<OpenRow row={row} now={0} onSelect={() => {}} />)).toContain('data-testid="open-account" data-account="a"');
    expect(wrap(<OpenRow row={{...row, account: undefined}} now={0} onSelect={() => {}} />)).not.toContain('open-account');
    const block = (account, trades) => ({account, state: 'ok', row: {trades, net: 10}, by_type: [], losing: []});
    const html = renderToStaticMarkup(<Results part={{state: 'ok', accounts: [block(CHOICES[0], 1), block(CHOICES[1], 5)]}} />);
    expect(html).toContain('data-testid="results-accounts"');
    expect(html.indexOf('Account A')).toBeLessThan(html.indexOf('Account B (main)'));
  });
  it('Performance under Both is each account\'s own cards, named; the range and day review follow the choice', () => {
    const report = account => ({account, period: 'month', overview: {}});
    const cards = historyCards({history: {period: 'month', account: 'both', data: {accounts: [report(CHOICES[0]), report(CHOICES[1])]},
      error: '', setPeriod: () => {}, retry: () => {}}});
    const ids = cards.map(c => c.id);
    expect(ids).toContain('performance-a');
    expect(ids).toContain('performance-b');
    expect(cards.find(c => c.id === 'performance-b').title).toBe('Performance · Account B (main)');
    expect(ids.filter(id => id === 'range')).toHaveLength(1);
  });
});

describe('T-3419 Trades in a range', () => {
  const body = {items: [
    {id: '1', name: 'HAVELLS NOV 1160 CE', net_since_entry: 2466.15, exit_at: '2026-11-12T12:26:00+05:30', account: CHOICES[1]},
    {id: '2', name: 'NIFTY 9th w NOV 25000 CE', net_since_entry: 27392.75, exit_at: '2026-11-09T15:39:00+05:30', account: CHOICES[0]}],
  accounts: [{account: CHOICES[0], trades: 1, won: 1, lost: 0, net: 27392.75, unknown: 0},
    {account: CHOICES[1], trades: 1, won: 1, lost: 0, net: 2466.15, unknown: 0}]};
  it('the sums are the server\'s, one per account under Both, and each row names its account', () => {
    const v = rangeView(body);
    expect(v.summaries.map(s => [s.account.letter, s.net])).toEqual([['a', 27392.75], ['b', 2466.15]]);
    expect(v.rows.map(r => [r.id, r.account?.letter])).toEqual([['1', 'b'], ['2', 'a']]);
    const single = rangeView({items: body.items.slice(0, 1), accounts: body.accounts.slice(1)});
    expect(single.named).toBe(false);
    expect(single.rows[0].account).toBeNull();                      // A or B alone: the selector says whose they are
  });
});

describe('T-3419 Holdings honours the choice', () => {
  const groups = [{account: 'second', letter: 'b', label: 'Account B (main)', role: 'book', ok: true, rows: [{symbol: 'SIMSTOCK'}]},
    {account: 'primary', letter: 'a', label: 'Account A', role: 'tracked', ok: true, rows: [{symbol: 'SHIPWAVES'}]}];
  const data = {...groups[0], groups};
  it('A or B is that account alone (its rows head the page); Both keeps each account\'s card', () => {
    const a = chosenHoldings(data, 'a');
    expect(a.rows.map(r => r.symbol)).toEqual(['SHIPWAVES']);
    expect(a.groups.map(g => g.account)).toEqual(['primary']);
    expect(chosenHoldings(data, 'b').groups.map(g => g.account)).toEqual(['second']);
    expect(chosenHoldings(data, 'both').groups).toHaveLength(2);
    const lone = {ok: true, rows: [{symbol: 'X'}]};
    expect(chosenHoldings(lone, 'a')).toBe(lone);                  // one account: the read as it is
  });
});
