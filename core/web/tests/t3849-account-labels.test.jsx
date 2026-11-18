// T-3849 (17 Nov 2026, both Kite accounts): the charges check on Trades > History and "Your Kite alerts" showed Account
// B's answer unlabelled under every account choice. Now each read follows the account choice and each answer names its
// account; Both shows each account's own answer, one after the other. Old behaviour: no account name on either card,
// one read for every choice. Fixed SIMULATED answers, a fixed clock, no network, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {ChargesCheckBody, chargesPath} from '../components/trades/history/ChargesCheck';
import {KiteAlertsBody} from '../components/dashboard/KiteAlerts';

const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const A = {id: 'primary', letter: 'a', label: 'Account A', role: 'tracked'};
const B = {id: 'second', letter: 'b', label: 'Account B (main)', role: 'book'};
const check = (account, headline) => ({state: 'ok', headline, rows: [], notes: [], basis: 'basis', account});
const alerts = (account, names) => ({state: 'ok', account, basis: 'basis',
  rows: names.map(n => ({id: n, name: n, status: 'on', condition: 'last price above 1,500'}))});

describe('the charges check names its Kite account', () => {
  it('reads the chosen account', () => {
    expect(chargesPath('a')).toBe('/api/trades/personal/kite-charges?account=a');
    expect(chargesPath('both')).toBe('/api/trades/personal/kite-charges?account=both');
  });

  it('one account: the answer says whose charges they are', () => {
    const words = text(render(<ChargesCheckBody data={check(A, 'No fills today: nothing to check')} />));
    expect(words).toMatch(/Account A No fills today/);
    expect(words).not.toMatch(CODE);
  });

  it('Both: each account its own check, named, never one mixed total', () => {
    const html = render(<ChargesCheckBody data={{state: 'accounts', accounts: [check(A, 'No fills today: nothing to check'),
      check(B, 'Kite charged ₹669.24 on 15 orders')]}} />);
    const words = text(html);
    expect(words.indexOf('Account A')).toBeLessThan(words.indexOf('Account B (main) Kite charged ₹669.24'));
    expect(html.match(/data-testid="charges-check"/g)).toHaveLength(2);
  });

  it('a not-read account says which account was not read', () => {
    expect(text(render(<ChargesCheckBody data={{state: 'not_read', reason: 'Kite is not logged in', account: A}} />)))
      .toMatch(/Account A Charges check not read: Kite is not logged in/);
  });
});

describe('Your Kite alerts names its Kite account', () => {
  it('one account and Both', () => {
    expect(text(render(<KiteAlertsBody data={alerts(A, ['SHIPWAVES'])} now={0} />))).toMatch(/Account A 1 alert on Kite/);
    const words = text(render(<KiteAlertsBody data={{state: 'accounts', accounts: [alerts(A, ['SHIPWAVES']),
      alerts(B, ['COCHINSHIP', 'SBIN'])]}} now={0} />));
    expect(words).toMatch(/Account A 1 alert on Kite · 1 active/);
    expect(words).toMatch(/Account B \(main\) 2 alerts on Kite · 2 active/);
    expect(words).not.toMatch(CODE);
  });
});
