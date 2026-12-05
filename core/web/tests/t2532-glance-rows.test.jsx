// T-2532 (owner 31 Oct, multiple choice "Rows of sentences": the System and Backtest cards were lists of
// "label · full sentence" rows): the guard. Every card face of the ten views (System › Health, Kite and accounts, Services
// and jobs, Storage and settings, AI; Research › Idea types, Paper, Tuning, Test a day, My strategies) is rendered on
// SIMULATED fixture reads, with only the page template mocked so a card shows its face (chip, body, "more" part and
// foot); the markup is parsed and the words of each element's OWN text are counted (a run with a letter or digit is a
// word, "·" is not). No element may hold more than LAYOUT.glanceWords (core/config/ui/layout.json): a short label and a
// short answer, the sentence one click away in the drawer (components/ui/GlanceRows). Form controls (option, select,
// textarea) and the content of a closed <details> are not on the face; drawers are not rendered until opened.
// Fails on the old code: "Kite login needed: the token has expired" (7 words) was a Health row's state, and every view
// had longer lines. A second test checks that the sentences moved off the faces are still one click away (each glance
// row's sentence is its tooltip and its drawer body).
import {beforeAll, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {LAYOUT} from '../lib/ui-layout.js';

const F = vi.hoisted(() => ({}));
const read = vi.hoisted(() => data => ({data, isError: false, isPending: false, isFetched: true, isFetching: false, status: 'success',
  dataUpdatedAt: 1, error: null, refetch: () => {}, reload: () => {}}));

// the page template draws each card's face only: chip, body, the "more" part and the foot (no KPI strip, no drawer)
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  PageLayout: ({cards = [], children}) => <div>{cards.map(c => <section key={c.id} data-card={c.id}>{c.chip}
    {c.state === 'na' ? null : c.body}{c.full}<footer>{c.footer}</footer></section>)}{children}</div>}));
vi.mock('next/dynamic', () => ({default: () => function Later() { return null; }}));
vi.mock('@/hooks/useOpsBoard', () => ({useOpsBoard: sel => read(sel ? sel(F.board) : F.board)}));
vi.mock('@/hooks/useSystem', () => ({
  useBrokerAccounts: () => read(F.accounts), useKiteStatus: () => read(F.kite), useSettingsOverview: () => read({settings: []}),
  useIdeasHealth: () => read(null),
}));
// each System tab's one prepared read, its parts from the SIMULATED bodies below
vi.mock('@/hooks/useSystemView', async (orig) => {
  const {viewOf} = await import('./support/system-view');
  const parts = {health: () => ({board: F.board, jobs: F.batch, storage: F.storage, collection: F.collection, reliability: F.reliability, restarts: {}}),
    jobs: () => ({jobs: F.batch, server_jobs: F.overview}), storage: () => ({storage: F.storage}), kite: () => ({board: F.board}),
    settings: () => ({settings: {settings: []}, jobs: F.batch}),
    // owner 12 Nov 2026: Research › Idea types' Winning now card reads System › Strategies (the lane under the stress model)
    strategies: () => ({strategies: {performance: {status: 'ok', label: 'post-initial-tuning comparison', strategies: [],
      experiments: [{name: 'execution portfolio (SIMULATED)', results: [{name: 'router stress plan', trades: 746, net: -183165, win: 0.48, pf: 0.82}]}]},
      maturity: {status: 'ok', groups: [{maturity: 'EXPERIMENTAL', scenarios: [{id: 'S2', enabled: true}]}]}}})};
  return {...(await orig()), useSystemView: name => viewOf(parts[name]())};
});
vi.mock('@/hooks/query-core', async (orig) => ({...(await orig()), useServedSchedule: () => F.schedule}));
vi.mock('@/hooks/useServiceRestart', () => ({useRestartState: () => read({}), useRequestRestart: () => ({mutate() {}, isPending: false})}));
vi.mock('@/lib/shell-session', async (orig) => ({...(await orig()), useShellSession: () => null}));
vi.mock('@/hooks/useAiModel', () => ({useAiModel: () => read(F.model), useStartAi: () => ({mutate() {}, isPending: false, error: null})}));
vi.mock('@/hooks/usePaperLedger', () => ({usePaperLedger: () => read(F.paper), usePaperToday: () => ({data: undefined}), usePaperScorecard: () => ({data: undefined}), usePaperCapital: () => ({data: undefined})}));   // owner 19 Nov 2026: its own test is paper-capital.test.jsx
vi.mock('@/hooks/usePerformance', () => ({usePerformance: () => read(F.performance), useResearchSummary: () => read(F.summary)}));   // T-2642
vi.mock('@/components/backtesting/ResearchLoop', () => ({useResearchLoopCard: () => null, postAction: async () => ({})}));   // T-2733 (own test)
vi.mock('@/hooks/useTestMode', () => ({useTestMode: () => ({status: null})}));
vi.mock('@/hooks/useUserStrategies', () => ({useStrategyCatalogue: () => read(F.catalogue), useUserStrategies: () => read(F.strategies),
  useUserStrategyResults: () => read(F.runs), useSaveStrategy: () => ({mutateAsync: async () => ({}), isPending: false, error: null}),
  useSetStrategyActive: () => ({mutate() {}, isPending: false, error: null}), StrategyRefused: class extends Error {}}));
