// T-1513: the ONE list of app pages and their views with the SIMULATED mocks each needs (shapes as the page specs that own
// them). Every app-wide sweep reads it: T-1473 (no internal codes on screen), T-1513 (no inner scrollbar in a collapsed
// card). The routes come from the one navigation (components/shell/nav.js) so a new page or tab is swept, or
// support/sweep-pages.ts fails its coverage check until it is listed here.
import type {Page} from './test';
import {SHELL_NOW, mockShell} from './shell-fixtures';
import {BOARD_AI_ON} from './ops-board-fixture';
import {AT as DASH_AT, BRIEF_AT, MONITOR, PREMARKET_PLAN, mockBackends as mockDashboard} from './dashboard-fixtures';
import {AT as CHART_AT, mockBackends as mockChart} from './chart-fixtures';
import {mockTrades} from './trades-fixtures';
import {REGISTER} from './strategy-register-fixture';
import STORAGE from '../../fixtures/t1516-storage-view.json';
import {mockInsightContext} from './config-context';
import * as F from '../../market-insight-fixtures.js';

const json = (body: unknown) => ({status: 200, contentType: 'application/json', body: JSON.stringify(body)});
const iso = (msAgo: number) => new Date(SHELL_NOW.getTime() - msAgo).toISOString();

// ---- page mocks (SIMULATED; shapes as the page specs that own them) ----
// T-1473 (live 24 Oct: 'Bias TREND_DOWN' on the Dashboard): the regime code the server sends, in the brief
const TREND_DOWN = {value: 'TREND_DOWN', source: 'Orchestrator regime snapshot', as_of: BRIEF_AT, stale: false};
const DASH_PLAN = {...PREMARKET_PLAN, morning_brief: {...PREMARKET_PLAN.morning_brief, bias: TREND_DOWN}};
const NEWS = {items: [
  {id: 'rates', title: 'Rates and currency update (fixture)', url: 'https://publisher.test/rates', source: 'Google News RSS | The Economic Times', publishedAt: iso(20 * 60_000),
    region: 'IN', tickers: ['RELIANCE'], verification: {sourceCount: 3}, indiaImpact: [{channel: 'Rates / currency / capital flows', interpretation: 'Global rates may affect the rupee.'}]},
  {id: 'bank', title: 'Bank results beat estimates (fixture)', url: 'https://publisher.test/bank', source: 'Wire | Publisher', publishedAt: iso(50 * 60_000), region: 'IN', tickers: ['SBIN'], verification: {sourceCount: 1}},
  {id: 'global', title: 'Global markets steady (fixture)', url: 'https://publisher.test/global', source: 'Wire | Publisher', publishedAt: iso(3 * 3600_000), region: 'Global', verification: {sourceCount: 1}},
], total: 3, page: {hasMore: false, nextOffset: null}, fetchedAt: iso(60_000),
  ingestion: {sourceCount: 4, activeSources: 5, sourcesCompleted: 5, refreshing: false, errors: [{source: 'Reuters India RSS (fixture)', error: 'fetch_timeout_cancelled'}]}};
const JOBS = ['backtest_run', 'fetch_history', 'certify', 'ban_list', 'market_events', 'snapshot', 'reports', 'retention']
  .map((job, i) => ({job, module: `batch.${job}`, session: '2026-10-22', status: i === 2 ? 'FAILED' : 'SUCCESS', started_at: iso(30_000_000), finished_at: iso(29_000_000)}));
const BATCH = {observed_at: iso(20_000), alerts: [{severity: 'WARNING', kind: 'BACKTEST_RESULTS_STALE', job: 'backtest_run', at: iso(3600_000)}], jobs: JOBS,
  minute_history_data: {session: '2026-10-22', state: 'SYNCED', files_with_session: 235, files_total: 235}, backtest_results: {state: 'CURRENT', stale: false}};
