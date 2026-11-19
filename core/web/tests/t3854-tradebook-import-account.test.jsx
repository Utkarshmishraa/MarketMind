// T-3854 (17 Nov 2026, both Kite accounts): a Console tradebook file of Account B was filed under Account A: the import
// card never said whose file it was and the server always used the primary account. Now, with more than one Kite account
// on this machine, the card asks whose trades are in the file (the main book's by default) and sends that account with
// the file; with one account it asks nothing, as before. Fixed SIMULATED account list, a stand-in fetcher; no network.
// Fails on the old code: no account question, and the upload carries no account.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import TradebookImport, {defaultImportAccount} from '../components/trades/TradebookImport.jsx';
import {importTradebook} from '../lib/personal-trades';

const CHOICES = [{id: 'primary', label: 'Account A', letter: 'a', role: 'tracked'}, {id: 'second', label: 'Account B (main)', letter: 'b', role: 'book'}];

describe('T-3854 the Console tradebook import says whose file it is', () => {
  it('asks which account when there are two, the main book picked first', () => {
    const html = renderToStaticMarkup(<TradebookImport choices={CHOICES} />);
    expect(html).toContain('data-testid="import-account"');                  // old: no question
    expect(html).toContain('Whose trades are in this file');
    expect(html).toMatch(/<option value="second" selected="">Account B \(main\)<\/option>/);
    expect(html).toContain('<option value="primary">Account A (tracked)</option>');
    expect(defaultImportAccount(CHOICES)).toBe('second');
  });
  it('asks nothing on a one-account machine', () => {
    expect(renderToStaticMarkup(<TradebookImport choices={CHOICES.slice(1)} />)).not.toContain('data-testid="import-account"');
    expect(renderToStaticMarkup(<TradebookImport />)).not.toContain('data-testid="import-account"');
  });
  it('the upload carries the picked account; none picked sends none (the server files it under the main book)', async () => {
    const seen = [];
    const fetcher = async (url, init) => { seen.push([url, init.method]); return {ok: true, status: 200, json: async () => ({inserted: 2, account: 'second'})}; };
    await importTradebook(new File(['a,b'], 'tb.csv'), fetcher, 'second');
    await importTradebook(new File(['a,b'], 'tb.csv'), fetcher);
    expect(seen[0][0]).toMatch(/\/kite\/tradebook\/import\?account=second$/);   // old: no account on the upload
    expect(seen[1][0]).toMatch(/\/kite\/tradebook\/import$/);
    expect(seen.map(s => s[1])).toEqual(['POST', 'POST']);
  });
});