vi.mock('@/lib/app-access', async (orig) => ({...(await orig()), useOnThisPc: () => true}));
vi.mock('@tanstack/react-query', async (orig) => ({...(await orig()), useQueryClient: () => ({invalidateQueries: async () => {}}), useQuery: ({queryKey}) => {
  const key = queryKey.join('/');
  return read(/flaws/.test(key) ? F.flaws : /test-day-runs/.test(key) ? F.testDay : /backtest-view\/(families|run)/.test(key) ? F.view
    : /backtest-view\/my-strategies/.test(key) ? F.mine : /backtest-view\/research-rules/.test(key) ? F.research : undefined);
}}));

import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';
import STORAGE from './fixtures/t1516-storage-view.json';
import {servedReadiness} from './support/served-readiness.js';
import {codesOnScreen} from './support/system-view';
import {configContext} from './support/config-context.js';
import {BOARD_AI_ON} from './e2e/support/ops-board-fixture';
import {REGISTER} from './e2e/support/strategy-register-fixture';

// ── SIMULATED reads (the shapes of the server answers; the words the owner's 31 Oct screenshots showed) ──────────────
const fam = (status, pct, peak) => ({status, limit_per_second: 1, target_per_second: 0.8,
  last_minute: {requests: 20, per_second: pct / 100, percent_of_limit: pct, longest_wait_s: 0},
  busiest_minute_last_hour: {requests: 30, per_second: peak / 100, percent_of_limit: peak}});
F.board = {...BOARD_LIVE, ai: BOARD_AI_ON.ai,
  header: {...BOARD_LIVE.header, readiness: servedReadiness({
    kite: {level: 'act', words: 'Kite login needed: the token has expired', glance: 'Log in', state: 'expired'},
    cal: {words: 'Calendar verified: weekend · next session Mon 2 Nov', glance: 'Opens Mon 2 Nov'},
    market: {words: 'Market closed: last update 23 h 49 min ago; nothing new until the next session', glance: 'Closed · 23 h'},
    cash: {words: 'First margins read 09:00 on Fri 30 Oct (the last session)', glance: 'Read 09:00 Fri'},
    rec: {words: 'No session today (weekend or exchange holiday): no recording expected', glance: 'Not expected'},
    data: {words: 'Capture resting until the morning start', glance: 'Resting'}}),
  kite_usage: {status: 'OK', families: {quote: fam('OK', 12, 30), historical: fam('OK', 4, 10), other: fam('OK', 1, 2)}}},
  slow: {enabled: true, incidents: 0, samples: {page_views_day: 76}, items: [{kind: 'page', id: '/research', label: 'Research',
    p95_ms: 7100, incident: false, text: 'Research: Families answers in 7.1 s (budget 500 ms) · last 24 h, 76 requests (service 6, browser 65, other 5)'}]}};
