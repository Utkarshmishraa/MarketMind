// T-3293 (owner 10 Nov 2026, reported twice) and the owner's 11 Nov audit ("the Desk used to show more information").
// Old behaviour: the Desk ignored ?testRun= (Backtest › Test a day "Show on the Desk") and ?review= (the Dashboard's
// "Last session's ideas", the alert rail's history), so it showed the next session's list; and its rows had lost the old
// card's chips and lines, the alert load line, the paper and alert history links, the My strategy filter and the "new
// since your last look" count. Fixed SIMULATED bodies and a fixed clock; behaviour only, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DeskScreen} from '../components/desk/DeskView';
import {dayBanner, deskMode, deskRead, deskSections, myStrategyCount, needsYouCount, newSince, onlyMine, rowChips, rowLines,
  screenStrings} from '../components/desk/desk-view-model';

const NOW = Date.parse('2026-11-11T10:40:00+05:30');
const row = (key, band, label, status, extra = {}) => ({key, band, group: 'stock_option', label, status, numbers: [], why: null, at: null, kind: 'idea', ...extra});
const LIVE = {view: 'desk', version: 'v1', day: {text: null, alert_text: 'Alert load: 12 alerts in the last 15 min (amber)'},
  parts: {ideas: {state: 'ok'}}, kpis: [{key: 'ready', label: 'Ready', value: '1'}],
  rows: [
    row('idea:O9', 'act', 'Buy TATAMOTORS NOV 700 CE (SIMULATED)', 'Ready', {at: '2026-11-11T10:30:00+05:30', my_strategy: true,
      chips: [{text: 'Stock option', tone: 'mute'}, {text: 'Expires in 10 sessions', tone: 'mute'}, {text: 'My strategy', tone: 'info'}],
      lines: ['Risk 1 lot: Rs 1,200 (costs and slippage in) · Ready since 10:16', 'Backtest: 212 past trades, T1 61%']}),
    row('idea:W1', 'watch', 'Buy INFY NOV 1500 CE (SIMULATED)', 'Watch', {at: '2026-11-11T09:30:00+05:30', lines: ['Paper: +0.4 R so far']}),
    row('alert:A1', 'act', 'Stop near · X', 'New', {kind: 'alert'}),
  ]};
const REPLAY = {view: 'desk', mode: 'replay', session: '2026-11-06', label: 'Replay of 2026-11-06 · SIMULATED', live_href: '/orchestrator',
  simulated: true, version: 'r1', day: {text: 'Lane check PASS'}, parts: {replay: {state: 'ok'}},
  kpis: [{key: 'alerted', label: 'Lane alerts', value: '1'}, {key: 'delay_p95', label: 'Delay p95', value: '7.9 s'}],
  rows: [row('lane:0', 'act', 'NIFTY CE level break', 'Alerted', {kind: 'replay', numbers: [{name: 'Delay', value: '3.2 s'}]}),
    row('regime:uptrend', 'info', 'NIFTY uptrend', 'Regime', {kind: 'replay'})]};

const client = () => new QueryClient({defaultOptions: {queries: {retry: false}}});
const page = props => render(<QueryClientProvider client={client()}><DeskScreen now={NOW} {...props} /></QueryClientProvider>);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&#x2F;/g, '/').replace(/\s+/g, ' ');

