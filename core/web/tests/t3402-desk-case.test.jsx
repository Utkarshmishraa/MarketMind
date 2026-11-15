// T-3402 (owner 12 Nov 2026, 20:10): "Desk is showing open trades and all above the act card; clicking a desk card is not
// showing any details of the stock: why it was fired, what levels to watch". Pinned: nothing above the Act now band but
// the read's own state (no "No setups today yet", alert load, My strategy counts, links or open-trade line), and every
// row kind's case draws why it fired (or what fires it), the levels to watch and its chart from the row's served case
// (core/ideas/desk_view_case.py; test_t3402_desk_case.py pins the server side). Old behaviour: the strip was drawn and a
// level, a pick or an approved idea showed one short line; an idea showed no rule, trigger or underlying invalidation.
// Fixed SIMULATED rows, a fixed clock; behaviour only, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DeskCase, DeskScreen} from '../components/desk/DeskView';
import {caseView, screenStrings} from '../components/desk/desk-view-model';

const NOW = Date.parse('2026-11-12T10:40:00+05:30');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const lv = (key, name, value, sub = '') => ({key, name, value, sub});
const row = (key, kind, band, label, status, kase, extra = {}) => ({key, kind, band, group: 'stock_option', label, status,
  numbers: [], why: null, at: null, case: kase, ...extra});

const MINE = row('idea:M1', 'idea', 'act', 'Buy POWERINDIA NOV 28000 PE (SIMULATED)', 'Ready', {
  why: ['Rule: My strategy · DEMA 10/20 cross, 15 min breakdown', 'Trigger: the 15:00 candle close of POWERINDIA'],
  levels: [lv('entry', 'Entry', '1,164.75', 'premium'), lv('stop', 'Stop', '960.90', 'premium'), lv('t1', 'T1', '1,368.60', 'premium'),
    lv('t2', 'T2', '1,470.55', 'premium'), lv('invalidation', 'Invalidation (POWERINDIA)', '28,570.19', 'POWERINDIA above this cancels the setup')],
  chart: {symbol: 'POWERINDIA', contract: 'POWERINDIA26NOV28000PE', exchange: 'NFO', strike: 28000, optionType: 'PE',
    expiry: '2026-11-23', at: '2026-11-12T15:00:00+05:30', entry: 1164.75, stop: 960.9, t1: 1368.6}}, {my_strategy: true});
const STOCK = row('idea:S1', 'idea', 'watch', 'Buy SBIN (SIMULATED)', 'Watch', {
  why: ['Rule: 20-session high 1,077.95 breakout', 'Trigger: entry at 1081.1 on the 13:00 bar (breakout); trigger level 1,079.03'],
  levels: [lv('entry', 'Entry', '1,081.10'), lv('stop', 'Stop', '1,047.25'), lv('t1', 'T1', '1,108.15'), lv('trigger', 'Trigger (SBIN)', '1,079.03')],
  chart: {symbol: 'SBIN', contract: null, at: '2026-11-12T13:00:00+05:30', entry: 1081.1}}, {group: 'stock', why: 'not ready: failed liquidity'});
const LEVEL = row('level:NIFTY', 'level', 'watch', 'NIFTY', 'Waits for Fri 13 Nov open', {
  why: ["A call (CE) alert fires when a NIFTY candle closes above 25,384.80, the last session's high."],
  levels: [lv('ce', 'CE above', '25,384.80', 'last session high'), lv('pe', 'PE below', '25,142.95', 'last session low')],
  chart: {symbol: 'NIFTY'}}, {group: 'index_level', why: 'An option alert fires when a candle closes above the high or below the low.'});
const PICK = row('pick:KALYANKJIL', 'pick', 'watch', 'KALYANKJIL', 'Watch', {
  why: ['Setup: CE, bullish', 'A CE alert fires when a KALYANKJIL candle closes above 717.00.'],
  levels: [lv('level1', 'CE above', '717.00'), lv('now', 'Now', '705.00')], chart: {symbol: 'KALYANKJIL'}}, {group: 'pick', why: 'CE, bullish'});
const WAITING = row('waiting:L1', 'waiting', 'watch', 'HDFCBANK', 'Approved', {
  why: ['You approved this idea; it waits for your buy in Kite before it lapses.'], levels: [lv('entry', 'Entry', '1,700.00')],
  chart: {symbol: 'HDFCBANK'}}, {group: 'other'});

