// T-3268 (owner 8 Nov: "more information, less text"): the Dashboard, News, Options, Portfolio and Paper ledger pages and
// the shell, settings and page help they show say label + numbers + one status word; an explanation sits behind a ? in
// one short line. Guard: (1) no on-screen sentence of SCREEN_LIMIT (100) characters or more and no ticket number in
// their source strings (comments are not on screen); (2) no ticket number, ALL_CAPS code or file name in what they
// render (codesOnScreen, the System pages' check). Fails on the old code: 134 such sentences (Options 40, CardGuide 29,
// shell 16, Dashboard 13, settings 12, News 9, Paper ledger 8, Portfolio 7) and "(broker_rules.yaml)", "EXPIRY DAY",
// "NO CALENDAR", "STALE once ..." on screen. SIMULATED fixture reads, fixed clock.
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderWithQuery as render} from './support/render-query';
import {longSentences, readSource, sourceFiles, ticketNumbers} from './support/screen-text';
import {codesOnScreen} from './support/system-view';
import {EmptySessionContext} from '../components/ui/EmptyState';
import {OptionsPrint, SCREEN_DATA, FIXTURE_RENDERERS} from './market-insight-screen-fixtures';
import * as F from './market-insight-fixtures';
import {DashboardPrint} from './dashboard-print.jsx';
import {buildView} from '../components/dashboard/Dashboard.jsx';
import {configContext} from './support/config-context.js';
import {newsKpis} from '../components/ai/news/news-screens';
import {toCard} from '../components/ai/news/NewsBoard';
import {holdingsKpis} from '../components/portfolio/holdings-template.jsx';
import {PageAbout} from '../components/CardGuide.jsx';
import {phaseWhy, quoteWhy, TOUR, WHY} from '../components/shell/teaching.js';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PAGES = {
  Options: ['components/market-insight'], Dashboard: ['components/dashboard'], News: ['components/ai/news'],
  Portfolio: ['components/portfolio'], 'Paper ledger': ['components/paper-ledger'], shell: ['components/shell'],
  settings: ['components/settings'], 'page help': ['components/CardGuide.jsx', 'lib/card-guide.js'],
};
const noop = () => {};
const R = node => render(<EmptySessionContext.Provider value={{mode: 'CLOSED', trading_day: false, as_of: '2026-10-31T11:00:00+05:30'}}>{node}</EmptySessionContext.Provider>);

