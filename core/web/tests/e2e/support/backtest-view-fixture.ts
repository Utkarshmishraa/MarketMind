// T-3273 (Backtest rebuild): the Backtest page's prepared reads (GET /api/ideas/backtest/view/<tab>, core/ideas/backtest_view.py)
// for the browser specs, built from a nightly backtest families body (the shape the older specs already hold). SIMULATED.
import type {Page} from '@playwright/test';
import {REGISTER} from './strategy-register-fixture';

const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
type Body = {run?: {finished_at?: string}; freshness?: unknown; families?: Array<Record<string, unknown>>; [k: string]: unknown};

/** The view of each tab from a families body: every row graded NO EDGE (the server's words), its register row joined. */
export function backtestView(body: Body) {
  const run = {backtest: {state: 'CURRENT', finished_at: body.run?.finished_at || null, freshness: body.freshness || null},
    research: {state: 'OK', session: '2026-10-21', built_at: body.run?.finished_at || null, rules: 1, failed: 0, waiting: 0}};
  const rows = (body.families || []).map(f => ({...f, key: `${f.family}-${f.side}`, kind: 'LONG_RUN',
    grade: {grade: 'NO EDGE', basis: 'no plain-buying control for this idea type: graded on its own result after costs', missing: ['likely range above zero']},
    register: REGISTER.families.find((r: {family: string}) => r.family === f.family) || null}));
  const base = {run, rebuilding: [], parts: {backtest: {state: 'OK'}, register: {state: 'OK'}, curves: {state: 'OK'}}};
  return {
    families: {...base, tab: 'families', families: {state: 'CURRENT', basis: body.basis || null, judged_exit: 'managed exit', rows, untested: [],
      drawer: {closest_to_certified: body.closest_to_certified || null, study_evidence: null, stages: {types: [], rule: ''}, owner_review: [], sources: {}}}},
    run: {...base, tab: 'run'},
    'research-rules': {...base, tab: 'research-rules', research_rules: {state: 'OK', label: 'RESEARCH · NOT CERTIFIED', session: '2026-10-21', minutes: 1,
      tries_counted: 10, tier_basis: 'tiers', fired: [], market_cells: [], rules: [{name: 'FLAG_POLE', title: 'Bull and bear flag, day candles', state: 'OK',
        registered: '2026-11-08', tiers: {bull: {tier: 'NO EDGE', primary: {n: 465, mean: -0.154, t: -1.38}, forward: {n: 0}, neighbours_positive: '0/2', reasons: []}}}]}},
    'my-strategies': {...base, tab: 'my-strategies', my_day: {session: null}, my_strategies: {line: 'My strategy, not proven', strategies: []}},
    // T-3774: the research notebook's read (core/ideas/research_notebook.py): the one rule of the library above, ungraded
    notebook: {...base, tab: 'notebook', notebook: {state: 'OK', label: 'RESEARCH · NOT CERTIFIED', count: 1, counts: {'No edge yet': 1},
      holdout: {reads: 0}, gaps: [], rows: [{key: 'FLAG_POLE', title: 'Bull and bear flag, day candles', source: 'Research library', grade: 'NO EDGE',
        grade_word: 'No edge yet', window: null, scope: '', timeframe: null, side: null, costs: null, trades: 465, mean_net_pct: -0.154,
        verdict: 'No edge found yet: do not test it again without a new reason.', next_step: null, decay: null, search: 'bull and bear flag'}]}},
  };
}

/** Routes every Backtest view tab to the view built from ``body``. */
export async function routeBacktestView(page: Page, body: Body) {
  const views = backtestView(body) as Record<string, unknown>;
  await page.route('**/api/ideas/backtest/view/*', route => {
    const tab = new URL(route.request().url()).pathname.split('/').pop() || '';
    return views[tab] ? route.fulfill(json(views[tab])) : route.fulfill({status: 404, contentType: 'application/json', body: '{"detail":"no tab"}'});
  });
}
