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
  ['System › Settings (lane and scenarios)', async () => {
    F.view = viewOf({strategies: STRATEGIES});
    const V = (await import('../components/system/SetupView.jsx')).default;
    return renderWithQuery(<V />);
  }],
  // K1: the area fold-outs open in the test, so every row's words are checked
  ['System › Kite and accounts (Kite API list)', async () => renderWithQuery(<KiteApiCard body={KITE_API} />).replace(/<details /g, '<details open ')],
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