F.storage = STORAGE;
F.batch = {observed_at: '2026-10-30T12:30:00+00:00',
  jobs: [{job: 'market_events', session: '2026-10-30', status: 'FAILED', attempts: 2, reason: 'exit code 2', started_at: '2026-10-30T10:30:00+00:00',
    finished_at: '2026-10-30T10:31:00+00:00', next_attempt_at: '2026-10-30T13:00:00+00:00', retry_stopped: false},
  {job: 'backtest_run', session: '2026-10-30', status: 'SUCCESS', started_at: '2026-10-30T10:32:00+00:00', finished_at: '2026-10-30T11:48:00+00:00'}],
  ban_list: {session: '2026-10-30', trading_day: true, loaded: true},
  alerts: [{severity: 'INCIDENT', kind: 'BATCH_JOB_FAILED', job: 'market_events', at: '2026-10-30T10:31:00+00:00', reason: 'exit code 2'}],
  chain: {session: '2026-10-30', done: true, finished_at: '2026-10-30T12:40:00+00:00', counts: {ok: 1}, jobs: [{job: 'market_events'}, {job: 'backtest_run'}],
    failed: ['market_events'], close_line: 'Machine can close at ~18:10 IST once the backups finish.'}};
F.overview = {jobs: [{id: 'aiad-news', name: 'Market news collection', owner: 'ai / News', status: 'SUCCESS', interval_seconds: 900,
  last_run_at: '2026-10-30T12:15:00+00:00', duration_ms: 4200, coverage: 'Every 15 min.'}]};
// T-2603: the memory line on each service card (the reliability read's memory measure) stays a few words on the face
F.reliability = {day: '2026-10-30', measures: [{id: 'memory', status: 'measured', level: 'watch', limits: {warn_pct: 75, growth_mb_per_hour: 50},
  services: [{service: 'ideas', now_mb: 1331.2, limit_mb: 4096, high_mb: 1400, day_start_mb: 432, day_start_at: '2026-10-30T03:40:00+00:00',
    since_start_mb: 899.2, since_at: '2026-10-29T03:40:00+00:00', per_hour_mb: 37.5, level: 'watch', why: ['above_limit_share']}]}]};
F.collection = {computed_at: '2026-10-31T09:30:00+00:00', phase: 'closed', phase_text: 'Market closed: the last good data', level: 'check',
  headline: 'Check: Ticks (tick tape) has a gap', window: {sessions: 20, from: '2026-10-01', to: '2026-10-30'},
  datasets: [{id: 'ticks', label: 'Ticks (tick tape)', sessions: 10, count_basis: 'held', first_session: '2026-10-15', newest_session: '2026-10-30',
    gaps: ['2026-10-21'], word: '1 gap', tone: 'check', text: 'missing Wed 21 Oct in the last 10 sessions'}],
  ticks: {state: 'last_good', session: '2026-10-30', label: 'today', accepted: 0, rejected: 0, reasons: []}};
F.schedule = configContext().schedule;
F.kite = {hasApiKey: true, connected: false, hasAccessToken: false, apiKeyHint: 'abcd…'};
F.accounts = [{id: 'a1', nickname: 'Zerodha Primary', broker: 'zerodha', mcpServer: 'https://mcp.kite.trade/sse', isActive: true}];
F.model = {state: 'unavailable', checked_at: '2026-10-31T09:30:00+00:00', models: []};
const win = (rs, enough = true) => ({trades: 400, expectancy_rs: rs, t1_rate: 0.5, sessions: 20, enough});
const fam2 = (family, side, rs, extra = {}) => ({family, side, trades: 1000, cells: 4, expectancy_rs: rs, t1_rate: 0.5, from_session: '2016-10-18',
  to_session: '2024-04-23', certification: 'NOT_CERTIFIED', examples: {wins: [], losses: []}, by_regime: [], recent: {last_20: win(-351.3, false), last_60: win(-610.9)}, ...extra});