const OPS_BATCHES = {observed_at: iso(20_000), jobs: [
  {id: 'decision-report', name: 'Daily decision report', owner: 'After-close batch scheduler', status: 'NO_RECORDED_REPORTS', href: '/system', history: []},
  {id: 'worker', name: 'Minute recorder', owner: 'After-close batch scheduler', status: 'WORKER_RUNNING', href: '/system', last_run_at: iso(60_000), duration_ms: 1500, interval_seconds: 60, history: []},
]};
const fam = (family: string, side: string, trades: number, rs: number | null) => ({family, side, trades, expectancy_rs: rs, t1_rate: 0.5,
  from_session: '2016-10-21', to_session: '2026-10-01', certification: 'NOT_CERTIFIED'});
const FAMILIES = {state: 'OK', config_version: 'e19781d65813', run: {run_id: 'r1', started_at: iso(16 * 3600_000), finished_at: iso(15 * 3600_000), status: 'COMPLETE'},
  freshness: {state: 'CURRENT', stale: false, covered_through: '2026-10-21', message: 'Backtest results are current (through Wed 21 Oct).'},
  basis: 'Modelled trades on the development sessions, net rupees per trade after modelled costs. Replay data, not live results.',
  families: [fam('INTRADAY_BREAKDOWN', 'PE', 46635, -390), fam('STAGED_BREAKOUT', 'CE', 955, 140)]};
const PAPER = (kind: string) => ({status: 'OK', kind, live_rows: 198, min_n: 30, freshness: {stale: false}, sessions: ['2026-10-21', '2026-10-22'], runs: [{built_at: iso(3600_000)}],
  cells: [{family: kind === 'LIVE' ? 'STAGED_BREAKOUT' : 'REPLAY_BREAKOUT', rule_version: 'r3', gate_verdict: 'PASS', split: kind === 'LIVE' ? 'HOLDOUT' : 'REPLAY', status: 'INSUFFICIENT_SAMPLE', n: 3, hits: 2, min_n: 30}]});

// T-2124: GET /api/ideas/operations/data-collection in the service's shape (fixture: off-market, one gap, a stale layer)
const DATA_COLLECTION = {schema: 'mm.data_collection.v1', computed_at: iso(20_000), phase: 'closed', phase_text: 'Market closed: the last good data',
  level: 'act', headline: 'Act now: INDIA VIX (daily)', window: {sessions: 20, from: '2026-09-29', to: '2026-10-22', history_to: '2026-10-22'},
  datasets: [
    {id: 'ticks', label: 'Ticks (tick tape)', kind: 'live', sessions: 6, count_basis: 'held', first_session: '2026-10-15', newest_session: '2026-10-22', gaps: ['2026-10-21'], word: '1 gap', tone: 'check', text: 'missing Wed 21 Oct in the last 6 sessions'},
    {id: 'stock_day', label: 'Stock daily bars', kind: 'history', sessions: 2470, count_basis: 'span', first_session: '2016-10-18', newest_session: '2026-10-22', gaps: [], word: 'Healthy', tone: 'ok', text: 'every one of the last 20 sessions held'},
    {id: 'vix_day', label: 'INDIA VIX (daily)', kind: 'history', sessions: 2469, count_basis: 'span', first_session: '2016-10-18', newest_session: '2026-10-21', gaps: [], word: 'Stale', tone: 'act', text: 'newest session Wed 21 Oct; 1 session not collected yet'}],
  ticks: {state: 'last_good', session: '2026-10-22', label: 'today', accepted: 812345, rejected: 7, reasons: [{text: 'price missing or not above zero', count: 5}]},
  record: {written_at: iso(3600_000), error: null}, read_only: true};

/** Options · NIFTY (/market-insight, T-2449: the research page with the options tool first): SIMULATED Insight reads.
 *  The one Options mock of the specs that need its cards drawn (t1666, the T-1394 inventory). */
