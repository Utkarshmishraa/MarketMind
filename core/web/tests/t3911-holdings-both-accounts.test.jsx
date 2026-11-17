// T-3911 (live 17 Nov 2026: Trades › Holdings, "Both accounts" showed Account B's value and count alone, Rs 5.98 L / 13
// stocks under the Both choice, Account A's SHIPWAVES left out; with B chosen the Holding review still listed an Account A
// section). Both now adds every account's own rows, named, and each tile says what it adds up; an account not read means
// no Both total (never one account's figure under the Both label); A or B shows that account's review alone. Fails on
// the old code (no bothAccountsHeadline, no parts on the tiles, no `only` on the review). Fixture values only; no network.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/lib/api-client', () => ({getKiteConnection: async () => ({}), getKiteHoldingsResult: async () => ({})}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()), useDrawer: () => ({open: () => {}})}));
const {BOTH_SCOPE, bothAccountsHeadline} = await import('../components/portfolio/PortfolioPage.jsx');
const {holdingsKpis, kiteFigures} = await import('../components/portfolio/holdings-template.jsx');
const {holdingReviewCards} = await import('../components/portfolio/holding-review.jsx');

const A = [{symbol: 'SHIPWAVES', exchange: 'BSE', quantity: 10, avgPrice: 20, ltp: 22, pnl: 20, dayChangePct: 1,
  accountId: 'primary', accountLabel: 'Account A', accountRole: 'tracked'}];
const B = [{symbol: 'SIMSTOCK', exchange: 'NSE', quantity: 5, avgPrice: 100, ltp: 110, pnl: 50, dayChangePct: 2,
  accountId: 'second', accountLabel: 'Account B (main)', accountRole: 'book'},
  {symbol: 'OTHERSTK', exchange: 'NSE', quantity: 2, avgPrice: 50, ltp: 40, pnl: -20, dayChangePct: -1,
    accountId: 'second', accountLabel: 'Account B (main)', accountRole: 'book'}];
const GB = {account: 'second', letter: 'b', label: 'Account B (main)', role: 'book', ok: true, rows: B, syncedAt: '2026-11-17T09:00:00Z'};
const GA = {account: 'primary', letter: 'a', label: 'Account A', role: 'tracked', ok: true, rows: A, syncedAt: '2026-11-17T08:59:00Z'};

describe('T-3911 Holdings: Both adds both accounts, named', () => {
  it('the Both read holds every account\'s rows and each account\'s own figures', () => {
    const both = bothAccountsHeadline([GB, GA]);
    expect(both.ok).toBe(true);
    expect(both.rows.map(r => [r.symbol, r.accountLabel])).toEqual([['SIMSTOCK', 'Account B (main)'], ['OTHERSTK', 'Account B (main)'], ['SHIPWAVES', 'Account A']]);
    expect(both.parts.map(p => [p.name, p.figures.total])).toEqual([['Account B (main)', 630], ['Account A (tracked)', 220]]);
    expect(both.syncedAt).toBe('2026-11-17T08:59:00Z');   // the older account's read
  });

  it('the tiles are the sum of both, labelled Both, each tile naming each account\'s figure', () => {
    const both = bothAccountsHeadline([GB, GA]);
    const tiles = holdingsKpis({kite: kiteFigures(both.rows), kiteAt: both.syncedAt, kiteReason: null, broker: null, needsLook: 0,
      showRupees: true, closed: true, scope: BOTH_SCOPE, parts: both.parts});
    const value = tiles.find(t => t.id === 'value');
    expect(value.label).toBe('Holdings value · Both accounts');
    expect(kiteFigures(both.rows).total).toBe(850);          // 630 (B) + 220 (A), not B's 630 alone
    expect(value.change).toBe('3 stocks in 2 accounts');
    const parts = renderToStaticMarkup(value.detail);
    expect(parts).toContain('Account B (main): ');
    expect(parts).toContain('2 stocks');
    expect(parts).toContain('Account A (tracked): ');
    expect(parts).toContain('1 stock');
    expect(renderToStaticMarkup(tiles.find(t => t.id === 'pnl').detail)).toContain('data-account="primary"');
    expect(tiles.find(t => t.id === 'pnl').source).toMatch(/both accounts added/);
  });

  it('one account not read: no Both total, the reason names that account', () => {
    const both = bothAccountsHeadline([GB, {...GA, ok: false, rows: []}]);
    expect(both).toMatchObject({ok: false, rows: [], parts: null});
    expect(both.detail).toBe('Account A (tracked) not read: no total of both accounts');
    const tiles = holdingsKpis({kite: null, kiteAt: null, kiteReason: both.detail, broker: null, showRupees: true, closed: true,
      scope: BOTH_SCOPE, parts: both.parts});
    expect(tiles[0]).toMatchObject({label: 'Holdings value · Both accounts', value: null, reason: both.detail});
  });
});

describe('T-3911 Holding review follows the account choice', () => {
  const review = {state: 'OK', computed_at: '2026-11-16T10:30:00Z', session: '2026-11-16', after_exit: {ideas: []},
    accounts: [{account: 'primary', label: 'Account A', role: 'tracked', state: 'OK', holdings: [{symbol: 'SHIPWAVES', state: 'OK', action: 'HOLD', action_text: 'Hold', short: {}}]},
      {account: 'second', label: 'Account B (main)', role: 'book', state: 'OK', holdings: [{symbol: 'SIMSTOCK', state: 'OK', action: 'HOLD', action_text: 'Hold', short: {}}]}]};
  const html = cards => cards.map(c => renderToStaticMarkup(c.body)).join('');

  it('B chosen: no Account A section, no A holding', () => {
    const out = html(holdingReviewCards(review, {only: ['second']}));
    expect(out).toContain('data-account="second"');
    expect(out).not.toContain('data-account="primary"');
    expect(out).not.toContain('SHIPWAVES');
  });

  it('Both: each account its own section', () => {
    const out = html(holdingReviewCards(review, {only: null}));
    expect(out).toContain('data-account="second"');
    expect(out).toContain('data-account="primary"');
  });
});
