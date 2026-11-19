// T-3439 (live 13 Nov 2026 ~07:40, System > Kite and accounts): Account B's card said 'Kite Account B (main) (tracking)'
// while its text said 'Account B (main) (main book)'; owner: B = main book, A = tracked. Now one helper (accountTitle) names
// an account on every card: its served label, plus ' (tracked)' only when it is not the main book. Fails on the old code:
// the Kite card added ' (tracking)' to every further account and the login text added ' (main book)' to the book.
// Fixture rows; no network; behaviour only (no pixels).
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

import {accountTitle} from '../lib/account-choice';

const B = {account: 'second', label: 'Account B (main)', primary: false, role: 'book', connected: true};
const C = {account: 'third', label: 'Account C', primary: false, role: 'tracked', connected: true};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');

describe('T-3439 one account title', () => {
  it('the main book keeps its label; a tracked account says tracked once', () => {
    expect(accountTitle(B)).toBe('Account B (main)');
    expect(accountTitle(C)).toBe('Account C (tracked)');
    expect(accountTitle({account: 'x'})).toBe('x');
  });

  it('the Kite page card and its login text never double the role', async () => {
    const {accountCards} = await import('../components/system/KiteView.jsx');
    const cards = accountCards({onChanged: () => {}, query: {isError: false, data: {multiple: true, accounts: [
      {account: 'primary', label: 'Account A', primary: true, role: 'tracked', connected: true}, B, C]}}});
    expect(cards.map(c => c.title)).toEqual(['Kite Account B (main)', 'Kite Account A (tracked)', 'Kite Account C (tracked)']);
    const html = text(renderToStaticMarkup(<div>{cards.map(c => <article key={c.id}>{c.body}</article>)}</div>));
    expect(html).toContain('Account B (main): logged in');
    expect(html).not.toMatch(/\(main\) \((main book|tracking)\)/);
  });
});
