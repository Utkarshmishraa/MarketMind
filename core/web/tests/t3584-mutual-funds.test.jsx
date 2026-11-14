// T-3584 (owner 14 Nov 2026): Trades › Holdings has a Mutual funds card per Kite account: funds, value, Kite's own P&L,
// the NAV date, active SIPs and their commitment per frequency; rupees hidden on a viewer host; the account choice
// picks the account's card. Fails on the old code (no mutual-funds module, no getMutualFunds read). Fixture values only.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {getMutualFunds} from '../lib/api-client.js';
import {mutualFundsCards, navDateText, sipText} from '../components/portfolio/mutual-funds.jsx';

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const SUMMARY = {funds: 2, value: 8486, unvalued: 1, pnl: 245.9, navDates: ['2026-11-13'], activeSips: 2, pausedSips: 1,
  commitment: {monthly: 1000, weekly: 500}};
const A = {id: 'primary', letter: 'a', label: 'Account A', role: 'tracked', ok: true, summary: SUMMARY,
  funds: [{fund: 'SIM INDEX FUND', isin: 'INF000SIM001', folio: '1', units: 100, nav: 84.86, navDate: '2026-11-13', pnl: 245.9, value: 8486},
    {fund: 'SIM DEBT FUND', isin: 'INF000SIM002', folio: '2', units: 5, nav: null, navDate: null, pnl: null, value: null}],
  sips: [{fund: 'SIM INDEX FUND', status: 'ACTIVE', frequency: 'monthly', side: 'BUY', amount: 1000}]};
const B = {id: 'second', letter: 'b', label: 'Account B', role: 'book', ok: false, loggedIn: false, detail: 'Not logged in to Kite'};
const html = cards => cards.map(c => renderToStaticMarkup(<div>{c.chip}{c.body}</div>)).join('');

describe('T-3584 Mutual funds card', () => {
  it('reads the one owner-only route and keeps the per-account answer', async () => {
    const asked = [];
    vi.stubGlobal('fetch', vi.fn(async (url) => { asked.push(String(url));
      return {ok: true, status: 200, headers: new Headers(), json: async () => ({provider: 'KITE', accounts: [A, B]})}; }));
    const body = await getMutualFunds();
    expect(asked).toHaveLength(1);
    expect(asked[0]).toMatch(/\/zerodha\/holdings\/mutual-funds$/);   // under the owner-only /zerodha/holdings/ prefix
    expect(body.accounts.map(a => a.id)).toEqual(['primary', 'second']);
  });

  it('shows Kite value, P&L, NAV date, funds and SIP commitment on the owner PC', () => {
    const cards = mutualFundsCards({accounts: [A]}, {showRupees: true});
    expect(cards.map(c => c.title)).toEqual(['Mutual funds']);
    const out = html(cards);
    expect(out).toContain('2 funds');
    expect(out).toContain('₹8,486.00');
    expect(out).toContain('+₹245.90');
    expect(out).toContain('NAV of Fri 13 Nov');
    expect(out).toContain('1 without a NAV');
    expect(out).toContain('2 active SIPs · ₹1,000.00 a month · ₹500.00 a week · 1 paused');
  });

  it('hides every rupee figure on a viewer host and keeps the counts', () => {
    const out = html(mutualFundsCards({accounts: [A]}, {showRupees: false}));
    expect(out).not.toContain('₹');
    expect(out).toContain('2 funds');
    expect(out).toContain('2 active SIPs');
  });

  it('one card per account, named; the account choice picks one; a logged-out account says so', () => {
    const both = mutualFundsCards({accounts: [A, B]}, {showRupees: true, choice: 'both'});
    expect(both.map(c => c.title)).toEqual(['Mutual funds · Account A', 'Mutual funds · Account B']);
    expect(both[1]).toMatchObject({state: 'na', reason: 'Not logged in to Kite'});
    expect(html([both[1]])).toContain('not logged in');
    const onlyB = mutualFundsCards({accounts: [A, B]}, {showRupees: true, choice: 'b'});
    expect(onlyB.map(c => c.title)).toEqual(['Mutual funds · Account B']);
  });

  it('an unreadable answer is one unavailable card, never an empty book; nothing while pending', () => {
    expect(mutualFundsCards(null)).toMatchObject([{state: 'na'}]);
    expect(mutualFundsCards(null, {pending: true})).toEqual([]);
  });

  it('words: NAV dates and SIPs', () => {
    expect(navDateText([])).toBe('NAV date not sent by Kite');
    expect(navDateText(['2026-11-12', '2026-11-13'])).toBe('NAV of Thu 12 Nov to Fri 13 Nov');
    expect(sipText({activeSips: 0, pausedSips: 0}, true)).toBe('No active SIPs');
  });
});
