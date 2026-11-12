// Owner 10 Nov 2026 ("compare these two pages with the previous version and make sure things are at their respective
// places"; refactor, never redesign). Desk: ideas still to take; a held position is one compact line only when at its
// stop; the case column opens the first Act now idea by itself (the old Desk's default selection); the tour never pops
// up by itself for someone who has seen any tour. Trades: Today = the selected trade's own facts; History = Performance
// and the journal (not under every opened trade). Fixed SIMULATED bodies and a fixed clock; no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

vi.mock('next/navigation', () => ({useRouter: () => ({push() {}}), useSearchParams: () => null}));
const {DeskScreen} = await import('../components/desk/DeskView');
const {defaultRow, deskSections, stopLine} = await import('../components/desk/desk-view-model');
const TOUR = (await import('../lib/desk-logic/desk-tour.js')).default;
const {tradesCards} = await import('../components/trades/TradesPage');
const {PAGE_TABS} = await import('../components/shell/nav.js');

const NOW = Date.parse('2026-11-09T10:40:00+05:30');
const row = (key, band, group, label, status, extra = {}) => ({key, band, group, label, status, numbers: [], why: null, at: null, kind: 'idea', ...extra});
const pos = (id, status) => row(`position:${id}`, status === 'At stop' ? 'act' : 'info', 'position', `NIFTY NOV ${id} PE (SIMULATED)`, status,
  {kind: 'position', href: `/personal-trades?trade=${id}`, numbers: [{name: 'Avg', value: '120.00'}, {name: 'Now', value: '99.00'}]});
const BODY = {view: 'desk', version: 'v1', parts: {}, kpis: [], index: [], rows: [
  pos('25000', 'At stop'),
  row('idea:O1', 'act', 'index_option', 'Buy NIFTY NOV 25300 CE (SIMULATED)', 'Ready', {numbers: [{name: 'Entry', value: '120.50'}]}),
  row('level:NIFTY', 'watch', 'index_level', 'NIFTY', 'Watch', {numbers: [{name: 'Above', value: '25,100'}, {name: 'Below', value: '24,900'}]}),
  pos('26000', 'Open')]};
const client = () => new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}});
const page = body => render(<QueryClientProvider client={client()}><DeskScreen now={NOW} body={body} /></QueryClientProvider>);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

describe('the Desk shows ideas still to take', () => {
  it('a held position is never a row: one line when at its stop, nothing otherwise', () => {
    const keys = deskSections(BODY).flatMap(b => b.rows.map(r => r.key));
    expect(keys).toEqual(['idea:O1', 'level:NIFTY']);
    expect(stopLine(BODY)).toMatchObject({text: 'NIFTY NOV 25000 PE (SIMULATED) at stop', href: '/personal-trades?trade=25000', count: 1});
    const two = {...BODY, rows: [...BODY.rows, pos('24000', 'At stop')]};
    expect(stopLine(two)).toMatchObject({text: '2 positions at stop', link: 'open Trades', href: '/personal-trades?sort=risk'});
    expect(stopLine({rows: [pos('26000', 'Open')]})).toBeNull();
    const t = text(page(two));
    expect(t).toContain('2 positions at stop · open Trades');
    expect(t).not.toContain('Avg 120.00');   // no position card on the Desk
  });
  it('the case column opens the first Act now idea by itself, else the first Watch row, else the empty line', () => {
    expect(defaultRow(deskSections(BODY)).key).toBe('idea:O1');
    expect(defaultRow(deskSections({rows: [BODY.rows[2]]})).key).toBe('level:NIFTY');
    expect(defaultRow(deskSections({rows: []}))).toBeNull();
    const html = page(BODY);
    expect(html).toMatch(/data-testid="desk-case"[^>]*data-key="idea:O1"/);
    expect(html).not.toContain('Select a row');
    expect(page({...BODY, rows: []})).toContain('Select a row');
  });
  it('the tour pops up by itself only for someone who never saw any tour', () => {
    expect(TOUR.decide({seenVersion: 'desk-v2-tour-1', phaseId: 'closed'})).toBe('none');   // the old page's version
    expect(TOUR.decide({seenVersion: TOUR.VERSION, phaseId: 'closed'})).toBe('none');
    expect(TOUR.decide({seenVersion: null, phaseId: 'closed'})).toBe('start');
  });
});

describe('Trades: each thing at its old place', () => {
  const view = {parts: {results: {state: 'ok', performance: {net: 1000}}, kite: {state: 'ok'}}};
  const open = {kind: 'open', row: {id: 'p1', name: 'NIFTY NOV 25000 PE'}};
  const history = {period: 'month', setPeriod() {}, data: null, error: '', at: null, retry() {}};
  it('Today: the selected trade only with its own facts (the check against Kite is the list\'s folded footer)', () => {
    const ids = tradesCards({view, selected: open, now: NOW, history, tab: 'today'}).map(c => c.id);
    expect(ids).toEqual(['trade', 'pullback']);
  });
  it('History: one view at a time, Performance (the default) or the journal, as the old page', () => {
    const perf = tradesCards({view, selected: open, now: NOW, history, tab: 'history'}).map(c => c.id);
    expect(perf).toEqual(['results', 'performance', 'gave-back', 'fix', 'adherence', 'r-buckets', 'calendar', 'day-review', 'charges', 'range']);   // owner 11 Nov: Trades in a range (the old From / To); T-3397 (owner 12 Nov): Kite's charges check on History
    const journal = tradesCards({view, selected: open, now: NOW, history, tab: 'history', historyView: 'journal'}).map(c => c.id);
    expect(journal).toEqual(['notes', 'journal', 'import']);
  });
  it('the header has the History tab again', () => {
    expect(PAGE_TABS.trades.map(t => t.label)).toEqual(['Today', 'History', 'Holdings']);
  });
});