F.families = {state: 'OLDER_VERSION', judged_exit: 'managed exit', run: {finished_at: '2026-10-30T17:15:09Z'},
  freshness: {state: 'CURRENT', stale: false, covered_through: '2026-10-30'}, basis: 'Replay data, not live results.',
  recent: {state: 'OK', windows: {20: {sessions: 20}, 60: {sessions: 60}}},
  families: [fam2('STAGED_BREAKOUT', 'CE', -153.4), fam2('STAGED_BREAKDOWN', 'PE', 71)],
  closest_to_certified: {state: 'OK', current: false, thresholds: {trades: 200, sessions: 40, t_stat: 3, fdr_q: 0.1, holdout_trades: 200},
    basis: 'Measured on the development data of the newest run; the holdout is scored once.',
    cells: [{family: 'STAGED_BREAKDOWN', side: 'PE', layer: 'L1', rank: 1, evidence: 'MODELLED', status: 'DEVELOPMENT_FAIL', failing: 3,
      checks: [{id: 'trades', label: 'Trades', kind: 'count', have: 150, need: 200}, {id: 'net', label: 'Net per trade', kind: 'rupees', have: 12, need: 25},
        {id: 'p', label: 'Day-by-day t-score', kind: 'p', have: 1.234, need: 3}]}]}};
const cell = (family, split, n, status) => ({family, rule_version: 'r1', gate_verdict: 'HOLD', split, status, n, min_n: 30, hits: Math.round(n / 2),
  hit_rate: status === 'OK' ? 0.57 : null, hit_rate_ci: status === 'OK' ? [0.44, 0.7] : null, ci_level: 0.95, break_even_after_costs: 0.54,
  expectancy_r: {n, mean: status === 'OK' ? 0.23 : null}});
const recent = {weeks: 4, since: '2026-10-02', calls: 899, entered: 899, priced: 514, net_rupees_1_lot_total: -127271.17,
  score: {status: 'OK', n: 820, min_n: 30, hits: 365, hit_rate: 0.4451, hit_rate_ci: [0.41, 0.48], ci_level: 0.95, break_even_after_costs: 0.6357, expectancy_r: {mean: -0.1064}}};
F.paper = {status: 'OK', min_n: 30, live_rows: 120, sessions: ['2026-10-29', '2026-10-30'], runs: [{built_at: '2026-10-30T10:53:22Z'}], recent,
  cells: [cell('BREAKOUT', 'development', 7, 'INSUFFICIENT_SAMPLE'), cell('INTRADAY_BREAKDOWN', 'development', 54, 'OK')]};
// T-2642: the Performance section (one judged and one small idea type, a check comparison, a weekly summary)
const prow = (family, status, closed) => ({family, side: 'BUY', kind: 'OPTION', status, signals: closed + 9, triggered: closed + 2, closed,
  wins: Math.round(closed / 2), losses: closed - Math.round(closed / 2), win_rate: status === 'OK' ? 0.45 : null, break_even_win_rate: 0.44,
  expectancy_r: status === 'OK' ? 0.12 : null, expectancy_r_ci: status === 'OK' ? [-0.05, 0.3] : null, profit_factor: status === 'OK' ? 1.2 : null,
  max_drawdown_r: 4.5, max_drawdown_session_r: 3, cost_r_sum: 2.1, net_r_sum: 3.7, sample: status === 'OK' ? 'enough to judge' : 'too few to judge (n=4, needs 30)',
  by_regime: {RANGE: {closed: 10, expectancy_r: null}}});
