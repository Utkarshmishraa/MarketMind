// T-4160 (19 Nov 2026 accounts batch): the Kite login tile says which account's key the app's data runs on, from the broker
// accounts read's `runsApp` (the same key rule market-data uses). Fails on the old code: the tile said only 'until <time>'.
// SIMULATED rows; no clock, no network.
import {describe, expect, it} from 'vitest';
import {kiteAccountsKpis, runningAccount} from '../components/system/kite-accounts-model';

const STATE = {code: 'CONNECTED', tone: 'ok', validUntil: '06:00 tomorrow', line: 'Logged in.'};
const BOTH = [{account: 'primary', label: 'Account A', role: 'tracked', runsApp: false}, {account: 'second', label: 'Account B (main)', role: 'book', runsApp: true}];

describe('Kite login tile: which key runs the app', () => {
  it('names the account the app runs on when there are two', () => {
    const login = kiteAccountsKpis({state: STATE, usage: undefined, accounts: BOTH}).find(k => k.id === 'login');
    expect(login.change).toBe('until 06:00 tomorrow · runs on Account B (main)');
  });

  it('says nothing more with one account, no read, or nobody running the app', () => {
    const only = kiteAccountsKpis({state: STATE, usage: undefined, accounts: [BOTH[1]]}).find(k => k.id === 'login');
    expect(only.change).toBe('until 06:00 tomorrow');
    expect(kiteAccountsKpis({state: STATE, usage: undefined}).find(k => k.id === 'login').change).toBe('until 06:00 tomorrow');
    expect(runningAccount(BOTH.map(r => ({...r, runsApp: false})))).toBe('');
    expect(runningAccount(undefined)).toBe('');
    expect(runningAccount([null, 'x', {account: 'a', runsApp: true}, {account: 'b'}])).toBe('a');
  });
});
