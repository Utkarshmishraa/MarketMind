// T-3396 (live 12 Nov 2026 19:15: both Kite accounts connected, Holdings showed only Account A's one stock): Trades ›
// Holdings reads each Kite account's holdings on its own session, the book account first, a tracked one labelled, each
// with its own figures (never added together), an account not logged in said as that, and Kite's auction list as a
// warning per account. One account: today's one read and today's page. Fails on the old code (one read, one card, no
// groups, no auction line). Fixture values only; no network.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {getKiteHoldingsResult} from '../lib/api-client.js';
import {accountHoldingsCards, KiteHoldingsBody} from '../components/portfolio/PortfolioPage.jsx';
import {holdingsKpis, kiteFigures} from '../components/portfolio/holdings-template';

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const A = [{symbol: 'SHIPWAVES', exchange: 'BSE', quantity: 10, avgPrice: 20, ltp: 22, pnl: 20, dayChangePct: 1,
  accountId: 'primary', accountLabel: 'Account A', accountRole: 'tracked', inAuction: false}];
const B = [{symbol: 'SIMSTOCK', exchange: 'NSE', quantity: 5, avgPrice: 100, ltp: 110, pnl: 50, dayChangePct: 2,
  accountId: 'second', accountLabel: 'Account B (main)', accountRole: 'book', inAuction: true}];
const ACC_A = {account: 'primary', label: 'Account A', role: 'tracked', connected: true};
const ACC_B = {account: 'second', label: 'Account B (main)', role: 'book', connected: true};

function stub(accounts) {
  const asked = [];
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    const u = String(url);
    asked.push(u);
    const json = (body, headers = {}) => ({ok: true, status: 200, headers: new Headers(headers), json: async () => body});
    if (u.includes('/kite/accounts')) return json({accounts, multiple: accounts.length > 1});
    if (u.includes('account=second')) return json(B, {'X-Holdings-Auctions': 'read'});
    if (u.includes('account=primary')) return json(A, {'X-Holdings-Auctions': 'read'});
    return json(A);
  }));
  return asked;
}

describe('T-3396 holdings read per Kite account', () => {
  it('two accounts give two labelled groups, the book first; the headline is the book', async () => {
    stub([ACC_A, ACC_B]);
    const r = await getKiteHoldingsResult();
    expect(r.groups.map(g => [g.account, g.label, g.role])).toEqual([['second', 'Account B (main)', 'book'], ['primary', 'Account A', 'tracked']]);
    expect(r.groups.map(g => g.rows.map(x => x.symbol))).toEqual([['SIMSTOCK'], ['SHIPWAVES']]);
    expect(r.ok).toBe(true);
    expect(r.rows.map(x => x.symbol)).toEqual(['SIMSTOCK']);   // never both accounts' rows in one list
  });

  it('B not logged in: the server refuses B (no old copy of a session that is gone), B says not logged in, A shows', async () => {
    // T-3637: an account not logged in is still asked; the server answers its last good copy or refuses it
    vi.stubGlobal('fetch', vi.fn(async (url) => {
      const u = String(url);
      const json = (body, status = 200, headers = {}) => ({ok: status < 400, status, headers: new Headers(headers), json: async () => body});
      if (u.includes('/kite/accounts')) return json({accounts: [ACC_A, {...ACC_B, connected: false}], multiple: true});
      if (u.includes('account=second')) return json({detail: 'not logged in'}, 503, {'X-Kite-Account-State': 'not-logged-in'});
      return json(A, 200, {'X-Holdings-Auctions': 'read'});
    }));
    const r = await getKiteHoldingsResult();
    expect(r.groups[0]).toMatchObject({account: 'second', loggedIn: false, ok: false});
    expect(r.groups[0].detail).toMatch(/not logged in/);
    expect(r.rows.map(x => x.symbol)).toEqual(['SHIPWAVES']);
  });

  it('one account: one read, no groups (today\'s output)', async () => {
    const asked = stub([{...ACC_A, role: 'book'}]);
    const r = await getKiteHoldingsResult();
    expect(r.groups).toBeUndefined();
    expect(r).toMatchObject({ok: true, status: 200});
    expect(asked.filter(u => u.includes('/zerodha/holdings')).length).toBe(1);
  });
});

describe('T-3396 Holdings cards per Kite account', () => {
  const groups = [{account: 'second', label: 'Account B (main)', role: 'book', ok: true, loggedIn: true, rows: B, syncedAt: ''},
    {account: 'primary', label: 'Account A', role: 'tracked', ok: true, loggedIn: true, rows: A, syncedAt: ''}];
  const html = cards => cards.map(c => `<h3>${c.title}</h3>${renderToStaticMarkup(c.body)}`).join('');

  it('two labelled cards, book first, each with its own rows only', () => {
    const cards = accountHoldingsCards(groups, {showRupees: true});
    expect(cards.map(c => c.title)).toEqual(['Kite holdings · Account B (main)', 'Kite holdings · Account A (tracked)']);
    expect(cards.map(c => c.id)).toEqual(['kite', 'kite-primary']);
    const [b, a] = cards.map(c => renderToStaticMarkup(c.body));
    expect(b).toContain('SIMSTOCK'); expect(b).not.toContain('SHIPWAVES');
    expect(a).toContain('SHIPWAVES'); expect(a).not.toContain('SIMSTOCK');
    expect(b).toContain('data-testid="holdings-auction"');   // B's holding is in an auction; A's is not
    expect(a).not.toContain('holdings-auction');
  });

  it('totals per account, never mixed: the tiles are the named headline account alone', () => {
    const tiles = holdingsKpis({kite: kiteFigures(B), kiteAt: null, kiteReason: null, broker: null, needsLook: 0, showRupees: true,
      closed: true, scope: 'Account B (main)'});
    expect(tiles[0].label).toBe('Holdings value · Account B (main)');
    expect(kiteFigures(B).total).toBe(550);                   // B's 5 x 110, not A's 220 added
  });

  it('B not logged in: its card says so and shows no rows; A shows', () => {
    const out = html(accountHoldingsCards([{...groups[0], ok: false, loggedIn: false, rows: [], detail: 'Account B (main): not logged in to Kite.'}, groups[1]],
      {showRupees: true}));
    expect(out).toMatch(/Account B \(main\): not logged in/);
    expect(out).toContain('SHIPWAVES');
    expect(out).not.toContain('SIMSTOCK');
  });

  it('one account: the table body is as today (no account group, no auction line without an auction)', () => {
    const today = A.map(({accountId, accountLabel, accountRole, inAuction, ...row}) => row);
    const out = renderToStaticMarkup(<KiteHoldingsBody rows={today} showRupees />);
    expect(out).toContain('SHIPWAVES');
    expect(out).not.toContain('kite-account-group');
    expect(out).not.toContain('holdings-auction');
    expect(holdingsKpis({kite: kiteFigures(today), showRupees: true, closed: true})[0].label).toBe('Holdings value');
  });
});