F.performance = {status: 'OK', note: 'Decision support only.', blocks: {PAPER_LIVE: {by_type: [prow('STAGED_BREAKOUT', 'OK', 31), prow('STAGED_BREAKDOWN', 'INSUFFICIENT_SAMPLE', 4)],
  incremental: [{family: 'ALL', confirmation: 'loss_filter:market_agrees', base: {n: 35, mean_net_r: 0.05}, passed: {n: 31, mean_net_r: 0.2},
    failed: {n: 4, mean_net_r: null, sample: 'too few to judge (n=4, needs 30)'}, delta_mean_net_r: 0.15}]},
  REPLAY: {status: 'UNAVAILABLE', reason: 'no REPLAY run stored'}, MODELLED_BACKTEST: {status: 'OK', families: [{}]}}};
F.summary = {status: 'OK', kind: 'daily', period: '2026-10-30', ideas: 40, overall: {closed: 12}, counts_by_stage: {STOP_HIT: 6, TARGET_HIT: 2},
  top_types: [], top_types_note: 'no idea type has 30 closed paper ideas yet: too few to judge',
  top_failures: [{code: 'FALSE_BREAKOUT', plain: 'false breakout: stopped soon after the entry, never really in favour', count: 3}],
  regime_failures: {RANGE: {losses: 4}}, drift: [], changes: {improved: [], deteriorated: []}};
F.flaws = {status: 'OK', label: 'PAPER / SIMULATED', sessions: ['2026-10-26', '2026-10-30'], chains: 100,
  multiple_comparisons: 'Thirteen flaws are tested at once, so one of them may look real by chance alone.', note: 'Recorded sessions only; nothing changes a live rule.',
  tags: [{tag: 'WICK_ACTIVATION', kind: 'TUNABLE', meaning: 'the entry bar only poked through the recent range and closed back inside it',
    chains: {TAGGED: 35, CLEAR: 63, UNAVAILABLE: 2},
    unavailable_reasons: [{n: 1, reason: 'the 2026-10-26 1-minute bars of GRWRHITECH are not archived (job minute_history)'}],
    tagged: {n: 100, hits: 35, stops: 33, expired: 32, status: 'OK', hit_rate: 0.35, hit_rate_ci: [0.26, 0.45], ci_level: 0.95, net_rupees_1_lot: -42138},
    untagged: {n: 12, hits: 5, stops: 7, expired: 0, status: 'INSUFFICIENT', min_n: 30}}]};
F.testDay = {configured: true, label: 'TEST / HISTORICAL REPLAY (SIMULATED)', freeze: {held: false, start: '08:15', end: '15:45'}, days: ['2026-10-26'],
  runs: [{run_id: 'r1', session: '2026-10-26', state: 'FAILED', error: 'MemoryError'},
    {run_id: 'r2', session: '2026-10-23', state: 'DONE', window: {from: '09:15', to: '15:30'}, summary: {alerts: 3, watch_only: 2, status: 'CLEAR'}}]};
const SPEC = {name: 'EMA cross', instrument: 'NIFTY 50', direction: 'CE', timeframe: '5m', entry_from: '09:30', entry_until: '14:30', exit_by: '15:10',
  stop_atr: 1, target_r: 1.5, conditions: [{kind: 'compare_indicator', left: {indicator: 'close'}, op: 'crosses_above', right: {indicator: 'ema', length: 21}}]};
F.catalogue = {label: 'RESEARCH · USER STRATEGY · replay on development data only · never an alert or a trade · UNPROVEN',
  indicators: [{id: 'close', label: 'Close price', scale: 'price', params: {}}, {id: 'ema', label: 'EMA', scale: 'price', params: {length: [9, 21]}}],
  comparators: ['>', '<', 'crosses_above'], condition_kinds: ['compare_value', 'compare_indicator'], instruments: ['NIFTY 50'], directions: ['CE', 'PE'],
  timeframes: ['5m'], session: {earliest_entry: '09:20', latest_entry: '15:00', latest_exit: '15:20'}, stop_atr: [0.5, 3], target_r: [0.5, 4],
  max_active: 5, max_conditions: 5};
