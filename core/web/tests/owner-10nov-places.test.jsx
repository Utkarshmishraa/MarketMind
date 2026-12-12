// Owner 10 Nov 2026 ("compare these two pages with the previous version and make sure things are at their respective
// places"; refactor, never redesign). Desk: ideas still to take (owner 12 Nov 2026: no held position at all, not even
// one line at its stop: the server sends none); the case column opens the first Act now idea by itself (the old Desk's default selection); the tour never pops
// up by itself for someone who has seen any tour. Trades: Today = the selected trade's own facts; History = Performance
// and the journal (not under every opened trade). Fixed SIMULATED bodies and a fixed clock; no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

vi.mock('next/navigation', () => ({useRouter: () => ({push() {}}), useSearchParams: () => null}));
const {DeskScreen} = await import('../components/desk/DeskView');
const {defaultRow, deskSections} = await import('../components/desk/desk-view-model');
const TOUR = (await import('../lib/desk-logic/desk-tour.js')).default;
const {tradesCards} = await import('../components/trades/TradesPage');
const {PAGE_TABS} = await import('../components/shell/nav.js');

const NOW = Date.parse('2026-11-09T10:40:00+05:30');
const row = (key, band, group, label, status, extra = {}) => ({key, band, group, label, status, numbers: [], why: null, at: null, kind: 'idea', ...extra});
const BODY = {view: 'desk', version: 'v1', parts: {}, kpis: [], index: [], rows: [
  row('idea:O1', 'act', 'index_option', 'Buy NIFTY NOV 25300 CE (SIMULATED)', 'Ready', {numbers: [{name: 'Entry', value: '120.50'}]}),
  row('level:NIFTY', 'watch', 'index_level', 'NIFTY', 'Watch', {numbers: [{name: 'Above', value: '25,100'}, {name: 'Below', value: '24,900'}]})]};
const client = () => new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}});
const page = body => render(<QueryClientProvider client={client()}><DeskScreen now={NOW} body={body} /></QueryClientProvider>);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

describe('the Desk shows ideas still to take', () => {
  it('the Desk draws its ideas only: no open-trade line and no links above the list (owner 12 Nov 2026)', () => {
    const keys = deskSections(BODY).flatMap(b => b.rows.map(r => r.key));
    expect(keys).toEqual(['idea:O1', 'level:NIFTY']);
    const html = page(BODY);
    expect(html).not.toContain('data-testid="desk-stop-line"');
    expect(html).not.toContain('data-testid="desk-links"');
    expect(text(html)).not.toMatch(/at stop|open Trades|Paper trades today|Alert history/);
  });
  it('the case column opens the first Act now idea by itself, else the first Watch row, else the empty line', () => {
    expect(defaultRow(deskSections(BODY)).key).toBe('idea:O1');
    expect(defaultRow(deskSections({rows: [BODY.rows[1]]})).key).toBe('level:NIFTY');
    expect(defaultRow(deskSections({rows: []}))).toBeNull();
    // a choice that holds only Info rows (holding reviews) opens the first of them
    expect(defaultRow(deskSections({rows: [{key: 'review:S', kind: 'review', band: 'info', label: 'SBIN'}]})).key).toBe('review:S');
    const html = page(BODY);
    expect(html).toMatch(/data-testid="desk-case"[^>]*data-key="idea:O1"/);
    expect(html).not.toContain('No idea under this choice right now.');
    // T-4056: an empty choice keeps the case cards in place, each saying so (was one 'Select a row' line)
    expect(page({...BODY, rows: []})).toContain('No idea under this choice right now.');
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
  it('Today: selected position facts lead; whole-book cards stay in one closed fold', () => {
    const cards = tradesCards({view, selected: open, now: NOW, history, tab: 'today'});
    expect(cards.map(c => c.id)).toEqual(['targets', 'trade', 'alerts', 'book-rest']);
    const rest = cards[3].body;
    expect(rest.type).toBe('details');
    expect(rest.props['data-testid']).toBe('book-rest-fold');
    expect(rest.props.open).toBeUndefined();
    const sections = rest.props.children[1];
    // every other position's alert stays reachable in the fold
    expect(sections.map(s => s.props['data-testid'])).toEqual(['book-rest-book-alerts', 'book-rest-portfolio-risk', 'book-rest-scenario', 'book-rest-your-day']);
    expect(cards[2].title).toBe('Alerts for this position');
  });
  it('History: one view at a time, Performance (the default) or the journal, as the old page', () => {
    const perf = tradesCards({view, selected: open, now: NOW, history, tab: 'history'}).map(c => c.id);
    // T-3420 (13 Nov): the system's shadow GTT plan vs your own exits, beside the last 30 days
    // T-3760 (18 Nov): your record per kind of trade, right after the last 30 days
    expect(perf).toEqual(['results', 'record-by-kind', 'ideas-day-review', 'gtt-vs', 'calendar', 'performance','gave-back', 'fix', 'checks', 'day-review', 'charges', 'range', 'notes', 'journal', 'import']);   // owner 12 Dec: day review joins History
  });
  it('the header has the History tab again', () => {
    expect(PAGE_TABS.trades.map(t => t.label)).toEqual(['Open', 'History', 'Book']);
    expect(PAGE_TABS.trades.find(t => t.alias === 'tab=day')).toMatchObject({href: '/trades?tab=history', label: 'History'});
  });
});