describe('the case of every Desk row kind (T-3402)', () => {
  it('an idea says why it fired and every level, the underlying invalidation included, with its chart at the alert', () => {
    const html = render(<DeskCase row={MINE} now={NOW} />), t = text(html);
    expect(t).toContain('Why it fired');
    expect(t).toContain('Rule: My strategy · DEMA 10/20 cross, 15 min breakdown');
    expect(t).toContain('Trigger: the 15:00 candle close of POWERINDIA');
    expect(t).toContain('Levels to watch');
    for (const s of ['Entry', '1,164.75', 'Stop', '960.90', 'T2', '1,470.55', 'Invalidation (POWERINDIA)', '28,570.19',
      'POWERINDIA above this cancels the setup']) expect(t).toContain(s);
    const href = caseView(MINE).chartHref;
    expect(href).toMatch(/^\/charts\?symbol=POWERINDIA&/);
    expect(href).toContain('contract=POWERINDIA26NOV28000PE');
    expect(href).toContain('stop=960.9');
  });
  it('beside the Take this? summary an idea repeats no entry, stop or T1, and its chart is the case head\'s', () => {
    const view = caseView(MINE, {take: true});
    expect(view.levels.map(l => l.key)).toEqual(['t2', 'invalidation']);
    expect(view.chartHref).toBeNull();
    const t = text(render(<DeskCase row={MINE} now={NOW} take={<p>Take this?</p>} />));
    expect(t).toContain('Rule: My strategy');
    expect(t).toContain('Invalidation (POWERINDIA)');
    expect(t).not.toContain('1,164.75');
  });
  it('a stock setup says its breakout trigger; its case replaces the one status line', () => {
    const t = text(render(<DeskCase row={STOCK} now={NOW} />));
    expect(t).toContain('Trigger: entry at 1081.1 on the 13:00 bar (breakout); trigger level 1,079.03');
    expect(t).toContain('Trigger (SBIN)');
    expect(caseView(STOCK).chartHref).toMatch(/^\/charts\?symbol=SBIN&kind=stock/);
  });
  it('an index level, a pick and an approved idea say what fires them, their levels and a chart of their symbol', () => {
    for (const [r, says, level] of [[LEVEL, 'closes above 25,384.80', 'PE below'], [PICK, 'closes above 717.00', 'CE above'],
      [WAITING, 'waits for your buy in Kite', 'Entry']]) {
      const html = render(<DeskCase row={r} now={NOW} />), t = text(html);
      expect(t).toContain('What fires it');
      expect(t).toContain(says);
      expect(t).toContain(level);
      expect(html).toContain(`href="/charts?symbol=${r.case.chart.symbol}"`);
      expect(html).not.toContain('data-testid="desk-case-why"');   // the case's lines replace the one short line
    }
  });
  it('a row without a served case keeps its numbers and its one line', () => {
    const plain = {...STOCK, case: undefined, numbers: [{name: 'Entry', value: '1,081.10'}]};
    const html = render(<DeskCase row={plain} now={NOW} />);
    expect(caseView(plain)).toBeNull();
    expect(html).toContain('data-testid="desk-case-why"');
    expect(text(html)).toContain('1,081.10');
  });
});

describe('nothing above the Act now band but the read\'s own state (T-3402)', () => {
  const BODY = {view: 'desk', version: 'v1', parts: {ideas: {state: 'ok'}}, kpis: [],
    day: {text: 'No setups today yet.', alert_text: 'Alert load: 0 alerts in the last 10 min (green)',
      my_sides: 'My strategy signals today: 4 long (calls), 2 short (puts)'},
    rows: [MINE, STOCK, LEVEL, PICK]};
  it('draws no day line, alert load, My strategy counts, links or open-trade line on live Ideas', () => {
    const html = render(<QueryClientProvider client={new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}})}>
      <DeskScreen now={NOW} body={BODY} /></QueryClientProvider>);
    const t = text(html);
    for (const s of ['No setups today yet', 'Alert load', 'My strategy signals today', 'Paper trades today', 'Alert history', 'at stop', 'open Trades'])
      expect(t, s).not.toContain(s);
    expect(screenStrings(BODY, NOW).join(' ')).not.toMatch(/Alert load|My strategy signals today/);
    expect(screenStrings(BODY, NOW)).toContain('Rule: My strategy · DEMA 10/20 cross, 15 min breakdown');
  });
});
