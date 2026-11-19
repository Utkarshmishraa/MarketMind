// UI refinement X9 / X10 (review of 16 Nov 2026): internal codes on screen: ticket ids and source paths (Kite API list),
// snake_case codes (GTT), scenario codes (S1, B2), run ids, job names, family keys (orb60, st30), ISO dates. The rule:
// the visible text of every page model holds no SCREEN_GUARD hit (lib/plain-words.ts, the one pattern list). A builder
// adds its page here (a fixture body through the page's own model or view); a tooltip may keep the raw code.
// Fails on the old code: the System › Settings scenarios showed "S1", "B2", runs showed "tuning-loop-2026...".
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {viewOf} from './support/system-view';
import {screenGuardHits} from '../lib/plain-words';
import STRATEGIES from './fixtures/mvp028-strategy-status.json';
import KiteApiCard from '../components/system/KiteApiCard';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {renderToStaticMarkup} from 'react-dom/server';
import {DeskCase, DeskScreen} from '../components/desk/DeskView';
import KindSwitcher from '../components/desk/KindSwitcher';
import {deskSections} from '../components/desk/desk-view-model';
import {kindCatalogue} from '../components/desk/kinds';

// SIMULATED Ideas body (the kind switcher and a selected index option), the served words as the ideas service sends them
const IDEA_NOW = Date.parse('2026-11-16T10:40:00+05:30');
const IDEA_KINDS = [
  {id: 'index_options', title: 'Index options', covers: ['NIFTY', 'BANKNIFTY'], watches: 'Watches NIFTY 50 and Bank NIFTY: a candle close past the last session\'s high or low.',
    sides: [{id: 'call', label: 'Buy calls', produced: true}, {id: 'put', label: 'Buy puts', produced: true}, {id: 'sell', label: 'Sell options', produced: false, line: 'Not produced yet.'}]},
  {id: 'stocks', title: 'Stocks', covers: [], watches: 'Watches NIFTY 500 stocks for breakouts and pullbacks.', sides: [{id: 'buy', label: 'Buy', produced: true}]}];
const IDEA_ROW = {key: 'idea:O1', band: 'act', group: 'index_option', label: 'Buy NIFTY 25300 Call (SIMULATED)', status: 'Ready', numbers: [],
  why: null, at: null, kind: 'idea', idea_kind: 'index_options', side: 'call', underlying: 'NIFTY', underlying_kind: 'index',
  facts: [{name: 'Entry', value: '120.50'}, {name: 'Stop', value: '101.25'}, {name: 'Targets', value: '140.00 · 160.00'}, {name: 'Risk per lot', value: '₹1,444'}],
  case: {why: ['Trigger: the 10:30 candle close of NIFTY'], levels: [{key: 't2', name: 'Target 2', value: '160.00'}], chart: {symbol: 'NIFTY'}}};