describe('the Desk of another day (T-3293)', () => {
  it('reads the page address: a Test a day run, a session review, else the live Desk', () => {
    expect(deskMode('?testRun=20261106-ab12')).toEqual({kind: 'replay', run: '20261106-ab12'});
    expect(deskMode('?review=today')).toEqual({kind: 'review', day: 'today'});
    expect(deskMode('?review=2026-11-06')).toEqual({kind: 'review', day: '2026-11-06'});
    expect(deskMode('?review=alerts')).toEqual({kind: 'review', day: 'alerts'});
    expect(deskMode('?testRun=../x')).toEqual({kind: 'live'});
    expect(deskMode('?focus=latest')).toEqual({kind: 'live'});
    expect(deskMode('')).toEqual({kind: 'live'});
  });
  it('asks the one prepared read for that day, under its own cache key; the live read keeps its own', () => {
    expect(deskRead({kind: 'replay', run: 'R1'})).toEqual({path: '/api/ideas/desk/view?testRun=R1', key: ['desk-view', 'run', 'R1'], pollMs: 0});
    expect(deskRead({kind: 'review', day: '2026-11-06'}).path).toBe('/api/ideas/desk/view?review=2026-11-06');
    expect(deskRead({kind: 'live'})).toEqual({path: '/api/ideas/desk/view', key: ['desk-view'], pollMs: 15_000});
  });
  it('labels a replay SIMULATED with a link back to the live Desk, and shows the run\'s rows and timings', () => {
    expect(dayBanner(REPLAY, {kind: 'replay', run: 'R1'})).toEqual({text: 'Replay of 2026-11-06 · SIMULATED', href: '/orchestrator',
      link: 'Back to the live Desk', simulated: true});
    expect(dayBanner(LIVE, {kind: 'live'})).toBeNull();
    const html = page({body: REPLAY, mode: {kind: 'replay', run: 'R1'}});
    const t = text(html);
    expect(html).toContain('data-testid="desk-day-banner"');
    expect(html).toContain('data-mode="replay"');
    expect(t).toContain('Replay of 2026-11-06 · SIMULATED');
    expect(t).toContain('Back to the live Desk');
    expect(t).toContain('Lane alerts 1');
    expect(t).toContain('Delay p95 7.9 s');
    expect(t).toContain('NIFTY CE level break');
    expect(html).not.toContain('data-testid="desk-links"');   // the live Desk's links are not a replay's
    expect(html).not.toContain('data-testid="idea-case"');
  });
});

describe('the old Desk card facts and lines, restored (owner 11 Nov 2026)', () => {
  it('draws each row\'s served chips and short lines', () => {
    const html = page({body: LIVE, mode: {kind: 'live'}});
    const t = text(html);
    expect(rowChips(LIVE.rows[0]).map(c => c.text)).toEqual(['Stock option', 'Expires in 10 sessions', 'My strategy']);
    expect(rowLines(LIVE.rows[1])).toEqual(['Paper: +0.4 R so far']);
    expect(html).toContain('data-testid="desk-row-chips"');
    expect(t).toContain('Expires in 10 sessions');
    expect(t).toContain('Risk 1 lot: Rs 1,200 (costs and slippage in) · Ready since 10:16');
    expect(t).toContain('Paper: +0.4 R so far');
  });
  it('shows the alert load, the paper trades and alert history links, and the My strategy filter', () => {
    const html = page({body: LIVE, mode: {kind: 'live'}});
    const t = text(html);
    expect(t).toContain('Alert load: 12 alerts in the last 15 min (amber)');
    expect(html).toContain('href="/paper-ledger"');
    expect(html).toContain('href="/orchestrator?review=alerts"');
    expect(t).toContain('My strategy only (1)');
    const all = deskSections(LIVE);
    expect(myStrategyCount(all)).toBe(1);
    expect(onlyMine(all).map(s => s.rows.map(r => r.key))).toEqual([['idea:O9'], [], []]);
  });
  it('counts what is new since the last look and what needs you for the tab title', () => {
    const since = Date.parse('2026-11-11T10:00:00+05:30');
    expect(newSince(LIVE.rows, since)).toBe('1 new');
    expect(newSince(LIVE.rows, null)).toBe('');
    expect(needsYouCount(LIVE)).toBe(1);
  });
  it('draws no ticket number or internal code', () => {
    expect(screenStrings(LIVE, NOW).filter(s => /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/.test(s))).toEqual([]);
    expect(screenStrings(REPLAY, NOW)).toContain('Replay of 2026-11-06 · SIMULATED');
  });
});
