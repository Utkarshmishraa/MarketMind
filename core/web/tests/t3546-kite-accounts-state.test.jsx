// T-3546 (Systems & Backtest review, 14 Nov 2026): System › Kite and accounts showed the Kite account cards only
// when the accounts read worked; a failed read (getKiteAccounts returned null) made them vanish with no word. Now the read
// throws with its reason and the page says loading / unavailable (with a retry) / none / each account, polled once a minute
// with the header's read. Fails on the old code: no readKiteAccounts, no accounts state, a 503 drew no card.
// T-3852: the cards are every registered account (the main book first), not only the ones beside the primary file.
// Fixture bodies; no network; behaviour only (no pixels).
import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

import {readKiteAccounts, getKiteAccounts} from '../lib/api-client.js';
import {kiteAccountRows} from '../components/system/kite-accounts-model.js';

afterEach(() => vi.unstubAllGlobals());

const answer = (status, body) => vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), {status, headers: {'Content-Type': 'application/json'}})));
const TWO = {multiple: true, accounts: [{account: 'primary', label: 'Account A', primary: true, role: 'tracked', connected: true},
  {account: 'second', label: 'Account B (main)', primary: false, role: 'book', connected: false}]};
const failed = message => ({isError: true, error: new Error(message), data: undefined, refetch: vi.fn()});
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');

async function cardsHtml(args) {
  const {accountCards} = await import('../components/system/KiteView.jsx');
  const cards = accountCards({onChanged: () => {}, ...args});
  return {cards, html: renderToStaticMarkup(<div>{cards.map(c => <article key={c.id} data-card={c.id}><h2>{c.title}</h2>{c.chip}{c.body}</article>)}</div>)};
}

describe('T-3546 the accounts read says why it failed', () => {
  it('a 503 throws with its status; the null-returning reader is kept for the holdings split', async () => {
    answer(503, {detail: 'broker down'});
    await expect(readKiteAccounts()).rejects.toThrow('HTTP 503');
    expect(await getKiteAccounts()).toBe(null);
    answer(200, TWO);
    expect(await readKiteAccounts()).toEqual(TWO);
  });
});

describe('T-3546 the Kite accounts are never silently missing', () => {
  it('503 -> "Account status unavailable" with the reason and a retry button', async () => {
    answer(503, {});
    const error = await readKiteAccounts().catch(e => e);
    const query = {isError: true, error, data: undefined, refetch: vi.fn()};
    expect(kiteAccountRows({query})).toMatchObject({state: 'unavailable', text: 'Account status unavailable: HTTP 503.'});
    const {cards, html} = await cardsHtml({query});
    expect(cards.map(c => c.id)).toEqual(['kite-accounts-state']);
    expect(text(html)).toContain('Account status unavailable: HTTP 503.');
    expect(html).toContain('data-state="unavailable"');
    expect(text(html)).toContain('Try again');
  });

  it('loading, none and each account are said; a failed refresh keeps the last read rows and says so', async () => {
    expect(kiteAccountRows({query: {isError: false, data: undefined}})).toMatchObject({state: 'loading', text: 'Reading the account status…'});
    expect(kiteAccountRows({query: {isError: false, data: {multiple: false, accounts: []}}}))
      .toMatchObject({state: 'empty', text: 'No Kite account is registered.'});
    expect(kiteAccountRows({query: {isError: false, data: {multiple: false, accounts: [TWO.accounts[0]]}}}))
      .toMatchObject({state: 'available', rows: [TWO.accounts[0]]});   // one account: its own card, no state card
    const ok = await cardsHtml({query: {isError: false, data: TWO}});
    expect(ok.cards.map(c => c.id)).toEqual(['kite-account-second', 'kite-account-primary']);   // the main book first
    expect(text(ok.html)).toContain('Kite Account B (main)');
    const kept = await cardsHtml({query: {...failed('HTTP 502'), data: TWO}});
    expect(kept.cards.map(c => c.id)).toEqual(['kite-account-second', 'kite-account-primary', 'kite-accounts-state']);
    expect(text(kept.html)).toContain('Account status unavailable: HTTP 502; showing the last read.');
  });

  it('a development PC reads nothing and draws no accounts card', async () => {
    expect((await cardsHtml({dev: true, query: failed('HTTP 503')})).cards).toEqual([]);
  });
});

describe('T-3970 one page load asks for the account list once', () => {
  it('reads that overlap share one request; a later read asks again', async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify({accounts: []}), {status: 200}));
    vi.stubGlobal('fetch', fetch);
    try {
      const {readKiteAccounts} = await import('../lib/api-client');
      const asked = () => fetch.mock.calls.length;
      await Promise.all([readKiteAccounts(), readKiteAccounts()]);
      expect(asked()).toBe(1);
      await readKiteAccounts();
      expect(asked()).toBe(2);
    } finally { vi.unstubAllGlobals(); }
  });
});
