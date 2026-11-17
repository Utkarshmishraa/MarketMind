// T-3943 (live 17 Nov 2026: System › Kite and accounts, the Broker accounts card said "No broker accounts connected"
// while both Kite accounts were logged in: the card read only the old broker-config list, GET /api/broker/accounts,
// which is empty). The card now lists the Kite accounts from the Kite accounts read (the same read as the Kite account
// cards and the header chip), label, role and login state only, and never says "none connected" while that read has an
// account. Fails on the old code (no Kite rows, the empty-list sentence). Fixture values only; no network.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import AccountsCard, {kiteAccountRows} from '../components/system/accounts/AccountsCard.jsx';
import {codesOnScreen} from './support/system-view';

const empty = {data: [], isError: false, isPending: false, error: null, refetch: async () => {}, dataUpdatedAt: 1};
const kiteRead = over => ({isError: false, isPending: false, error: null, data: {multiple: true, accounts: [
  {account: 'primary', label: 'Account A', role: 'tracked', primary: true, connected: true, tokenExpired: false},
  {account: 'second', label: 'Account B (main)', role: 'book', primary: false, connected: true, tokenExpired: false}]}, ...over});

describe('T-3943 Broker accounts card: the Kite accounts', () => {
  it('both Kite accounts logged in: both listed with role and state, never "No broker accounts connected"', () => {
    const out = renderToStaticMarkup(<AccountsCard query={empty} kite={kiteRead()} />);
    expect(out).toContain('Kite · Account A (tracked): logged in');
    expect(out).toContain('Kite · Account B (main): logged in');
    expect(out).not.toContain('No broker accounts connected');
    expect(codesOnScreen(out)).toEqual([]);
  });

  it('labels and roles only: no key, token or other field reaches the rows', () => {
    const k = kiteRead();
    k.data.accounts[0] = {...k.data.accounts[0], apiKey: 'SECRETKEY', accessToken: 'SECRETTOKEN'};
    expect(kiteAccountRows(k)).toEqual([{id: 'primary', title: 'Account A (tracked)', state: 'logged in'},
      {id: 'second', title: 'Account B (main)', state: 'logged in'}]);
    expect(renderToStaticMarkup(<AccountsCard query={empty} kite={k} />)).not.toContain('SECRET');
  });

  it('an expired login says so for that account; a failed Kite read says so, never "none connected"', () => {
    const k = kiteRead();
    k.data.accounts[0] = {...k.data.accounts[0], connected: false, tokenExpired: true};
    expect(renderToStaticMarkup(<AccountsCard query={empty} kite={k} />)).toContain('Kite · Account A (tracked): login expired');
    const failed = renderToStaticMarkup(<AccountsCard query={empty} kite={{isError: true, error: new Error('HTTP 502'), data: undefined}} />);
    expect(failed).toContain('The Kite accounts could not be read: HTTP 502');
    expect(failed).not.toContain('No broker accounts connected');
  });

  it('no Kite read (a development PC) and no accounts: the empty sentence as before', () => {
    expect(renderToStaticMarkup(<AccountsCard query={empty} kite={null} />)).toContain('No broker accounts connected');
  });
});