const IDEAS = {view: 'desk', version: 'v1', parts: {}, kpis: [], scanner: null, kinds: IDEA_KINDS, rows: [IDEA_ROW]};
const withQuery = el => renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{el}</QueryClientProvider>);
// T-3812 (owner 17 Nov 2026): the Ideas kind sentences moved into the kind chips' tooltips; their words are checked too
const withTitles = html => `${html} ${[...html.matchAll(/ title="([^"]*)"/g)].map(m => m[1]).join(' ')}`;
import {FIXTURE_RENDERERS, OptionsPrint, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import * as MI from './market-insight-fixtures.js';
import {mapStory} from '../components/ai/news/model';
import {groupBySymbol} from '../components/ai/news/priority';
import {newsCardPlan, worldCardPlan} from '../components/ai/news/news-screens';
import {toCard} from '../components/ai/news/NewsBoard';
import {watchlistCards} from '../components/dashboard/pickCards';
import {eventsView} from '../components/dashboard/model';
import {EventsBody} from '../components/dashboard/parts.jsx';
import {HighLowCard, LevelsCard} from '../components/chart/ChartCards';
import {chartKpis} from '../components/chart/chart-kpis';

// SIMULATED Kite API list body: the codes the review found on screen (ticket ids, source paths) in served sentences
const KITE_API = {total: 2, counts: {used: 1, helpful: 1, future: 0, never: 0}, retrieved: '2026-11-12', groups: [
  {id: 'quotes', name: 'Market quotes', source: 'https://kite.trade/docs/connect/v3/market-quotes/', rows: [
    {id: 'ltp', method: 'GET', path: '/quote/ltp', status: 'used', status_word: 'Used', returns: 'Last price (T-3584)',
      note: 'T-3250: read every minute by core/broker/src/services/kite_quotes.py', where: ['core/market_data/src/gateway.py', 'core/broker/src/services/kite_quotes.py'],
      rate: '1/s', switch: null, always_on: true, always_on_line: 'Always on: the app needs it (T-3551)', test: true,
      doc: {does: 'Last traded price', inputs: 'instruments', fields: 'last_price', rate_limit: '1/s', use: 'core/market_data/src/gateway.py polls it', url: 'https://kite.trade/docs/connect/v3/market-quotes/', retrieved: '2026-11-12'}},
    {id: 'holdings', method: 'GET', path: '/portfolio/holdings', status: 'helpful', status_word: 'Helpful', returns: 'Your holdings',
      note: '', where: [], rate: 'other', switch: {name: 'kite.holdings', on: true, own: true, set_at: '2026-11-12T22:50:00', set_by: 'the owner'}, test: true}]},
]};

// SIMULATED WP-3 bodies: the codes the review found on Trades and Research (NO_MATCHING_ACTIVE_EXIT, trial and scenario
// family keys, an ISO session)
const TRADES_VIEW = {rev: 'e1', builtAt: '2026-11-16T11:00:00+05:30', parts: {
  open: {state: 'ok', rows: [{id: 'o1', name: 'NIFTY 17th w NOV 25200 CE', symbol: 'NIFTY26N1725200CE', side: 'BUY', qty: 75, lots: 1, entry: 100,
    now: {price: 120, at: '2026-11-16T10:59:00+05:30', word: 'live'}, pnl: 1500, pnl_pct: 20, stop: 90, target: 140, opened_at: '2026-11-16T09:40:00+05:30', word: 'hold',
    file: {gtt: {status: 'NO_MATCHING_ACTIVE_EXIT', triggers: []}, targets: [{n: 1, price: 140}, {n: 2, price: 90}]}}]},
  closed: {state: 'ok', rows: []},
  totals: {state: 'ok', today: {label: 'Today', is_today: true, net: 1500, trades: 1, won: 1, lost: 0, open: 1500},
    week: {from: '2026-11-16', to: '2026-11-16', net: 1500, trades: 1, won: 1, lost: 0}}}};
const WB_STRATEGY = {strategy_id: 's1', source: 'PERSONAL', underlying: 'BANKNIFTY', structure: 'LONG_FUTURE + LONG_PUT',
  legs: [{leg_key: 'a', side: 'BUY', instrument: 'FUT', tradingsymbol: 'BANKNIFTY26NOVFUT', quantity: 30}],
  math: {state: 'ok', payoff: {state: 'ok', net: -5000, max_profit: 'UNLIMITED', max_loss: 4000, breakevens: [52100]}, mark: {state: 'ok', quality: 'OK', greeks: {}}}};
const FAMILIES = {rows: [{key: 'TRIAL_NIFTY_ORB60-CE', family: 'TRIAL_NIFTY_ORB60', side: 'CE', trades: 35, t1_rate: 0.4, expectancy_rs: -12, grade: {grade: 'NO EDGE'}},
  {key: 'SCENARIO_S2A-PE', family: 'SCENARIO_S2A', side: 'PE', trades: 2121, t1_rate: 0.04, expectancy_rs: 5, grade: {grade: 'SMALL EDGE'}}],
  untested: [{family: 'TRIAL_BANKNIFTY_ST30'}, {family: 'S03_VOL_COMPRESSION'}]};
const SCORECARD = {status: 'OK', session: '2026-11-16', totals: {alerts: 9, t1: 3, stopped: 4},
  splits: {scenario: {S2A: {alerts: 3}, S3: {alerts: 6}}, family: {TRIAL_NIFTY_ORB60: {alerts: 2}}, regime: {uptrend: {alerts: 9}}}};

const F = vi.hoisted(() => ({view: null}));
vi.mock('@/hooks/useSystemView', async (orig) => ({...(await orig()), useSystemView: () => F.view}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  useDrawer: () => ({open: () => {}}),
  PageLayout: ({kpis = [], cards = [], top}) => <div>{top}{kpis.map(k => <i key={k.id}>{k.label} {k.value ?? ''} {k.change ?? ''}</i>)}
    {cards.map(c => <article key={c.id}><h2>{c.title}</h2>{c.body}</article>)}</div>,
}));

