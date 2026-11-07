// @vitest-environment node
// Owner mandate Part 9 (4 Nov 2026), behaviour tests on SIMULATED fixtures with a fixed clock (no pixels):
//  1. the Desk has no "Your watchlist" (outside calls) section; 2. Review, Watching and Live | TEST data are one
//  right-aligned group at the top of the Desk list, above its first row; 3. TEST data opens a run at its first row and an
//  empty instant says why, and the live ideas never mix into the TEST lanes; 4. an alert opens Charts on its contract,
//  timeframe, day and time (centred, marked), one link everywhere; 5./6. one left-menu component and one width token
//  (the Desk list = the Charts rail). Each "old code" note says how the test fails on the code before Part 9.
import {createRequire} from 'node:module';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {beforeAll, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup, renderToString} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {installMiniDom} from './support/mini-dom.js';
import {LAYOUT} from '../lib/ui-layout.js';
import {alertBarTime, alertChartHref, alertWindow, linkTimeframe, parseAlertChartLink} from '../lib/alert-chart-link.js';
import {alertMarker, replayNote} from '../components/chart/display.js';
import {SideHead, SideNav, sideActive} from '../components/ui/SideNav.tsx';
import {TEST_MODE_PATH} from '../lib/test-mode.js';

vi.mock('../lib/get-json.js', () => ({getJson: () => new Promise(() => {})}));

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const R = require('../lib/desk-logic/desk-review.js');
const HERE = path.dirname(fileURLToPath(import.meta.url));
const read = rel => readFileSync(path.join(HERE, '..', rel), 'utf8');
const NOW = Date.parse('2026-11-04T06:00:00Z');   // 11:30 IST

async function renderDesk(testMode) {
  vi.spyOn(Date, 'now').mockReturnValue(NOW);
  installMiniDom();
  vi.spyOn(console, 'error').mockImplementation(() => {});
  Object.assign(globalThis, {innerWidth: 1366, innerHeight: 768,
    location: {search: '', pathname: '/orchestrator', hostname: '127.0.0.1', origin: 'http://127.0.0.1:4000', href: 'http://127.0.0.1:4000/orchestrator'}});
  const {default: DeskApp} = await import('../components/desk/DeskApp.jsx');
  const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  if (testMode) client.setQueryData(['orchestrator', TEST_MODE_PATH], testMode);
  const html = renderToString(<QueryClientProvider client={client}><DeskApp /></QueryClientProvider>);
  client.clear();
  return html;
}

describe('Part 9 · the Desk list', () => {
  // the Desk's module tree loads here, not inside a test's 5 s: under the gate's load the first import alone took longer
  beforeAll(async () => {
    installMiniDom();
    await import('../components/desk/DeskApp.jsx');
  }, 60_000);

  it('has no "Your watchlist" (outside calls) section; Review, Watching and TEST data sit right-aligned above the first row', async () => {
    const html = await renderDesk({enabled: true, available: true, active: true, reason: 'ENABLED', label: 'TEST / HISTORICAL REPLAY'});
    expect(html).not.toMatch(/Your watchlist|outside-add|data-testid="desk-outside/);   // old code: the section sat above the Desk
    const list = html.slice(html.indexOf('aria-label="Desk list"'));
    const controls = list.slice(list.indexOf('data-testid="side-controls"'));
    expect(list.indexOf('data-testid="side-controls"')).toBeGreaterThan(-1);   // old code: the buttons were over the case column
    expect(list.indexOf('data-testid="side-controls"')).toBeLessThan(list.indexOf('data-testid="desk-asset-section"'));
    const order = ['desk-review-open', 'desk-watching-open', 'desk-test-switch'].map(id => controls.indexOf(`data-testid="${id}"`));
    expect(order.every(i => i > -1)).toBe(true);
    expect(order).toEqual([...order].sort((a, b) => a - b));
    const bar = html.slice(html.indexOf('data-testid="desk-switch"'), html.indexOf('data-testid="desk-switch"') + 600);
    expect(bar).not.toMatch(/desk-review-open|desk-watching-open|desk-test-switch/);
    expect(html).not.toContain('data-testid="desk-listgrip"');   // the width is the shared token, not a drag
    expect(read('lib/ui-core/ui.css')).toMatch(/\.ui-side-controls \{[^}]*flex-wrap: wrap;[^}]*justify-content: flex-end/);
  });
});