F.strategies = {label: F.catalogue.label, active: 1, max_active: 5, strategies: [{strategy_id: 'usr_1', active: true, label: F.catalogue.label,
  latest: {version: 1, name: 'EMA cross', spec: SPEC, created_at: '2026-10-21T18:00:00+00:00'},
  versions: [{version: 1, name: 'EMA cross', spec: SPEC, created_at: '2026-10-21T18:00:00+00:00'}]}]};
F.runs = {runs: [{run_id: 'usr_1-2026-10-21', strategy_id: 'usr_1', version: 1, night: '2026-10-21', status: 'COMPLETE',
  result: {trades: 42, sessions: 42, target_rate: 0.4762, mean_r: 0.19, mean_r_ci95: [-0.12, 0.51], basis: 'UNDERLYING ONLY · gross R',
    split: {development: ['2025-11-03', '2026-07-31'], development_sessions: 180, holdout_sessions_excluded: 60}}}]};
F.register = REGISTER;
// T-3273: the Backtest page's prepared reads (GET /api/ideas/backtest/view/<tab>), built from the fixtures above
const GRADE = {grade: 'NO EDGE', basis: 'no plain-buying control for this idea type: graded on its own result after costs', missing: ['after-cost result above zero']};
const RUN = {backtest: {state: 'OLDER_VERSION', finished_at: '2026-10-30T17:15:09Z', freshness: F.families.freshness}, research: {state: 'OK', built_at: '2026-10-30T17:40:00Z', session: '2026-10-30', failed: 0, waiting: 0}};
F.view = {tab: 'families', run: RUN, parts: {}, rebuilding: [], families: {state: 'OLDER_VERSION', judged_exit: 'managed exit', basis: F.families.basis,
  rows: F.families.families.map(f => ({...f, key: `${f.family}-${f.side}`, kind: 'LONG_RUN', grade: GRADE, register: REGISTER.families.find(r => r.family === f.family) || null})),
  untested: REGISTER.families.filter(r => !['STAGED_BREAKOUT', 'STAGED_BREAKDOWN'].includes(r.family)),
  drawer: {closest_to_certified: F.families.closest_to_certified, owner_review: [], stages: {types: [], rule: ''}}}};
F.mine = {tab: 'my-strategies', run: RUN, parts: {}, rebuilding: [], my_day: {session: null},
  my_strategies: {line: 'My strategy, not proven: its grade says what the evidence found', strategies: [{id: 'a', name: 'Stock breakout EMA 45', family: 'MY_A',
    enabled: true, grade: 'NO EDGE', grade_label: 'No edge yet: loses after costs everywhere', direction: 'breakout', universe: 'stock', timeframe_minutes: 45,
    average: 'EMA', fast: 9, slow: 20, evidence: 'Setup tuning, tuned', backtest: {net_r: -0.025, trades: 10649}, forward: null, today: 0}]}};
F.research = {tab: 'research-rules', run: RUN, parts: {}, rebuilding: [], research_rules: {state: 'OK', label: 'RESEARCH · NOT CERTIFIED', session: '2026-10-30',
  minutes: 2.1, tries_counted: 2123, tier_basis: 'tiers', fired: [], market_cells: [], rules: [{name: 'FLAG_POLE', title: 'Bull and bear flag, day candles', state: 'OK',
    registered: '2026-11-08', tiers: {bull: {tier: 'NO EDGE', primary: {n: 465, mean: -0.154, t: -1.38}, forward: {n: 0}, neighbours_positive: '0/2', reasons: ['not mean>0']}}}]}};

const CONFIG = {machine: {role: 'live'}, kiteRedirect: {url: 'http://127.0.0.1:4000/kite-callback', source: 'MARKETMIND_KITE_REDIRECT_URL (environment)'}};