export async function mockOptions(page: Page) {
  await mockShell(page);
  await mockInsightContext(page, F.CONTEXT_CONFIG);
  await page.route('**/api/market-data/market/session*', r => r.fulfill(json(F.OPEN)));
  await page.route('**/api/market-data/oi/analytics/*', r => r.fulfill(json(F.OI)));
  await page.route('**/api/market-data/signals/atm-signals*', r => r.fulfill(json(F.ATM)));
  await page.route('**/api/market-data/signals/smart-money/*', r => r.fulfill(json(F.SMART_MONEY)));
  await page.route('**/api/market-data/market/option-chain/*', r => r.fulfill(json(F.CHAIN)));
  await page.route('**/api/market-data/signals/decision/*', r => r.fulfill(json(F.DECISION)));
  // T-2562 (1 Nov): an unread catalogue replaces the Find a contract card (its tools) with the read's error and Retry
  await page.route('**/api/ideas/contract-facts*', r => r.fulfill(json(F.CONTRACT_FACTS)));
}

const SETTINGS = {generated_at: iso(1000), settings: [
  {key: 'engine.mode', label: 'Signal engine mode', value: 'observe', group: 'Safety'},
  {key: 'ideas.monitoring.quote_stale_seconds', label: 'Quote stale after', value: '60', group: 'Alerts'}]};
/** T-3274: a System tab's one prepared read (GET /api/ideas/view/system/<view>), its parts from the fixtures above. */
export function systemView(view: string) {
  const board = {...BOARD_AI_ON, computed_at: iso(5_000)};
  const parts: Record<string, Record<string, unknown>> = {
    health: {board, collection: DATA_COLLECTION, reliability: null, restarts: null, jobs: BATCH, storage: STORAGE},
    jobs: {jobs: BATCH, server_jobs: OPS_BATCHES}, storage: {storage: STORAGE}, kite: {board},
    settings: {settings: SETTINGS, test_mode: null, engine: null, alert_cap: null, day_loss: null, switches: null, jobs: BATCH, session_today: null},
  };
  const built = iso(5_000);
  return {schema: 'mm.system_view.v1', view, served_at: iso(1000), parts: Object.fromEntries(Object.entries(parts[view] || {})
    .map(([name, body]) => [name, {status: 'AVAILABLE', reason: null, built_at: built, age_s: 5, build_ms: 12, body}]))};
}

export async function mockSystem(page: Page) {
  await mockShell(page);
  await page.route('**/api/ideas/operations/board', r => r.fulfill(json({...BOARD_AI_ON, computed_at: iso(5_000)})));   // the shell's own read
  await page.route('**/api/ideas/view/system/*', r => r.fulfill(json(systemView(new URL(r.request().url()).pathname.split('/').pop() || ''))));
  await page.route('**/system/links', r => r.fulfill(json({items: [{name: 'Orchestrator', status: 'UP', ms: 12}], observed_at: iso(20_000)})));
  await page.route('**/api/ideas/strategy-register*', r => r.fulfill(json(REGISTER)));
  await page.route('**/ai/model', r => r.fulfill(json({state: 'loaded', checked_at: iso(30_000), models: [{name: 'qwen2.5:7b-instruct'}]})));
  await page.route('**/api/ideas/settings-overview', r => r.fulfill(json(SETTINGS)));   // the Dev board's settings read
}