describe('Part 9 · one left menu, one width', () => {
  it('the width is one token per window size, used by the page template and the Charts rail, never a page copy', () => {
    const tokens = read('app/ui-tokens.css');
    for (const w of ['1366', '1600', '1920']) expect(tokens).toContain(`--side-w: ${LAYOUT.bp[w].side}px;`);
    expect(tokens).toContain(`--side-col: min(var(--side-w), ${LAYOUT.sideMaxPct}%);`);
    expect(tokens).not.toMatch(/--list-w|--picker-w/);   // old code: a 400-480 px list and a 260-300 px picker
    expect(read('lib/ui-core/ui.css')).toMatch(/\.ui-content\[data-list\] \{ grid-template-columns: var\(--side-col\) minmax\(0, 1fr\); \}/);
    expect(read('lib/ui-core/ui.css')).not.toMatch(/data-ui-page="Desk"/);   // old code: a Desk-only column rule
    expect(read('components/chart/LiveChart.module.css')).toMatch(/\.grid \{ display: grid; grid-template-columns: var\(--side-col\)/);
    expect(read('components/desk/Desk.module.css')).not.toMatch(/listw|--list-w/);
  });

  it('SideNav: the controls first, a section head with its title and count, folded with the summary, the active row marked', () => {
    const html = renderToStaticMarkup(<SideNav label="Trades list" testid="x" controls={<button type="button">Review</button>}>
      <SideHead open onToggle={() => {}} title="Open" count={2} />
      <SideHead open={false} onToggle={() => {}} title="Closed today" count={3} newest={NOW} />
      <button type="button" className="ui-side-item" {...sideActive(true)}>row</button>
    </SideNav>);
    expect(html).toMatch(/^<nav class="ui-side" aria-label="Trades list" data-testid="x"><div class="ui-side-controls" role="group"/);
    expect(html).toMatch(/aria-expanded="true"[^>]*><span class="ui-fold-mark"[^>]*><\/span><span class="ui-side-title" title="Open">Open<\/span><span class="ui-side-count" data-field="count">2<\/span>/);
    expect(html).toMatch(/aria-expanded="false"[\s\S]*Closed today<\/span><span class="ui-fold-sum"[^>]*>3/);   // folded: the summary says the count once
    expect(html).toContain('aria-current="true" data-active="true"');
    expect(sideActive(false, 'selected')).toEqual({'aria-selected': false, 'data-active': undefined});
  });
});

describe('Part 9 · TEST data', () => {
  const run = {id: 'r1', session: '2026-10-30', window: {start: '2026-10-30T09:15:00+05:30', end: '2026-10-30T15:30:00+05:30'}};
  const steps = R.testDaySteps(run.window);
  it('a run opens at its first row, not at the window start; an empty minute says why with the run day', () => {
    const body = {items: [], rows_total: 4, first_at: '2026-10-30T04:22:30+00:00', session: run.session};
    // old code: no first step (the slider stayed at 09:15 with an empty queue and "No TEST rows in this run at this time.")
    expect(new Date(R.testDayFirstStep(body, steps)).toISOString()).toBe('2026-10-30T04:23:00.000Z');   // 09:53 IST, the minute after the row
    expect(R.testDayEmpty(body, run, steps[0])).toMatch(/^TEST DATA · HISTORICAL REPLAY · no idea yet at 09:15 IST in the run of .*its first came at 09:52 IST/);
    expect(R.testDayEmpty({...body, rows_total: 0, first_at: null}, run, steps[0])).toMatch(/recorded no idea/);
    expect(R.testDayEmpty(body, run, Date.parse('2026-10-30T15:00:00+05:30'))).toMatch(/already decided, lapsed or ended/);
    expect(R.testDayEmpty({...body, items: [{event_id: 'x'}]}, run, steps[0])).toBe('');
    expect(R.testDayFirstStep({items: [], rows_total: 0, first_at: null}, steps)).toBeNull();
  });

  it('with TEST on, the lanes hold only the run rows (live waiting and ended ideas stay off) and the empty line says why', () => {
    const live = {session: {mode: 'LIVE', calendar_verified: true}, limits: {},
      monitor: {config: {}, active: [], alerts: [], waiting: [{idea_id: 'LIVE1', symbol: 'LIVECO', status: 'WAITING', created_at: '2026-11-04T04:00:00Z'}],
        closed_today: {}, queue: {items: [], blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}},
      testQueue: {items: [], watch: [], blocked: [], held: [], day: null, today: false}};
    const off = M.buildDesk(live, {now: NOW});
    expect(off.rows.some(r => r.kind === 'waiting')).toBe(true);
    const on = M.buildDesk(live, {now: NOW, test: true, testEmpty: 'TEST DATA (SIMULATED) · no idea yet at 09:15 IST'});
    expect(on.rows.some(r => r.kind === 'waiting')).toBe(false);   // old code: the live waiting idea sat in the TEST lanes
    expect(on.lanes.find(l => l.id === 'watch').empty).toBe('TEST DATA (SIMULATED) · no idea yet at 09:15 IST');
  });
});

describe('Part 9 · an alert opens its chart (one link)', () => {
  it('keeps symbol, contract, strike, type, expiry, timeframe, day and time; the reader gives them back', () => {
    const href = alertChartHref({symbol: 'NIFTY', contract: 'NIFTY26N1025200CE', strike: 25200, optionType: 'ce', expiry: '2026-11-10',
      timeframe: '15m', at: '2026-11-04T10:20:00+05:30', what: 'activated', entry: 120, stop: 100, t1: 150});
    const link = parseAlertChartLink(new URL(href, 'http://x').search);
    expect(link).toMatchObject({symbol: 'NIFTY', kind: 'index', contract: 'NIFTY26N1025200CE', exchange: 'NFO', strike: 25200, optionType: 'CE',
      expiry: '2026-11-10', timeframe: '15minute', date: '2026-11-04', at: Date.parse('2026-11-04T04:50:00Z') / 1000, what: 'activated',
      chartSymbol: 'NIFTY26N1025200CE', entry: 120, stop: 100, t1: 150});
    expect(new URL(alertChartHref({symbol: 'SENSEX', contract: 'SENSEX26N0682000PE', at: '2026-11-04T10:20:00+05:30'}), 'http://x').searchParams.get('exchange')).toBe('BFO');
    expect(alertChartHref({symbol: 'RELIANCE', at: 'not a time'})).toBeNull();
    expect([linkTimeframe('5'), linkTimeframe('1h'), linkTimeframe('weird')]).toEqual(['5minute', '60minute', null]);
    expect(replayNote(link)).toMatch(/^HISTORICAL REPLAY · NIFTY26N1025200CE \(strike 25200 CE, expiry 2026-11-10\) on NIFTY activated at .* IST/);
  });

  it('the chart centres the alert time and marks the candle that holds it', () => {
    const at = Date.parse('2026-11-04T04:52:00Z') / 1000;
    const bars = [0, 1, 2, 3].map(i => ({time: Date.parse('2026-11-04T04:45:00Z') / 1000 + i * 300}));
    expect(alertWindow(at, '5minute')).toEqual({from: at - 30 * 300, to: at + 30 * 300});   // old code: 2 h before, 3 h after
    expect(alertBarTime(bars, at)).toBe(bars[1].time);
    expect(alertMarker({at, what: 'activated'}, bars)).toMatchObject({time: bars[1].time, shape: 'arrowDown', text: 'ACTIVATED 10:22'});
    expect(alertMarker({at: bars[0].time - 60, what: 'x'}, bars)).toBeNull();
  });

  it('the Desk case, Review › Alert history and Review › Today all link Charts (old code: no Desk or history link; Today went to Price vs OI)', async () => {
    const {caseChartHref} = await import('../components/desk/DeskCase.jsx');
    const row = {kind: 'idea', key: 'q:E1', symbol: 'NIFTY26N1025200CE', exchange: 'NFO', idea: {timeframe: '5minute'},
      src: {event_id: 'E1', event_at: '2026-11-04T10:20:00+05:30', payload: {symbol: 'NIFTY', event_type: 'ACTIVATED',
        contract: {tradingsymbol: 'NIFTY26N1025200CE', strike: 25200, option_type: 'CE', expiry: '2026-11-10', exchange: 'NFO', underlying: 'NIFTY'},
        detail: {stop: 100, targets: [150]}, price: 120}}};
    const q = new URL(caseChartHref(row), 'http://x').searchParams;
    expect([q.get('symbol'), q.get('contract'), q.get('strike'), q.get('type'), q.get('expiry'), q.get('tf'), q.get('at')])
      .toEqual(['NIFTY', 'NIFTY26N1025200CE', '25200', 'CE', '2026-11-10', '5minute', '2026-11-04T04:50:00.000Z']);
    const hist = R.alertsView({items: [{event_at: '2026-11-04T10:20:00+05:30', tier: 'action', event_type: 'ACTIVATED', symbol: 'NIFTY', tradingsymbol: 'NIFTY26N1025200CE'}]}, null);
    const table = hist.blocks[0];
    expect(table.headers.at(-1)).toBe('Chart');
    expect(table.rows[0].at(-1).href).toMatch(/^\/chart\?symbol=NIFTY&kind=index&contract=NIFTY26N1025200CE/);
    expect(R.momentHref({symbol: 'NIFTY', tradingsymbol: 'NIFTY26N1025200CE', strike: 25200, option_type: 'CE', entry_at: '2026-11-04T10:20:00+05:30'})).toMatch(/^\/chart\?/);
  });
});
