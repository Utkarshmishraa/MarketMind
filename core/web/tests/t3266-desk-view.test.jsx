// T-3266 (owner 8 Nov 2026, Desk rebuild): the Desk is ONE prepared read (GET /api/ideas/desk/view, built by
// core/ideas/desk_view.py) drawn by a small page of its own; the left menu of the Desk, Trades and Charts is one shared
// section component. Old behaviour: ~18 reads on load, every row worked out in the browser by lib/desk-logic, three copies
// of the menu section. Fixed SIMULATED bodies, a fixed clock; no pixels, no screenshots.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DeskScreen} from '../components/desk/DeskView';
import SideSection from '../components/ui/SideSection';
import {ageText, deskSections, focusRow, indexLine, kpiLine, numbersLine, partLines, screenStrings} from '../components/desk/desk-view-model';
import {stripPrivate} from '../lib/owner-private.mjs';

const ROOT = path.resolve(__dirname, '..');
const NOW = Date.parse('2026-11-09T10:40:00+05:30');
const row = (key, band, group, label, status, extra = {}) => ({key, band, group, label, status, numbers: [], why: null, at: null, kind: 'idea', ...extra});
const BODY = {view: 'desk', version: 'v1', built_at: '2026-11-09T05:10:00Z', build_ms: 0.4,
  day: {text: '2 setups today, 1 ready.', alert_load: 'green'},
  parts: {ideas: {state: 'ok'}, positions: {state: 'error', reason: 'Tracker did not answer'}, alerts: {state: 'ok'}, index: {state: 'ok'}},
  kpis: [{key: 'ready', label: 'Ready', value: '2'}, {key: 'alerts', label: 'Alerts today', value: '51'},
    {key: 'not_alerted', label: 'Not alerted', value: '2'}, {key: 'positions', label: 'Open positions', value: '1', source: 'PERSONAL'},
    {key: 'risk', label: 'Open risk', value: '₹3,075', source: 'PERSONAL'}, {key: 'nifty', label: 'NIFTY day', value: 'down -0.18%'}],
  index: [{key: 'NIFTY', label: 'NIFTY 50', value: '24,986.40 · -43.95 (-0.18%) · down · close 8 Nov 15:53', direction: 'down'},
    {key: 'BANKNIFTY', label: 'BANK NIFTY', value: '58,850.65 · -235.35 (-0.40%) · down · close 8 Nov 15:53', direction: 'down'}],
  rows: [
    row('idea:O1', 'act', 'index_option', 'Buy NIFTY NOV 25300 CE (SIMULATED)', 'Ready', {at: '2026-11-09T10:35:00+05:30',
      numbers: [{name: 'Entry', value: '120.50'}, {name: 'Stop', value: '101.25'}, {name: 'T1', value: '140.00'},
        {name: 'OI', value: '1,520 lots'}, {name: 'Spread', value: '0.8%'}], why: 'Proven family · all checks pass'}),
    row('idea:O2', 'act', 'stock_option', 'Buy TATAMOTORS NOV 700 CE (SIMULATED)', 'Ready', {at: '2026-11-09T10:15:00+05:30'}),
    row('position:P1', 'act', 'position', 'NIFTY NOV 25000 PE (SIMULATED)', 'At stop', {kind: 'position', href: '/personal-trades', source: 'PERSONAL',
      numbers: [{name: 'Now', value: '99.00'}, {name: 'Stop', value: '100.00'}], why: 'Price 99.00 is through the stop 100.00.'}),
    row('idea:W1', 'watch', 'stock_option', 'Buy INFY NOV 1500 CE (SIMULATED)', 'Watch', {why: 'held backtest: waiting for the backtest'}),
    row('idea:H1', 'info', 'stock_option', 'Buy SBIN NOV 800 CE (SIMULATED)', 'Held'),
  ]};

const client = () => new QueryClient({defaultOptions: {queries: {retry: false}}});
const page = props => render(<QueryClientProvider client={client()}><DeskScreen now={NOW} {...props} /></QueryClientProvider>);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/;