export const PAGES: {name: string; path: string; when: Date | string | number; mock: (page: Page) => Promise<void>}[] = [
  {name: 'Dashboard', path: '/dashboard', when: DASH_AT, mock: async page => { await mockDashboard(page, MONITOR, DASH_PLAN as typeof PREMARKET_PLAN); await page.route('**/api/news*', r => r.fulfill(json(NEWS))); }},
  {name: 'Trades › Today', path: '/personal-trades', when: SHELL_NOW, mock: page => mockTrades(page)},
  {name: 'Trades › History', path: '/personal-trades?tab=history', when: SHELL_NOW, mock: page => mockTrades(page)},
  {name: 'Holdings', path: '/portfolio', when: SHELL_NOW, mock: page => mockTrades(page)},
  {name: 'Charts', path: '/chart', when: CHART_AT, mock: page => mockChart(page)},
  {name: 'News › India', path: '/news', when: SHELL_NOW, mock: async page => {
    await mockShell(page);
    await page.route('**/api/ideas/operations/board', r => r.fulfill(json(BOARD_AI_ON)));
    await page.route(u => /\/api\/broker\/news$/.test(u.pathname), r => r.fulfill(json(NEWS)));
  }},
  {name: 'News › World', path: '/news?tab=world', when: SHELL_NOW, mock: async page => {
    await mockShell(page);
    await page.route('**/api/ideas/operations/board', r => r.fulfill(json(BOARD_AI_ON)));
    await page.route(u => /\/api\/broker\/news$/.test(u.pathname), r => r.fulfill(json(NEWS)));
  }},
  ...['/backtesting', '/backtesting?tab=alert-review', '/backtesting?tab=test-day', '/backtesting?tab=setup-test', '/backtesting?tab=my-strategies', '/paper-ledger'].map(path => ({name: `Backtest ${path}`, path, when: SHELL_NOW, mock: async (page: Page) => {
    await mockShell(page);
    await page.route('**/api/ideas/backtest/families*', r => r.fulfill(json(FAMILIES)));
    await page.route(u => u.pathname.endsWith('/api/ideas/paper-ledger'), r => r.fulfill(json(PAPER(new URL(r.request().url()).searchParams.get('kind') || 'LIVE'))));
    await page.route(u => u.pathname.endsWith('/api/ideas/paper-today'), r => r.fulfill(json({status: 'OK', basis: 'PAPER', session: '2026-10-30', is_today: false, in_session: false, counts: {}, open: {count: 0}, closed: {count: 0}, rows: []})));   // T-3068
    await page.route('**/api/ideas/test-day/runs*', r => r.fulfill(json({days: ['2026-10-21'], runs: [], label: 'TEST / HISTORICAL REPLAY (SIMULATED)'})));
  }})),
  ...['/system', '/system?view=jobs', '/system?view=storage', '/system?view=kite', '/system?view=settings', '/system?tab=ai']
    .map(path => ({name: `System ${path}`, path, when: SHELL_NOW, mock: mockSystem})),
  // T-1645: the Desk is the React Desk (the framed one only at ?desk=old until the 26 Oct live check): an empty SIMULATED
  // monitor (no rows), every other Desk read left to the safety net (unavailable), as a quiet start of day
  {name: 'Desk', path: '/orchestrator', when: SHELL_NOW, mock: async page => {
    await mockShell(page);
    await page.route(u => u.pathname.endsWith('/api/ideas/monitor'), r => r.fulfill(json({alerts: [], active: [], queue: {items: []}, view: 'desk'})));
  }},
];

// the Development board (System › Dev board, this PC only): a full board of SIMULATED rows, as t629 mocks it
const BOARD_STATES = ['TODO', 'IN PROGRESS', 'IN REVIEW', 'READY TO DEPLOY', 'BLOCKED', 'DONE', 'UNKNOWN'];
const DEV_BOARD = {items: BOARD_STATES.flatMap(state => Array.from({length: 6}, (_, i) => ({id: `${state.replaceAll(' ', '-')}-${i + 1}`,
  title: `${state} task ${i + 1}`, owner: 'Claude', reviewer: 'Codex', priority: 'P2', state, category: 'TASK',
  reported_status: 'Fixture status. Review pending.', scope: 'Mock board row (SIMULATED).'}))), task_count: 42, done_count: 6,
  source: 'fixture', updated_at: iso(60_000), completion_basis: 'fixture'};

/** Views the T-1473 list does not hold yet (T-1513 sweeps them too). */
export const MORE_VIEWS: typeof PAGES = [
  {name: 'System › Dev board', path: '/development', when: SHELL_NOW, mock: async page => {
    await mockSystem(page);
    await page.route('**/development/board', r => r.fulfill(json(DEV_BOARD)));
    await page.route('**/development/summary', r => r.fulfill(json(DEV_BOARD)));
    // T-2444: an opened ticket reads its full row (?ticket=<id>)
    await page.route('**/development/board?ticket=*', r => {
      const id = new URL(r.request().url()).searchParams.get('ticket');
      return r.fulfill(json({item: DEV_BOARD.items.find(row => row.id === id) || null}));
    });
  }},
];