describe('T-3268 short on-screen text', () => {
  for (const [page, entries] of Object.entries(PAGES)) {
    it(`${page}: no on-screen sentence of 100+ characters and no ticket number in its strings`, () => {
      const found = sourceFiles(WEB, entries).flatMap(file => {
        const src = readSource(file);
        const where = path.relative(WEB, file);
        return [...longSentences(src).map(t => `${where}: [${t.length}] ${t}`), ...ticketNumbers(src).map(t => `${where}: ${t}`)];
      });
      expect(found).toEqual([]);
    });
  }

  it('the helper finds what it guards: a long sentence, a ticket number, never a comment or a code line', () => {
    const src = [
      "// a comment that is far longer than one hundred characters, written as a sentence, is never on the screen at all",
      "const a = 'This sentence is on the screen and it is far longer than one hundred characters, so the guard must name it.';",
      "const b = `Short ${value} line`; const c = 'see T-1234';",
    ].join('\n');
    expect(longSentences(src)).toHaveLength(1);
    expect(ticketNumbers(src)).toEqual(['T-1234']);
  });

  it('Options renders no ticket number, ALL_CAPS code or file name', () => {
    const html = R(<OptionsPrint symbol="NIFTY" symbols={['NIFTY']} pair="NIFTY_BANKNIFTY" q="q2" strike={null} now={F.NOW}
      actions={new Proxy({}, {get: () => noop})} renderers={FIXTURE_RENDERERS} data={SCREEN_DATA} />);
    expect(html).toContain('data-card=');
    expect(codesOnScreen(html)).toEqual([]);
  });

  it('Dashboard renders no ticket number, ALL_CAPS code or file name', () => {
    const {schedule, calendar, staleSeconds} = configContext();
    const NOW = Date.parse('2026-10-08T11:42:09+05:30');
    const TS = '2026-10-08T11:42:07+05:30';
    const row = (symbol, extra) => ({symbol, name: symbol, last: 25184.3, change: 104.7, percent_change: 0.42, open: 25090, high: 25201, low: 25061, previous_close: 25079.6, timestamp: TS, ...extra});
    const universe = {name: 'NIFTY 50', status: 'OK', error: '', items: [{symbol: 'BEL', sector: 'Capital Goods', currentPrice: 100, dayChangePct: 2.05, quoteStatus: 'VALID', quoteTimestamp: TS}]};
    const ui = {selected: 'NSE:NIFTY 50', heatMode: 'sector', moversBasis: 'prev', moversSide: 'up', learn: true, why: '', tour: 0, glossary: false, phoneTab: 'idx', research: ''};
    const set = Object.fromEntries(Object.keys(ui).map(k => [k, noop]));
    const view = buildView({config: {schedule, calendar, staleSeconds, rules: {}}, now: NOW, ui, universe, catalogue: {rows: []},
      insight: {error: '', data: {indices: [row('NIFTY'), row('BANKNIFTY')], vix: {current: 13.1, percent_change: -2.1}, breadth: {advances: 31, declines: 18}}},
      monitor: {data: {as_of: TS, counts: {}, queue: {items: []}, alerts: [], active: []}, error: ''}, acks: {data: {acks: []}, error: ''},
      riskDay: {data: {}, error: ''}, plan: {data: null, error: ''}, today: {data: {checks: []}}});
    const html = R(<DashboardPrint view={view} ui={ui} set={set} universe={universe} now={NOW} />);
    expect(html).toContain('data-kpi="gap"');
    expect(codesOnScreen(html)).toEqual([]);
  });

  it('News, Portfolio, the page help and the shell texts render no code or file name', () => {
    const NOW = Date.parse('2026-10-30T10:00:00+05:30');
    const news = newsKpis([], {stories: [], view: {mine: [], watch: [], market: []}, failed: true, now: NOW});
    const cards = ['none', 'mine', 'market', 'yours'].map(id => toCard({id, title: 'News', urgency: 'info', rows: [], stories: []}, NOW));
    const holdings = holdingsKpis({});
    const tips = [...news, ...holdings].map(k => `${k.label} ${k.value ?? k.reason ?? ''} ${k.help || ''} ${k.source || ''}`);
    const about = ['/home', '/news', '/option-chain', '/trades?tab=holdings', '/research?tab=paper', '/system', '/charts'].map(p => render(<PageAbout pathname={p} />));
    const times = {preopen: ['09:00', '09:08'], open: '09:15', lastEntry: '15:15', auction: ['15:15', '15:30'], indexCloseKnown: '15:35', foCont: ['09:15', '15:30']};
    const shell = [...['EARLY', 'PREOPEN', 'SESSION', 'AUCTION', 'HOLIDAY', 'CLOSED', 'OTHER'].map(id => phaseWhy({id, times}, {facts: {misFo: '15:20'}})),
      quoteWhy(90), quoteWhy(null), ...Object.values(WHY), ...TOUR.map(([h, t]) => `${h} ${t}`)];
    const html = [R(<>{cards.map(c => <article key={c.id}>{c.body}</article>)}</>), ...about, ...tips, ...shell].join(' ');
    expect(codesOnScreen(html)).toEqual([]);
    for (const line of [...shell, ...about.map(a => a.replace(/<[^>]+>/g, '\n'))].flatMap(t => t.split('\n')))
      expect(line.length, line).toBeLessThan(200);
  });
});
