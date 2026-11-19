// T-3852 (found 17 Nov 2026 in session, System › Kite and accounts): the first card was built from the primary row
// (Account A) with the header's Kite state, which is market-data's check of the key that runs the app (Account B), so
// A's card could say CONNECTED while A was logged out; and B, the main book, sat under 'Further Kite accounts'. Now one
// card per account, the main book first, each with the state of ITS OWN row. Fails on the old code: no accountCards,
// A's card took the header's state, B was listed second as a 'further' account.
// Fixture rows of the broker's accounts read; fixed clock; no network; behaviour only (no pixels).
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

import {accountCards} from '../components/system/KiteView.jsx';
import {kiteAccountRows} from '../components/system/kite-accounts-model.js';
import {kiteTabView} from '../components/settings/model.js';

const NOW = Date.parse('2026-11-17T11:08:00+05:30');
const A = {account: 'primary', label: 'Account A', primary: true, role: 'tracked', setUp: true, hasApiKey: true, connected: false, tokenExpired: true};
const B = {account: 'second', label: 'Account B (main)', primary: false, role: 'book', setUp: true, hasApiKey: true, connected: true, tokenExpired: false};
const C = {account: 'third', label: 'Account C', primary: false, role: 'tracked', setUp: true, hasApiKey: true, connected: true, tokenExpired: false};
// the header's reading: the key that runs the app (B's) answers, so the app's Kite is CONNECTED
const APP = {state: kiteTabView({item: {state: 'connected'}, status: {connected: true, hasApiKey: true}, now: NOW}),
  status: {connected: false, hasApiKey: true, hasAccessToken: true, tokenExpired: true, apiKeyHint: 'abcd', userId: 'AB1234'}};
const ok = accounts => ({isError: false, data: {multiple: accounts.length > 1, accounts}});
const draw = card => renderToStaticMarkup(<article data-card={card.id}><h2>{card.title}</h2>{card.chip}{card.body}</article>);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const cardsOf = args => accountCards({dev: false, main: APP, onChanged: () => {}, now: NOW, ...args});

describe('T-3852 one Kite card per account, by role, each with its own state', () => {
  it('the rows are every account, the main book first whatever the file order', () => {
    expect(kiteAccountRows({query: ok([A, C, B])}).rows.map(r => r.account)).toEqual(['second', 'primary', 'third']);
    expect(kiteAccountRows({query: ok([A])})).toMatchObject({state: 'available', rows: [A]});
  });

  it('Account A logged out while the app runs on B: A\'s card says so, B is the first card', () => {
    const cards = cardsOf({query: ok([A, B])});
    expect(cards.map(c => c.id)).toEqual(['kite-account-second', 'kite-account-primary']);
    expect(cards.map(c => c.title)).toEqual(['Kite Account B (main)', 'Kite Account A (tracked)']);
    const [b, a] = cards;
    expect(renderToStaticMarkup(b.chip)).toContain('CONNECTED');
    expect(renderToStaticMarkup(a.chip)).toContain('EXPIRED');          // old code: CONNECTED, the header's state of B's key
    expect(a.urgency).toBe('act');
    expect(b.urgency).toBe('info');
    const html = text(draw(a));
    expect(html).toContain('Account A (tracked): not logged in');
    expect(html).not.toContain('Connected (checked');
    expect(text(draw(b))).toContain('Account B (main): logged in');
    expect(text(cards.map(draw).join(' '))).not.toMatch(/further/i);
  });

  it('the main book logged out is said on its own card, never on the other account\'s', () => {
    const [b, a] = cardsOf({query: ok([{...A, connected: true, tokenExpired: false}, {...B, connected: false, tokenExpired: true}])});
    expect(renderToStaticMarkup(b.chip)).toContain('EXPIRED');
    expect(renderToStaticMarkup(a.chip)).toContain('CONNECTED');
    expect(text(draw(b))).toContain('Account B (main): not logged in');
  });

  it('while the accounts read has no rows the one card is the app\'s Kite connection, with the read\'s state', () => {
    const loading = cardsOf({query: {isError: false, data: undefined}});
    expect(loading.map(c => c.id)).toEqual(['kite-connection', 'kite-accounts-state']);
    expect(loading[0].title).toBe('Kite connection');
    expect(loading[1].title).toBe('Kite accounts');
    expect(cardsOf({dev: true, query: {isError: false, data: undefined}}).map(c => c.id)).toEqual(['kite-connection']);
    expect(accountCards({dev: false, query: {isError: false, data: undefined}, onChanged: () => {}}).map(c => c.id)).toEqual(['kite-accounts-state']);
  });
});