describe('the Desk view model', () => {
  it('keeps the served ranking in three bands: act now, watch, info', () => {
    const s = deskSections(BODY);
    expect(s.map(b => [b.id, b.title, b.rows.map(r => r.key)])).toEqual([
      ['act', 'Act now', ['idea:O1', 'idea:O2', 'position:P1']], ['watch', 'Watch', ['idea:W1']], ['info', 'Info', ['idea:H1']]]);
    expect(deskSections(null).every(b => b.rows.length === 0)).toBe(true);
  });
  it('says which part could not be read, with its reason, never an empty list', () => {
    expect(partLines(BODY)).toEqual([{key: 'positions', text: 'Your positions could not be read: Tracker did not answer'}]);
    expect(partLines({parts: {positions: null}})).toEqual([]);   // a viewer's stripped read says nothing about positions
  });
  it('works out ages on the page clock and puts them after the numbers', () => {
    expect(ageText('2026-11-09T10:35:00+05:30', NOW)).toBe('5 min');
    expect(ageText('2026-11-09T08:10:00+05:30', NOW)).toBe('2 h');
    expect(ageText('2026-11-09T10:39:40+05:30', NOW)).toBe('1 min');   // the app's one coarse age: never seconds
    expect(ageText(null, NOW)).toBeNull();
    expect(numbersLine(BODY.rows[0], NOW)).toBe('Entry 120.50 · Stop 101.25 · T1 140.00 · OI 1,520 lots · Spread 0.8% · 5 min');
  });
  it('opens the row the alert button names, else the first act-now row', () => {
    expect(focusRow(BODY, 'P1').key).toBe('position:P1');
    expect(focusRow(BODY, 'latest').key).toBe('idea:O1');
    expect(focusRow(BODY, 'nope')).toBeNull();
  });
});

describe('the Desk page', () => {
  it('draws each row as label + numbers + one status word, act now first, the reason only behind ?', () => {
    const html = page({body: BODY});
    const t = text(html);
    expect(t.indexOf('Buy NIFTY NOV 25300 CE')).toBeLessThan(t.indexOf('Buy TATAMOTORS'));
    expect(t.indexOf('Buy TATAMOTORS')).toBeLessThan(t.indexOf('NIFTY NOV 25000 PE'));
    expect(t.indexOf('NIFTY NOV 25000 PE')).toBeLessThan(t.indexOf('Buy INFY'));
    expect([...html.matchAll(/data-testid="desk-row-status"[^>]*>([^<]*)</g)].map(m => m[1]))
      .toEqual(['Ready', 'Ready', 'At stop', 'Watch']);   // info is folded at first
    expect(t).toContain('Entry 120.50 · Stop 101.25 · T1 140.00 · OI 1,520 lots · Spread 0.8% · 5 min');
    expect(html).toContain('aria-label="Why: Buy NIFTY NOV 25300 CE (SIMULATED)"');
    expect(t).not.toContain('Proven family');   // behind the ? until asked
    expect(t).toContain('Your positions could not be read: Tracker did not answer');
    expect(t).toContain('2 setups today, 1 ready.');
  });
  it('round 2: one KPI line and one index line at the top, numbers only, as served', () => {
    const t = text(page({body: BODY}));
    expect(t).toContain('Ready 2 · Alerts today 51 · Not alerted 2 · Open positions 1 · Open risk ₹3,075 · NIFTY day down -0.18%');
    expect(t).toContain('NIFTY 50 24,986.40 · -43.95 (-0.18%) · down · close 8 Nov 15:53 | BANK NIFTY 58,850.65');
    expect(kpiLine(BODY).map(k => k.key)).toEqual(['ready', 'alerts', 'not_alerted', 'positions', 'risk', 'nifty']);
    // a viewer's stripped read (lib/owner-private.mjs drops PERSONAL rows) keeps the rest of the line
    const viewer = stripPrivate(BODY);
    expect(viewer.kpis.map(k => k.key)).toEqual(['ready', 'alerts', 'not_alerted', 'nifty']);
    expect(viewer.rows.map(r => r.key)).not.toContain('position:P1');
    expect(text(page({body: viewer}))).toContain('Ready 2 · Alerts today 51 · Not alerted 2 · NIFTY day down -0.18%');
    expect(indexLine({index: null})).toEqual([]);
  });
  it('says it is reading, or that the Desk could not be read with Retry, never an empty Desk', () => {
    expect(text(page({body: null}))).toContain('Reading the Desk…');
    const failed = text(page({body: null, error: 'HTTP 502', onRetry: () => {}}));
    expect(failed).toContain('Could not read the Desk');
    expect(failed).toContain('Retry');
    expect(failed).not.toContain('502');
    expect(text(page({body: BODY, error: 'HTTP 502', updatedAt: NOW}))).toContain('Could not read the Desk just now; these rows are the last view read.');
  });
  it('shows no ticket number or internal code anywhere on screen', () => {
    const t = text(page({body: BODY}));
    expect(t.match(CODE)).toBeNull();
    for (const s of screenStrings(BODY, NOW)) expect(s, s).not.toMatch(CODE);
  });
});