/** The views, each as the System / Backtest route draws it (T-3273: the rebuilt Backtest tabs and its Details drawer). */
const VIEWS = {
  // T-3409: three System pages (Jobs joined Health; Strategies, Settings and Storage are Setup) and the AI page
  'System › Health': async () => { const V = (await import('../components/system/HealthView.jsx')).default; return <V />; },
  'System › Settings': async () => {
    const V = (await import('../components/system/SetupView.jsx')).default;
    const {QueryClient, QueryClientProvider} = await import('@tanstack/react-query');
    return <QueryClientProvider client={new QueryClient()}><V /></QueryClientProvider>;
  },
  'System › Kite and accounts': async () => { const V = (await import('../components/system/KiteView.jsx')).default; return <V config={CONFIG} />; },
  'AI': async () => {
    const {AiPage} = await import('../components/ai/AiPage.tsx');
    const {QueryClient, QueryClientProvider} = await import('@tanstack/react-query');
    return <QueryClientProvider client={new QueryClient()}><AiPage /></QueryClientProvider>;
  },
  // T-3404: Results holds Idea types, My strategies and Research rules; Test holds Test a day (its cards here) and Test a setup
  'Research › Results': async () => { const V = (await import('../components/backtesting/ResultsTab.jsx')).default; return <V />; },
  'Research › Paper': async () => { const V = (await import('../components/paper-ledger/PaperBoard.jsx')).default; return <V />; },
  'Research › Test a day': async () => {
    const {useTestDayCards} = await import('../components/backtesting/BacktestTestDayRuns.jsx');
    const {PageLayout} = await import('@/components/ui');
    function TestDay() { return <PageLayout label="Research · Test" cards={useTestDayCards()} />; }
    return <TestDay />;
  },
  'Research › Details': async () => {
    const V = (await import('../components/backtesting/DetailsDrawer.jsx')).default;
    const {DrawerProvider} = await import('../components/ui/Drawer.tsx');
    return <DrawerProvider><section data-card="details"><V /></section></DrawerProvider>;
  },
};

// the ten views' module trees load here, not inside a test's 5 s: under the gate's load the first import alone took longer
beforeAll(() => Promise.all(Object.values(VIEWS).map(view => view())), 60_000);

// ── the parser: each element's own text on a card face ────────────────────────────────────────────────────────────
const VOID = new Set(['area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr']);
const OFF_FACE = new Set(['option', 'select', 'textarea', 'script', 'style', 'template']);
const decode = s => s.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&');
/** Words as the layout rule counts them: a run of non-space characters with a letter or a digit. */
const wordCount = text => text.split(/\s+/).filter(t => /[\p{L}\p{N}]/u.test(t)).length;

