// T-3663 (owner 16 Nov 2026 UI sweep). Mocked data, fixed clock; behaviour only, no layout values.
// 1. System › Kite and accounts: the two account login cards (Account A, Account B) were two components with different
//    fields, buttons and states (the second had no session rows, no steps, no permission checks, its own state words).
//    Now both are the one card (kiteAccountCard / KiteConnection). Fails on the old code: kiteAccountCard did not exist
//    and a further account's body had no steps.
// 2. No value is cut with an ellipsis on the Option chain and Charts pages (owner: long values wrap, wide tables scroll).
import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {furtherAccountCards, kiteAccountCard} from '../components/system/KiteView.jsx';
import {accountItem, accountStatus} from '../components/settings/KiteSection.jsx';
import {kiteTabView} from '../components/settings/model.js';

const NOW = Date.parse('2026-11-16T10:00:00+05:30');
const A = {account: 'primary', label: 'Account A', primary: true, role: 'tracked', setUp: true, hasApiKey: true, connected: true, tokenExpired: false};
const B = {account: 'second', label: 'Account B (main)', primary: false, role: 'book', setUp: true, hasApiKey: true, connected: false, tokenExpired: true};
const MAIN_STATUS = {connected: true, hasApiKey: true, hasAccessToken: true, tokenExpired: false, apiKeyHint: 'abcd'};
const REDIRECT = {url: 'http://localhost:3000/kite-callback'};
const query = {isError: false, data: {multiple: true, accounts: [A, B]}};

const draw = card => renderToStaticMarkup(<article data-card={card.id}><h2>{card.title}</h2>{card.chip}{card.body}</article>);
/** The card's structure with its account's own words taken out: tags, steps, field types, button and link words. */
const shape = html => [...html.replace(/Account [AB]( \(main\))?/g, 'X').matchAll(/<(ol|li|form|input|button|a|h3|table)\b([^>]*)>([^<]*)/g)]
  .map(([, tag, attrs, words]) => `${tag}${/data-step="(\w+)"/.exec(attrs)?.[0] || ''}${/type="(\w+)"/.exec(attrs)?.[0] || ''}:${tag === 'a' ? '' : words.trim()}`);

describe('T-3663 the two Kite account cards are the same card', () => {
  const main = kiteAccountCard({id: 'kite-connection', row: A, status: MAIN_STATUS, redirect: REDIRECT, onChanged: () => {},
    state: kiteTabView({item: {state: 'connected'}, status: MAIN_STATUS, now: NOW})});
  const [second] = furtherAccountCards({dev: false, query, onChanged: () => {}, redirect: REDIRECT, now: NOW});

  it('same title form, chip words from the same states, the same drawer', () => {
    expect(main.title).toBe('Kite Account A (tracked)');
    expect(second.title).toBe('Kite Account B (main)');
    expect(renderToStaticMarkup(main.chip)).toContain('CONNECTED');
    expect(renderToStaticMarkup(second.chip)).toContain('EXPIRED');   // the same state words as the main account's
    expect(renderToStaticMarkup(second.detail)).toBe(renderToStaticMarkup(main.detail));
  });

  it('same layout, fields and buttons: account line, session rows, the three steps, Disconnect', () => {
    const a = draw(main), b = draw(second);
    expect(shape(b)).toEqual(shape(a));
    for (const html of [a, b]) {
      expect(html).toContain('data-testid="kite-account"');
      expect(html).toContain('data-account-line=""');
      expect([...html.matchAll(/data-step="(\w+)"/g)].map(m => m[1])).toEqual(['key', 'login', 'checks']);
      expect(html).toContain('type="password"');
      expect(html).toContain('http://localhost:3000/kite-callback');
      expect(html).toMatch(/>Disconnect<\/button>/);
    }
    expect(a).toContain('href="/api/kite/login"');
    expect(b).toContain('href="/api/kite/login?account=second"');   // its own login
    expect(b).toContain('Account B (main): not logged in');
  });

  it('a further account row reads as the main account\'s states', () => {
    expect(accountItem(B)).toEqual({state: 'expired'});
    expect(accountItem({...B, connected: true})).toEqual({state: 'connected'});
    expect(accountItem({...B, hasApiKey: false})).toEqual({state: 'unconfigured'});
    expect(accountItem(B, true)).toEqual({state: 'dev'});
    expect(accountStatus({...B, connected: true})).toMatchObject({connected: true, hasAccessToken: true});
  });
});

describe('T-3663 no value cut with an ellipsis (Option chain, Charts)', () => {
  const read = p => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  it.each(['components/market-insight/InsightScreen.module.css', 'components/chart/LiveChart.module.css', 'components/chart/ContractQuickView.module.css'])('%s', p => {
    expect(read(p)).not.toMatch(/text-overflow:\s*ellipsis/);
  });
});
