// SIMULATED fixture of GET /api/ideas/operations/board (schema mm.operations_board.v1, core/orchestrator/ops_board.py), shared
// by the vitest (tests/t1217-ai-board-model.test.ts) and the Playwright specs (t1217-ai-board, t1223-news-under-ai).
// Every number is made up. The market-data card is DEGRADING (the server's verdict, with its reason); the AI section
// comes in two forms: AI on (AIAD answered) and AI off (the T-1172 on-demand profile, UNAVAILABLE).
export const BOARD_AT = '2026-10-22T05:30:00Z';   // 11:00 IST, Thursday 22 Oct 2026

const hourly = (base: number) => Array.from({length: 24}, (_, h) => (h < 3 ? null : base + ((h * 7) % 11)));

const card = (id: string, label: string, service: string, over: Record<string, unknown> = {}) => ({
  id, label, service, health: 'OK', degrading: false, degrading_reasons: [] as string[],
  p50_ms: 42, p95_ms: 180, rate_5xx: 0, throughput_per_min: 12.5, freshness: null,
  cpu_percent: 3.2, rss_bytes: 210 * 1024 ** 2, restarts_24h: 0, batch_failures_24h: null,
  sparkline: hourly(40), sparkline_metric: 'mean_ms per hour, last 24 h', sparkline_detail: [],
  baseline: {days: 7, sample_size: 900, p95_ms: 170, rate_5xx: 0}, baseline_comparable: true, window: 'last hour', ...over,
});

const AI_CARD_ON = {id: 'ai', label: 'AI', service: 'AI service', health: 'OK', degrading: false, degrading_reasons: [],
  baseline_comparable: false, p50_ms: 2100, p95_ms: 6400, error_rate: 0.02, requests_24h: 96, throughput_per_min: 0.067,
  sparkline: [], window: 'last 24 hours'};
const AI_CARD_OFF = {id: 'ai', label: 'AI', service: 'AI service', health: 'UNAVAILABLE', degrading: false, degrading_reasons: [],
  message: 'AI is off (on demand; trading never waits on it)', sparkline: []};

const cards = (aiCard: Record<string, unknown>) => [
  card('ideas', 'Ideas', 'ORCHESTRATOR', {freshness: {age_seconds: 40, budget_seconds: 300, market_trading: true, over_budget: false}, restarts_24h: 1}),
  // T-1473: as live 24 Oct, the capture worker has no request latency, so its card line falls back to the service
  card('collector', 'Collector', 'SIGNAL_ENGINE', {p50_ms: null, p95_ms: null, cpu_percent: null, rss_bytes: null, restarts_24h: null}),
  card('market-data', 'Market data', 'INSIGHT_DATA', {health: 'WARN', degrading: true, p95_ms: 920,
    degrading_reasons: ['slow: p95 0.92 s vs usual 0.31 s (over 1.5x the 7-day same-hour baseline)'],
    freshness: {age_seconds: 95, budget_seconds: 60, market_trading: true, over_budget: true}}),
  card('broker', 'Broker', 'SERVER', {p95_ms: 1500, rss_bytes: 1.4 * 1024 ** 3}),
  card('trades', 'Trades', 'TRACKER'),
  card('jobs', 'Jobs', 'BATCH_SCHEDULER', {batch_failures_24h: 2, health: 'WARN', p50_ms: null, p95_ms: null}),
  aiCard,
  card('web', 'Web', 'CLIENT', {health: 'FAULT', throughput_per_min: 0, sparkline: Array(24).fill(null), baseline_comparable: false}),
];

const header = {
  overall: 'DEGRADED', degrading: ['market-data'], market_session: 'OPEN', market_open: true,
  kite_usage: {status: 'NEAR_LIMIT', families: {quote: {requests_last_hour: 2400}, historical: {requests_last_hour: 310}}},
  watchdog: {status: 'OK', observed_at: '2026-10-22T05:29:20Z', age_seconds: 40, reason: null},
  incidents_today: {status: 'WARN', count: 2, needs_human: 1, latest: [{title: 'Insight data restarted (fixture)', at: '2026-10-22T04:12:00Z', needs_human: true}]},
  // T-2509: the two server-built header facts (core/ideas/header_facts.py), shaped as served
  readiness: {state: 'READY', count: 0, watch_count: 1, worst: {id: 'data', words: 'Capture gap: newest tick 90 s old (limit 60 s)', fix_href: '/system?view=services'},
    items: [
      {id: 'kite', title: 'Kite login', level: 'info', words: 'Kite OK until 06:00', fix_href: '/system?view=kite', valid_until: '2026-10-23T06:00:00+05:30'},
      {id: 'ban', title: 'F&O ban list', level: 'info', words: 'Ban list loaded (2 names)', fix_href: '/system?view=services'},
      {id: 'cal', title: 'Session calendar', level: 'info', words: 'Calendar verified: a trading day', fix_href: '/system?view=services'},
      {id: 'data', title: "Today's data", level: 'watch', words: 'Capture gap: newest tick 90 s old (limit 60 s)', fix_href: '/system?view=services'},
      {id: 'services', title: 'Services', level: 'info', words: 'All services answering', fix_href: '/system?view=services'},
      {id: 'jobs', title: 'Nightly jobs', level: 'info', words: 'Nightly jobs fine', fix_href: '/system?view=services'},
    ]},
  data: {prices_age_seconds: 90, budget_seconds: 60, capture: 'GAP', capture_reason: 'newest tick 90 s old (limit 60 s)', as_of: '2026-10-22T05:29:50Z', market_open: true},
};