/** Every element inside a card face (section[data-card]) that is on screen, with its own text. */
function faceTexts(html) {
  const out = [];
  const stack = [];
  const re = /<!--[\s\S]*?-->|<(\/?)([a-zA-Z][\w-]*)((?:[^>"']|"[^"]*"|'[^']*')*)>|([^<]+)/g;
  let m;
  const close = el => { if (el.face && el.text.trim()) out.push({tag: el.tag, text: el.text.replace(/\s+/g, ' ').trim()}); };
  while ((m = re.exec(html))) {
    if (m[0].startsWith('<!--')) continue;
    if (m[4] !== undefined) { const top = stack[stack.length - 1]; if (top) top.text += decode(m[4]); continue; }
    const tag = m[2].toLowerCase();
    if (m[1]) {
      while (stack.length) { const el = stack.pop(); close(el); if (el.tag === tag) break; }
      continue;
    }
    if (VOID.has(tag) || /\/\s*$/.test(m[3])) continue;
    const parent = stack[stack.length - 1];
    const card = Boolean(parent?.card) || (tag === 'section' && /\sdata-card=/.test(m[3]));
    const hidden = Boolean(parent?.hidden) || OFF_FACE.has(tag) || (parent?.closedDetails && tag !== 'summary');
    stack.push({tag, text: '', card, hidden, face: card && !hidden, closedDetails: tag === 'details' && !/\sopen(?:=|\s|$)/.test(m[3])});
  }
  return out;
}

const render = async name => renderToStaticMarkup(await VIEWS[name]());

describe('T-2532 card faces are glance rows: no element on a System or Backtest card face says more than a few words', () => {
  it('the layout sets the limit (one config value)', () => {
    expect(LAYOUT.glanceWords).toBe(6);
  });

  it('the parser counts an element\'s own text and skips what is not on the face', () => {
    const html = '<section data-card="x"><p>Kite login needed: the token has expired</p><li><span>Kite</span> <b>Log in</b></li>'
      + '<select><option>a b c d e f g h</option></select><details><summary>Rule changes (2)</summary><p>one two three four five six seven</p></details></section>'
      + '<p>outside every card with many words in it here</p>';
    expect(faceTexts(html).map(e => [e.text, wordCount(e.text)])).toEqual([['Kite login needed: the token has expired', 7], ['Kite', 1], ['Log in', 2],
      ['Rule changes (2)', 3]]);
  });

  for (const name of Object.keys(VIEWS)) {
    it(`${name}: every face element holds at most ${LAYOUT.glanceWords} words`, async () => {
      const html = await render(name);
      const faces = faceTexts(html);
      expect(faces.length, `${name} drew no card face`).toBeGreaterThan(0);
      const long = faces.filter(e => wordCount(e.text) > LAYOUT.glanceWords).map(e => `<${e.tag}> ${e.text} (${wordCount(e.text)} words)`);
      expect(long).toEqual([]);
    });
  }
});

describe('T-2532 nothing is dropped: each moved sentence is one click away (the row\'s tooltip and drawer)', () => {
  const SENTENCES = {
    'System › Health': ['Kite login needed: the token has expired', 'Market closed: last update 23 h 49 min ago; nothing new until the next session',
      'No session today (weekend or exchange holiday): no recording expected', 'Research: Families answers in 7.1 s (budget 500 ms)',
      'Ticks today: 0 accepted, 0 rejected', 'Machine can close at ~18:10 IST once the backups finish.'],
    // UI refinement ST5: the stores and backups moved to Health; their sentence was asserted on Settings

    'System › Kite and accounts': ['Kite API use is under 80% of every limit', 'Portfolio analysis includes your mutual funds'],
    'Research › Results': ['no plain-buying control for this idea type: graded on its own result after costs; missing: after-cost result above zero',
      'Bull and bear flag, day candles — bull flag: no edge on development'],
    'Research › Test a day': ['2026-10-26 · failed · ran out of its memory allowance', 'Each trading day runs by itself after the close'],
    'Research › Details': ['This list comes from a test run for older rules.', 'the 2026-10-26 1-minute bars of GRWRHITECH are not archived',
      'With the flaw: 100 decided: 35 target 1 first', 'All conditions must hold on the same closed bar'],
  };
  const unescape = s => decode(s.replace(/&#x27;/g, "'"));
  for (const [name, list] of Object.entries(SENTENCES)) {
    it(`${name}: the sentences are in a glance row`, async () => {
      const html = unescape(await render(name));
      for (const s of list) expect(html, s).toContain(s);
      // a row that opens its sentence in the drawer (T-3273: the Tuning tab is gone; its flaws are in the Details drawer)
      expect(html).toMatch(/aria-haspopup="dialog"/);
    });
  }
});

// T-3274 (owner 8 Nov 2026, System rebuild): the System tabs show labels, numbers and one status word; no ticket number,
// ALL_CAPS code or file name on a face or in a tooltip (tests/support/system-view.js codesOnScreen)
describe('T-3274 the System tabs carry no codes on screen', () => {
  for (const name of Object.keys(VIEWS).filter(n => n.startsWith('System ›'))) {
    it(`${name}: no ticket number, ALL_CAPS code or file name`, async () => {
      expect(codesOnScreen(await render(name))).toEqual([]);
    });
  }
});