/** The visible text of rendered markup (tooltips and attributes left out: a title may keep the raw code). */
export const visibleText = html => String(html).replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

const PAGES = [
  ['Ideas (kind switcher and list)', async () => withQuery(<DeskScreen now={IDEA_NOW} body={IDEAS} />)],
  ['Ideas › Index options (sides and covers)', async () => withTitles(withQuery(<KindSwitcher sections={deskSections(IDEAS)} catalogue={kindCatalogue(IDEAS)}
    kind="index_options" onChoose={() => {}} />))],
  ['Ideas › selected idea (case cards)', async () => withQuery(<DeskCase row={IDEA_ROW} now={IDEA_NOW} />)],
  ['System › Settings (lane and scenarios)', async () => {
    F.view = viewOf({strategies: STRATEGIES});
    const V = (await import('../components/system/SetupView.jsx')).default;
    return renderWithQuery(<V />);
  }],
  // K1: the area fold-outs open in the test, so every row's words are checked
  ['System › Kite and accounts (Kite API list)', async () => renderWithQuery(<KiteApiCard body={KITE_API} />).replace(/<details /g, '<details open ')],
  // UI WP-2: the market pages, through their own models and views (SIMULATED fixtures; the rows' fold-outs open)
  ['Option chain (cards and the Option tables section)', async () => renderWithQuery(<OptionsPrint symbol="NIFTY" symbols={['NIFTY', 'BANKNIFTY']} pair="NIFTY_BANKNIFTY"
    q="q1" strike={null} drawer={null} ui={{bandWhy: '', aWhy: false, term: '', tour: 0, learn: false}} now={MI.NOW} actions={new Proxy({}, {get: () => () => {}})}
    renderers={FIXTURE_RENDERERS} data={SCREEN_DATA} staleAfter={MI.CONTEXT_CONFIG.stale_after_seconds} />).replace(/<details /g, '<details open ')],
  ['News › India and World (cards by kind, world by region)', async () => {
    const NOW = Date.parse('2026-11-16T06:00:00Z');
    const st = (id, title, extra = {}) => mapStory({id, title, url: `https://x.test/${id}`, publishedAt: '2026-11-16T05:00:00Z', tickers: [], region: 'IN',
      publisher: 'SIMULATED Wire', description: 'SIMULATED story text for the screen guard.', ...extra}, NOW);
    const stories = [st('a', 'SIMULATED RBI holds rates', {marks: {category: 'MACRO', severity: 'HIGH', classified: 'CLASSIFIED'}}),
      st('b', 'SIMULATED SEBI circular on derivatives', {marks: {category: 'REGULATORY', classified: 'CLASSIFIED'}}),
      st('c', 'SIMULATED Fed holds', {region: 'US'}), st('d', 'SIMULATED Infosys wins a deal', {tickers: ['INFY']})];
    const ok = {status: 'ok', loaded: 4, matching: 4};
    const plans = [...newsCardPlan(groupBySymbol(stories, {}), ok), ...worldCardPlan(stories, ok)];
    return renderWithQuery(<>{plans.map(p => { const c = toCard(p, NOW); return <article key={c.id}><h2>{c.title}</h2>{c.body}</article>; })}</>);
  }],
  // T-3747: News › Insights (the market mood per index, news flow, your names, extracted facts; SIMULATED fixture)
  ['News › Insights (market mood, news flow, your names, extracted facts)', async () => {
    const {insightCardNodes} = await import('../components/mood/InsightsView.jsx');
    const {INSIGHTS} = await import('./fixtures/mood-insights.js');
    return renderWithQuery(<>{insightCardNodes(INSIGHTS).map(c => <article key={c.id}><h2>{c.title}</h2>{c.chip}{c.body}{c.footer}{c.detail}</article>)}</>);
  }],
  // owner 19 Nov 2026: News > Drishti (key figures, the record of each label, the fit, companies, stories; SIMULATED fixture)
  ['News › Drishti (key figures, record of each label, companies, stories)', async () => {
    const {drishtiCards} = await import('../components/ai/news/DrishtiView.tsx');
    const {kpiList} = await import('../components/ai/news/drishti-view.ts');
    const {BODY} = await import('./fixtures/drishti-body.ts');
    return renderWithQuery(<>{kpiList(BODY).map(k => <i key={k.id}>{k.label} {k.value ?? ''} {k.change ?? ''} {k.help ?? ''}</i>)}
      {drishtiCards(BODY).map(c => <article key={c.id}><h2>{c.title}</h2>{c.chip}{c.body}{c.footer}</article>)}</>);
  }],
  ['Home (watchlist, how it did, events)', async () => {
    const block = {state: 'UPCOMING', label: 'RESEARCH', title: "Tomorrow's watchlist", heading: 'For Tue 17 Nov, from Mon 16 Nov close: 2 picks',
      target_session: '2026-11-17', provisional: false, changes: {text: 'Since 15:10: added SBIN, dropped NMDC'},
      picks: [{symbol: 'SBIN', plain: {direction: 'PE, bearish'}, close: 800}, {symbol: 'INFY', plain: {direction: 'CE, bullish'}, close: 1500}]};
    const cards = watchlistCards({plan: {tomorrow_watchlist: block}});
    const ev = eventsView({calendar: {events_today: [{label: 'SIMULATED US oil stocks report: scheduled 21:00 IST, 2026-11-18 10:30 EST', symbols: []}]}}, '', {id: 'SESSION'});
    return renderWithQuery(<>{cards.map(c => <article key={c.id}><h2>{c.title}</h2>{c.body}</article>)}<EventsBody events={ev} /></>).replace(/<details /g, '<details open ');
  }],
  ['Charts (key figures, levels, high-low)', async () => {
    const lines = [{id: 'a', group: 'prev', title: 'PDH 25,400', price: 25400}, {id: 'b', group: 'orb', title: 'ORL 25,100', price: 25100},
      {id: 'c', group: 'long', title: '52W H 26,300', price: 26300}];
    const t0 = Math.floor(Date.parse('2026-11-16T09:15:00+05:30') / 1000);
    const closed = [0, 1].map(i => ({time: t0 + i * 300, open: 25200 + i, high: 25250, low: 25150, close: 25210, volume: 0}));
    const kpis = chartKpis({d: {closed, lastPrice: 25210, age: {}, indexSeries: true, lines}, view: {trade: null}});
    return renderWithQuery(<>{kpis.map(k => <i key={k.id}>{k.label} {k.value ?? ''} {k.unit ?? ''} {k.detail ?? ''}</i>)}
      <LevelsCard lines={lines} mineNotes={[]} why={{levels: 'x', average: 'y'}} onFocusLevel={() => {}} />
      <HighLowCard facts={{high: 25250, low: 25150, range: 100, open: 25200, close: 25210, volume: 0}} closed /></>);
  }],
  // WP-3 (Trades and Research): the served codes the review found (GTT state, family keys, scenario codes, ISO dates)
  ['Trades › Open (position, GTT, ladder)', async () => {
    const {TradesView} = await import('../components/trades/TradesPage.jsx');
    return renderWithQuery(<TradesView view={TRADES_VIEW} loading={false} error="" now={Date.parse('2026-11-16T11:00:00+05:30')} selectedId="o1"
      onSelect={() => {}} onSync={() => {}} syncing={false} syncMsg="" />);
  }],
  ['Trades › Strategies', async () => {
    const {StrategiesBoard} = await import('../components/trades/strategies/StrategiesView.jsx');
    return renderWithQuery(<StrategiesBoard data={{strategies: [WB_STRATEGY], single_legs: [], suggestions: []}} />).replace(/<details /g, '<details open ');
  }],
  ['Research › Results (idea types)', async () => {
    const {FamiliesTable} = await import('../components/backtesting/FamiliesTab.jsx');
    const {familyRows} = await import('../components/backtesting/view-model.js');
    return renderWithQuery(<FamiliesTable rows={familyRows(FAMILIES, '2026-11-16T06:07:00+05:30')} view={null} />);
  }],
  ['Research › Paper (lane scorecard split by scenario)', async () => {
    const {scorecardView} = await import('../components/paper-ledger/scorecard.js');
    const v = scorecardView(SCORECARD);
    return `<div>${[v.title, v.headline, ...v.splits.flatMap(x => [x.label, ...x.rows.map(r => r.name)])].join(' · ')} and the paper scores of each study period</div>`;
  }],
  // owner 16 Nov 2026: the bell's history, the rail's compact rows, Home's index switcher and Every index, the
  // experimental cards on Ideas and Research › Paper's experimental and lane paper tables
  ['Alerts (bell history, live rail rows)', async () => {
    const {default: AlertHistory} = await import('../components/alerts-global/AlertHistory.jsx');
    const {AlertRow} = await import('../components/alerts-global/AlertBox.jsx');
    const {bellView, railRows} = await import('../components/alerts-global/surfaces.js');
    const at = Date.parse('2026-11-16T10:30:00+05:30');
    const items = [{id: 'a1', tier: 'dec', word: 'READY, VERIFIED', event: 'READY_VERIFIED', kind: 'idea', actNow: true, contract: 'NIFTY 25300 CE (SIMULATED)',
      plan: {entry: 120.5, stop: 101.25, t1: 140}, nowPrice: 122, at, desk: true, focus: 'e1'},
      {id: 'a2', tier: 'crit', word: 'YOUR STOP', event: 'STOP_HIT', kind: 'trade', actNow: true, contract: 'BANKNIFTY 52000 PE (SIMULATED)',
        plan: {entry: 200, stop: 184}, nowPrice: 182, at: at - 60000, trade: '/trades?trade=P1'}];
    const box = {items, seen: [], info: [], snoozed: [], needYou: 2, critical: 1, state: 'ok'};
    return renderWithQuery(<><AlertHistory rows={bellView(box).rows} />{railRows(items).map(i => <AlertRow key={i.id} item={i} now={at} readOnly />)}</>);
  }],
  ['Home (index switcher, every index)', async () => {
    const {EveryIndexBody, HomeIndexBar} = await import('../components/dashboard/Dashboard.jsx');
    const {everyIndexRows} = await import('../components/dashboard/model.js');
    const rows = everyIndexRows([{symbol: 'NIFTY', last: 25210, percent_change: 0.4, high: 25250, low: 25100, last_session: {high: 25200, low: 25000}}], {chosen: 'NIFTY'});
    return renderWithQuery(<><HomeIndexBar value="NIFTY" onChoose={() => {}} /><EveryIndexBody rows={rows} chosen="NIFTY" /></>);
  }],
  ['Ideas (an option sell, a hedge) and Research › Paper (experimental, lane paper)', async () => {
    const {paperIdeaCards} = await import('../components/paper-ledger/PaperIdeas.jsx');
    const sell = {key: 'exp:sells:NIFTY:X', band: 'watch', kind: 'strategy', experimental: true, producer: 'sells', label: 'Sell NIFTY 24000 PE (SIMULATED)',
      status: 'Experimental', lines: [], paper: {state: 'open', pnl: -120, reason: null},
      facts: [{name: 'Credit', value: '₹3,000 for 1 lot of 75'}, {name: 'Risk', value: 'Loss is not limited: a naked short option'},
        {name: 'Defined risk', value: 'Sell 24000 PE, buy 23800 PE: most it can lose ₹12,000'}]};
    const hedge = {key: 'exp:hedges:RELIANCE:collar', band: 'watch', kind: 'strategy', experimental: true, producer: 'hedges', template: 'collar',
      label: 'Collar · RELIANCE (SIMULATED)', status: 'Experimental', lines: ['you hold 40, one lot covers 500: this over-hedges'],
      facts: [{name: 'You receive', value: '₹1,200'}, {name: 'Protection', value: 'below 1,300.00 (5.0% under)'}, {name: 'Upside cap', value: '1,500.00 (8.0% above)'}]};
    const lane = {key: 'idea:P1', band: 'watch', kind: 'idea', status: 'Paper', label: 'Buy NIFTY 25500 CE (SIMULATED)', numbers: [{name: 'Entry', value: '88.00'}]};
    const now = Date.parse('2026-11-16T10:40:00+05:30');
    return renderWithQuery(<>{[sell, hedge].map(r => <DeskCase key={r.key} row={r} now={now} />)}
      {paperIdeaCards({rows: [sell, hedge, lane]}).map(c => <article key={c.id}><h2>{c.title}</h2>{c.body}</article>)}</>);
  }],
];

describe('UI refinement X10: no internal code reaches a screen', () => {
  for (const [name, render] of PAGES) {
    it(name, async () => {
      const text = visibleText(await render());
      expect(text.length).toBeGreaterThan(100);
      expect(screenGuardHits(text)).toEqual([]);
    });
  }
});
