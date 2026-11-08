// T-2851 Desk, T-2853 Trades and Holdings, T-2857 Options, T-2859 Dashboard, T-2863 News (live check 5 Nov): every KPI
// tile's drawer reads in plain words. The live drawers showed codes in their Source / Why rows ('GET /monitor queue
// desk_action WATCH', 'GET /desk/watch not readable', 'config/costs.yaml', 'day.kept_today', 'dayChangePct', 'sum(pnl)',
// 'oi/analytics/NIFTY pcr', 'market/indices indices.open', 'breadth.advances', 'indiaImpact', 'max publishedAt').
// One scan over every page's strip (empty reads and filled reads, fixed clock): no tile's source, why, change or help
// has a code-like token (tests/support/plain-words-guard.ts codeTokens). Fails on the old texts.
import {describe, expect, it} from 'vitest';
import {codeTokens} from './support/plain-words-guard';

const NOW = Date.parse('2026-11-05T09:05:00+05:30');
const TEXT_FIELDS = ['source', 'reason', 'change', 'help', 'unit'];

async function strips() {
  const {dashboardKpis} = await import('../components/dashboard/template.js');
  const {deskKpis} = await import('../components/desk/desk-kpis.js');
  const {totalsKpis} = await import('../lib/trade-totals.js');
  const {holdingsKpis} = await import('../components/portfolio/holdings-template.jsx');
  const {optionsKpis} = await import('../components/market-insight/options-model.js');
  const {chartKpis} = await import('../components/chart/chart-kpis.js');
  const {newsKpis} = await import('../components/ai/news/news-screens.ts');
  const lanes = {open: [], carried: [], closedToday: [], earlier: []};
  const day = {day_net: {value: -1200, legs: 2, gross: -900, charges: 300, source: 'config/costs.yaml charges on Kite fills', as_of: '2026-11-05T09:04:00+05:30'},
    kept_today: {state: 'OK', best: 2000, given_back: 800, kept_pct: 60, trades_since: 1, best_at: '2026-11-05T09:01:00+05:30'}};
  const kite = {valued: [{}], allocation: [{}], total: 100000, pnl: -500, pnlPct: -0.5, dayPct: 0.4, dayRs: 400, excluded: 0};
  const oi = {timestamp: '2026-11-05T09:04:00+05:30', atm_strike: 24400, expiry: '2026-11-11', pcr: 1.1,
    walls: {support_strike: 24000, support_strength: 'STRONG', resistance_strike: 25000, resistance_strength: 'WEAK'},
    straddle: {combined_premium: 210, decay_pct: 3, status: 'OK', atm_strike: 24400}};
  const phase = {id: 'pre', beforeOpen: true, foOpen: '09:15', foOpenAt: Date.parse('2026-11-05T09:15:00+05:30')};
  const story = {key: 'a', publishedAt: '2026-11-05T08:30:00+05:30'};
  return {
    Dashboard: [dashboardKpis({}),
      dashboardKpis({breadth: {advances: 30, declines: 20, quoted: 50}, sectors: [{label: 'Banks', avg: 1}], trend: {value: 'Up'},
        news: {available: true, count: 1, named: ['INFY'], symbols: ['INFY']}, indexAsOf: '2026-11-05T09:04:00+05:30'})],
    Desk: [deskKpis({lanes: []}, {}, NOW), deskKpis({lanes: [], phase}, {}, NOW),
      deskKpis({lanes: [], phase: {id: 'live'}}, {monitor: {alert_stats: {}}, watch: {}, at: {monitor: NOW, watch: NOW}}, NOW),
      deskKpis({lanes: [], phase: {id: 'live'}}, {monitor: {}, err: {watch: 'timeout'}, at: {monitor: NOW}}, NOW)],
    Trades: [totalsKpis(null, {loading: true}),
      totalsKpis({state: 'ok', today: {net: -1200, open: null, trades: 2, won: 1, lost: 1, label: 'Thu 5 Nov', is_today: false,
        help: 'Thu 5 Nov close'}, week: {net: null, trades: 3, help: '1 trade this week has no net yet (fills not read).'}}),
      totalsKpis({state: 'unreadable', reason: 'Today and week totals could not be read: RuntimeError'})],
    Holdings: [holdingsKpis({}), holdingsKpis({kite, kiteAt: '2026-11-05T09:04:00+05:30', needsLook: 1, showRupees: true, closed: false})],
    Options: [optionsKpis({symbol: 'NIFTY', oiQuery: {}}), optionsKpis({symbol: 'NIFTY', oiQuery: {data: oi}})],
    Charts: [chartKpis({d: {}, view: {}, staleSeconds: 60})],
    News: [newsKpis([], {stories: [], view: {mine: [], watch: [], market: []}, failed: true, now: NOW}),
      newsKpis([{fetchedAt: '2026-11-05T09:04:00+05:30', ingestion: {sourceCount: 5}, items: []}],
        {stories: [story], view: {mine: [], watch: [], market: [{stories: [story]}]}, now: NOW})],
  };
}

describe('T-2851..T-2863 KPI drawers in plain words', () => {
  it('no tile of any page has a route, file name, field name or code in its source, why, change or help', async () => {
    const bad = {};
    for (const [page, sets] of Object.entries(await strips())) {
      for (const k of sets.flat()) {
        for (const f of TEXT_FIELDS) {
          const t = codeTokens(k[f]);
          if (t.length) bad[`${page} ${k.id} ${f}`] = t;
        }
      }
    }
    expect(bad).toEqual({});
  });

  it('the scan catches every kind of code the live drawers showed (so it cannot pass by checking nothing)', () => {
    for (const old of ['GET /monitor queue desk_action WATCH', 'GET /desk/watch not readable', 'config/costs.yaml', 'day.kept_today',
      'Kite holdings rows: dayChangePct weighted', 'Kite holdings rows: sum(pnl)', 'oi/analytics/NIFTY pcr', 'market/indices open',
      'breadth.advances / declines', 'news items naming no stock · indiaImpact', 'max publishedAt', 'as of 2026-11-05', 'ATM ±2 strikes']) {
      expect(codeTokens(old), old).not.toEqual([]);
    }
    expect(codeTokens('Your Kite holdings: quantity times last price, added up')).toEqual([]);
    expect(codeTokens('Stocks up / down, from the exchange’s index feed')).toEqual([]);
  });
});