const AI_ON = {
  state: 'OK', fetched_at: '2026-10-22T05:29:50Z',
  runtime: {state: 'READY', loaded: ['qwen2.5:7b-instruct'], installed: ['qwen2.5:7b-instruct', 'qwen2.5:14b'],
    gpus: [{name: 'RTX 5070', vram_total: 12 * 1024 ** 3, vram_free: 4.5 * 1024 ** 3, utilization_percent: 37}],
    admission: {'market/explain': {action: 'run_local', model_id: 'qwen2.5:7b-instruct'}}},
  queue: {queued: 1, running: 1, by_status: {queued: 1, running: 1, expired: 0}, window_seconds: 3600},
  requests: {window_days: 7, total: 512, by_day: [], by_client: [],
    by_task: [{task: 'market/answer_question', count: 41, by_status: {ok: 39, error: 2}}, {task: 'knowledge/intake', count: 12, by_status: {ok: 12}}]},
  latency: {window_hours: 24, sample_size: 80, p50_seconds: 2.1, p95_seconds: 6.4},
  errors: {window_hours: 24, requests: 96, errors: 2, error_rate: 0.0208, timeouts_expired_jobs: 0},
  usefulness: {ratings: {state: 'NOT_RECORDED', count: 0, note: 'No usefulness rating is collected yet; the validator pass rate is shown instead.'},
    validation: {window_days: 7, judged: 50, passed: 44, pass_rate: 0.88,
      by_task: [{task: 'market_explain', runs: 50, validated_pass: 44, validated_fail: 6, pass_rate: 0.88}]}},
  knowledge: {state: 'OK', documents: 1840, chunks: 9120, indexed_today: 64, last_ingest_at: '2026-10-22T05:28:00Z',
    last_ingest_age_seconds: 120, source_types: ['news', 'market_event', 'orchestrator_evidence'],
    index: {engine: 'FTS5 BM25 + hashed token vectors (CPU; no learned embedding model)', device: 'cpu', fts_enabled: true,
      newest_document_at: '2026-10-22T05:20:00Z', last_refresh_at: '2026-10-21T11:05:00Z', last_refresh_status: 'OK', last_refresh_seconds: 1.4, last_refresh_fixed: 0}},
  retrieval: {window_days: 7, answers: 12, with_sources: 5, latest: [{at: '2026-10-22T05:10:00Z',
    sources: [{title: 'SIMULATED Ltd wins order', published_at: '2026-10-21T09:00:00Z', source_type: 'news'}]}]},
  jobs: [{id: 'aiad-knowledge-intake', name: 'Decision evidence intake', status: 'OK', last_run_at: '2026-10-22T05:28:00Z', interval_seconds: 120}],
};

const AI_OFF = {state: 'UNAVAILABLE', message: 'AI is off (on demand; trading never waits on it)',
  reason: 'AI service unreachable: ConnectError'};

const board = (ai: Record<string, unknown>, aiCard: Record<string, unknown>) => ({
  schema: 'mm.operations_board.v1', computed_at: BOARD_AT, read_only: true, cache_ttl_seconds: 10, cache_age_seconds: 2, refreshing: false,
  header, cards: cards(aiCard), ai,
  thresholds: {degrading_ratio: 1.5, baseline_days: 7, min_samples: 30}, sources: {},
});

export const BOARD_AI_ON = board(AI_ON, AI_CARD_ON);
export const BOARD_AI_OFF = board(AI_OFF, AI_CARD_OFF);

/** Two SIMULATED stories (one with India context) for the News page. */
export const NEWS_BODY = {
  items: [
    {id: 'n1', title: 'Rates and currency update (fixture)', url: 'https://publisher.test/rates', source: 'Google News RSS | The Economic Times',
      publishedAt: '2026-10-22T04:30:00Z', region: 'IN', description: 'SIMULATED story.', tickers: ['RELIANCE'],
      indiaImpact: [{channel: 'Rates / currency / capital flows', interpretation: 'fixture'}], verification: {sourceCount: 3}},
    {id: 'n2', title: 'Global markets steady (fixture)', url: 'https://publisher.test/global', source: 'Wire | Publisher',
      publishedAt: '2026-10-22T03:00:00Z', region: 'Global', verification: {sourceCount: 1}},
    {id: 'n3', title: 'Oil inventories (fixture)', url: 'https://publisher.test/oil', source: 'Wire | Publisher',
      publishedAt: '2026-10-22T05:00:00Z', region: 'Global', verification: {sourceCount: 1}},
  ],
  total: 3, page: {hasMore: false, nextOffset: null},
  ingestion: {sourceCount: 4, activeSources: 7, sourcesCompleted: 7, refreshing: false}, fetchedAt: '2026-10-22T05:29:00Z',
};