// the page's own files: no import of the shared desk brain, small files
const DESK_FILES = ['app/orchestrator/page.jsx', 'components/desk/DeskView.jsx', 'components/desk/DeskRows.jsx',
  'components/desk/desk-view-model.js', 'components/desk/DeskView.module.css'];
describe('the Desk page code', () => {
  it('never imports lib/desk-logic and stays small', () => {
    let total = 0;
    for (const f of DESK_FILES) {
      const src = fs.readFileSync(path.join(ROOT, f), 'utf8');
      expect(src, f).not.toMatch(/(?:from|require\(|import\()\s*['"][^'"]*(?:desk-logic|desk-core|desk-reads|DeskLive)/);
      const lines = src.split('\n').length;
      expect(lines, f).toBeLessThan(400);
      total += lines;
    }
    expect(total).toBeLessThan(1000);
  });
  it('the old Desk is deleted, not kept beside the new one', () => {
    for (const f of ['DeskApp.jsx', 'DeskList.jsx', 'DeskCase.jsx', 'useDeskReads.js', 'deskCards.jsx', 'desk-kpis.js'])
      expect(fs.existsSync(path.join(ROOT, 'components/desk', f)), f).toBe(false);
  });
});

describe('the one left-menu section shared by the Desk, Trades and Charts', () => {
  it('is the section every one of the three pages draws (no page keeps its own copy)', () => {
    for (const f of ['components/desk/DeskRows.jsx', 'components/personal/PersonalTrades.jsx', 'components/chart/LiveChartView.jsx']) {
      const src = fs.readFileSync(path.join(ROOT, f), 'utf8');
      expect(src, f).toMatch(/import SideSection from '@\/components\/ui\/SideSection'/);
      expect(src, f).toMatch(/<SideSection\b/);
      expect(src, f).not.toMatch(/<SideHead\b/);
    }
  });
  it('draws its head and, open, its rows; folded, only the head with its count', () => {
    const open = render(<SideSection title="Act now" open onToggle={() => {}} count={2} testid="s" rowsId="s-rows"><p>row</p></SideSection>);
    expect(open).toContain('role="group"');
    expect(open).toContain('aria-label="Act now"');
    expect(open).toContain('<div id="s-rows"><p>row</p></div>');
    expect(open).not.toContain('data-folded');
    const folded = render(<SideSection title="Info" open={false} onToggle={() => {}} count={3} testid="s"><p>row</p></SideSection>);
    expect(folded).toContain('data-folded="true"');
    expect(folded).not.toContain('<p>row</p>');
    const section = render(<SideSection as="section" title="My trades" open onToggle={() => {}} data-rail="x"><p>row</p></SideSection>);
    expect(section).toMatch(/^<section[^>]*data-rail="x"/);
    expect(section).not.toContain('role="group"');
  });
});
