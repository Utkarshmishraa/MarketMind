// T-3285 (owner 9 Nov 2026 rebuild audit): the Trades rebuild dropped the Console tradebook import; it is back on the new
// Trades page (the old component moved, not rewritten), posting the CSV to the server's import as before. Fixed SIMULATED
// view, static render. Fails on the old code: no import card, no importTradebook.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';
import {importTradebook} from '../lib/personal-trades.js';

vi.mock('next/navigation', () => ({usePathname: () => '/personal-trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {TradesView} = await import('../components/trades/TradesPage.jsx');

const VIEW = {rev: 'e1', builtAt: '2026-11-06T11:00:00+05:30', parts: {open: {state: 'ok', rows: []}, closed: {state: 'ok', rows: []}}};

describe('T-3285 the Trades page keeps the tradebook import', () => {
  it('draws the import form', () => {
    const html = renderWithQuery(<TradesView tab="history" historyView="journal" view={VIEW} loading={false} error="" now={Date.parse('2026-11-06T11:00:00+05:30')}
      selectedId={null} onSelect={() => {}} onSync={() => {}} syncing={false} syncMsg="" onSetPlan={async () => ({})} />);
    expect(html).toContain('aria-label="Import Zerodha Console tradebook"');
  });
  it('posts the file to the server import, never without a file', async () => {
    const calls = [];
    const fetcher = async (url, init) => { calls.push([url, init?.method]); return new Response(JSON.stringify({imported: 3}), {status: 200, headers: {'content-type': 'application/json'}}); };
    await expect(importTradebook(null, fetcher)).rejects.toThrow('Choose the Console tradebook CSV first');
    const out = await importTradebook(new File(['a,b'], 'tb.csv'), fetcher);
    expect(out.imported).toBe(3);
    expect(calls[0][0]).toMatch(/\/kite\/tradebook\/import$/);
    expect(calls[0][1]).toBe('POST');
  });
});
