// UI refinement X9 / X10 (review of 16 Nov 2026): internal codes on screen: ticket ids and source paths (Kite API list),
// snake_case codes (GTT), scenario codes (S1, B2), run ids, job names, family keys (orb60, st30), ISO dates. The rule:
// the visible text of every page model holds no SCREEN_GUARD hit (lib/plain-words.js, the one pattern list). A builder
// adds its page here (a fixture body through the page's own model or view); a tooltip may keep the raw code.
// Fails on the old code: the System › Settings scenarios showed "S1", "B2", runs showed "tuning-loop-2026...".
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {viewOf} from './support/system-view';
import {screenGuardHits} from '../lib/plain-words.js';
import STRATEGIES from './fixtures/mvp028-strategy-status.json';
import KiteApiCard from '../components/system/KiteApiCard';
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
