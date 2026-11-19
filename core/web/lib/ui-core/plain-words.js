// T-1473 (owner, 23 Oct 21:00: "on UI we still have no understandable text, can we get them removed and put meaningful
// context instead"): the ONE place that turns internal codes, config file names and field names into words a trader
// reads. Web and Desk share this file: the web imports it (lib/plain-words.ts); the Desk loads it as /ui-core/plain-words.js
// (ui-kpi.js imports it; a module script in index.html hands it to the classic Desk scripts as MIA_PLAIN). A pure ES
// module like the rest of lib/ui-core (no DOM, no imports). Display only: it never changes a status value the server
// sends, a trading value or a rule; callers keep the raw code in a title tooltip (plain(s).title).
//
//   plainCode('NO_RECORDED_REPORTS')            -> 'no report yet'
//   plainText('risk.yaml option_quality.min_option_oi') -> 'risk settings: minimum option OI'
//   plain('UNCALIBRATED')                       -> {text: 'not yet tested on past data', title: 'UNCALIBRATED'}
//   internalTokens('Status NO_RECORDED_REPORTS') -> ['NO_RECORDED_REPORTS']   (what the UI sweeps forbid)
// Exact codes and field names -> what they mean for the trader. Keys are matched case-sensitively first, then in
// lower case. Anything not listed falls back to its own words (underscores to spaces, version suffix dropped).
export const CODES = {
  // statuses and states
  UNDERLYING_INVALIDATION: 'stop on the underlying hit',
  underlying_invalidation: 'stop on the underlying',
  NO_RECORDED_REPORTS: 'no report yet',
  WORKER_RUNNING: 'running',
  CONDITION_CLEARED: 'condition cleared',
  POSITION_CLOSED: 'position closed',   // T-1720 (T-1471): an alert that ended because its position closed
  HELD_BACKTEST: 'held back by the backtest check',
  PENDING_APPROVAL: 'waiting for your decision',
  INDEX_PLAN: 'index plan',
  INFO_ONLY: 'information only',
  ALERT_ONLY: 'alert only',
  NOT_ENTERED: 'not entered',
  T1_BEFORE_STOP: 'target 1 before the stop',
  STOP_FIRST: 'stop hit first',
  KITE_LIVE: 'live Kite data',
  // T-1943 / T-1944 (live 29 Oct: "KITE_CLOSED", "Orchestrator regime snapshot" on Home): where a fact came
  // from, in words (the source names the premarket-plan read model and the cards send)
  KITE_CLOSED: 'Kite, last values at the close',
  KITE_LAST_SESSION: 'Kite, last session',
  'Orchestrator regime snapshot': 'the market trend check',
  'Orchestrator session outcomes': 'idea results',
  'Orchestrator inbox': 'the 09:30 NIFTY plan',
  'GET /api/ideas/premarket-plan': 'the pre-market plan',
  'F&O ban list': 'NSE F&O ban list',
  MemoryError: 'ran out of its memory allowance',   // T-2080: a Test-a-day run's failure (status.json error)
  KITE_REST_POSITIONS: 'Kite positions snapshot (delayed)',
  NOT_MEASURED: 'not yet tested on past data',
  BELOW_MINIMUM_SAMPLE: 'too few trades',
  NOT_LISTED: 'not studied',
  MEASURED_BELOW_CHANCE: 'measured below chance',
  BELOW_CHANCE: 'below chance',
  ABOVE_CHANCE: 'above chance',
  AT_CHANCE: 'no better than chance',
  UNCALIBRATED: 'not yet tested on past data',
  UNVALIDATED: 'not yet confirmed from an official source',
  VALIDATED_BY_FIT: 'fitted on recorded data',   // T-3010: a pre-registered fit, holdout read once (not an official source)
  // P&L bases (the Trade Tracker labels every figure with how it was counted)
  SINCE_ENTRY_FILLS_FIFO_V1: 'counted from your own fills since entry, first in first out; before charges',
  TODAY_CARRY_AT_PREV_CLOSE_FILLS_FIFO_V1: "carried lots valued from yesterday's close, today's fills first in first out",
  TODAY_OPENED_TODAY_FILLS_FIFO_V1: "counted from today's own fills, first in first out",
  FILLS_FIFO_V1: 'counted from your own fills, first in first out',
  MIA_ESTIMATE_COSTS_YAML: 'estimated from the configured charge rates, not the broker contract note',
  TRACKER_PNL_CONTRACT_V1: 'version 1',   // shown as "Tracker P&L contract (version 1)"
  EXECUTED_ORDERS: 'per executed order',
  // idea families and strategies (their register ids)
  STAGED_BREAKOUT: 'staged breakout',
  STAGED_BREAKDOWN: 'staged breakdown',   // T-1512: the bearish (PE) twin of the staged breakout
  REPLAY_BREAKOUT: 'breakout (replayed days)',
  REPLAY_BREAKDOWN: 'breakdown (replayed days)',
  // T-1512: backtest-gate modes and verdict codes (risk.yaml backtest_gate.mode; settings_registry.yaml meaning)
  enforce_negative: 'holds back only ideas whose backtest loses money after costs',
  NEG_EXPECTANCY: 'loses money after costs in the backtest',
  allow_override: 'override allowed', backtest_gate: 'backtest gate', TREND_DOWN: 'trend down', TREND_UP: 'trend up',
  charges_today: "today's charges", staged_levels: 'staged levels',  INTRADAY_44EMA_PULLBACK: '44 EMA pullback (intraday)',
  POSITIONAL_FOLLOWUP: 'positional follow-up',
  S01_ORB: 'opening range breakout',
  // machine settings named in fix instructions
  MIA_KITE_REDIRECT_URL: 'the Kite redirect address setting',
  MARKETMIND_ROLE: 'the machine role setting',
  MIA_ROLE: 'the machine role setting',
  MIA_DEVELOPMENT_BOARD_ENABLED: 'the development board switch',
  // field and job names
  time_facts: 'time facts',
  run_local: 'runs on this PC',
  market_event: 'market events',
  orchestrator_evidence: 'Idea evidence',
  fetch_timeout_cancelled: 'timed out',
  // T-2177: why an AI request ended without an answer (AIAD operations summary, requests.by_task[].by_reason)
  answer_withheld: 'answer withheld (it used trade words)',
  answer_failed_checks: 'answer failed checks',
  answer_too_long: 'answer cut off (too long)',
  model_timeout: 'model too slow',
  model_busy: 'machine too busy for the model',
  model_down: 'model not running',
  model_off: 'asked while the AI was off',
  request_cancelled: 'stopped by the caller',
  request_rejected: 'request not accepted',
  service_error: 'unexpected error',
  unknown_reason: 'reason not recorded',
  backtest_run: 'backtest run',
  fetch_history: 'price history download',
  ban_list: 'F&O ban list',
  market_events: 'market events',
  minute_history: 'minute candles download',
  minute_history_data: 'minute candles',
  backtest_results: 'backtest results',
  instrument_token: 'Kite instrument id',
  stop_atr: 'stop distance (ATR multiple)',
  min_n: 'minimum sample',
  open_risk: 'open risk',
  closed_net: "today's closed trades",
  closed_today: "today's closed trades",
  net_today: 'net today',
  pnl_today: 'P&L today',
  kite_usage: 'Kite API use',
  given_back: 'given back from the best point',
  kept_pct: 'share of the best point kept',
  losses_in_a_row: 'losses in a row',
  current_stop: 'current stop',
  atm_strike: 'ATM strike',
  r_basis: 'R basis',
  stop_for_risk: 'stop used for R',
  exit_slip: 'exit slippage',
  time_stop: 'plan exit time',
  last_exit_ist: 'last exit time (IST)',
  minutes_before: 'reminder minutes before',
  quote_stale_seconds: 'quote stale after (seconds)',
  stale_after_seconds: 'stale after (seconds)',
  mis_square_off_ist: 'MIS square-off time (IST)',
  max_premium_chase_percent: 'maximum premium chase %',
  max_premium_chase_pct: 'maximum premium chase %',
  premium_chase: 'premium chase',
  min_override_chars: 'minimum reason length',
  fo_ban: 'F&O ban',
  non_overridable_checks: 'checks you cannot override',
  approval_quote: 'quote at approval',
  quote_vs_levels: 'quote against the levels',
  risk_gate_details: 'risk gate',
  risk_gate_mode: 'risk gate mode',
  backtest_gate_mode: 'backtest gate mode',
  rr_basis: 'reward-to-risk basis',
  min_risk_reward: 'minimum reward-to-risk',
  idea_sizing: 'idea sizing',
  gross_since_entry: 'gross since entry',
  charges_since_entry: 'charges since entry',
  net_since_entry: 'net since entry',
  expectancy_rs: 'average ₹ per trade after costs',
  from_session: 'first session', to_session: 'last session', covered_through: 'covered through', finished_at: 'finish time',
  OLDER_VERSION: 'built for older rules', INSUFFICIENT_SAMPLE: 'too few trades to judge', live_rows: 'live paper rows', built_at: 'build time',
  incidents_today: 'incidents today', indexed_today: 'items learned today', last_ingest_age_seconds: 'time since it last learned',
  pass_rate: 'answers that pass the checks', by_task: 'by task', p50_seconds: 'typical answer time', p95_seconds: 'slowest answers (1 in 20)',
  error_rate: 'error rate', vram_free: 'free GPU memory', constituents_quoted: 'stocks quoted', live_cash: 'Kite cash', risk_now: 'risk now',
  WALLS_CAVEAT: 'its OI-walls caveat', horizon_days: 'holding days', signal_params: 'signal settings', watch_only: 'watch only',
  FREEZE_START: 'change-freeze start', FREEZE_END: 'change-freeze end', MIA_TEST_MODE: 'the test-mode switch', batch_jobs: 'nightly jobs',
  BACKTEST_RESULTS_STALE: 'backtest results out of date', walls: 'OI walls', straddle: 'straddle', pressure: 'writer pressure',
  // service names on the System cards (operations board cards[].service)
  SIGNAL_ENGINE: 'live signal recorder', BATCH_SCHEDULER: 'nightly job scheduler', INSIGHT_DATA: 'market data service',
};
// T-1728 (T-1506): the raw single-word statuses in capitals a server or a model sends; plainText says them in words
// (lower case: a text is often one fragment of a sentence). STALE is not here: it is the T-1445 age chip. UNPROVEN and
// MODELLED are not rewritten (the texts that carry them already say it in words beside them, e.g. the Desk's
// "UNPROVEN · watch only · not proven yet"); no page may show them either (SCREEN_FORBIDDEN_SOURCE).
export const STATUS_WORDS = {UNAVAILABLE: 'not available', UNKNOWN: 'not known', UNVERIFIED: 'not verified'};
const STATUS_RX = new RegExp(String.raw`\b(?:${Object.keys(STATUS_WORDS).join('|')})\b`, 'g');
const RAW_STATUS_SOURCE = String.raw`\b(?:${[...Object.keys(STATUS_WORDS), 'UNPROVEN', 'MODELLED'].join('|')})\b`;
/** One status word in words ('UNAVAILABLE' -> 'not available'); any other value unchanged. */
export const statusWord = s => STATUS_WORDS[s] ?? s;
// Config and code files -> what they hold. A key path after the file (risk.yaml option_quality.min_option_oi) is
// shown in brackets in words.
export const FILES = {
  'risk.yaml': 'risk settings', 'ideas.yaml': 'idea settings', 'early_exit.yaml': 'exit-time settings',
  'broker_rules.yaml': 'broker rules', 'session_schedule.yaml': 'session schedule', 'market_calendar.json': 'holiday calendar',
  'costs.yaml': 'charge rates', 'market_context.yaml': 'market context settings', 'strategies.yaml': 'strategy settings',
  'alerts.yaml': 'alert settings', 'family_basis.yaml': 'idea family notes', 'mia.conf': 'machine settings',
  'fills_basis.py': 'fill matching', 'risk_gate.py': 'risk gate', 'risk_budget.py': 'risk budget', 'analytics.py': 'trade analytics',
  'options.py': 'option chain reader', 'backtest_gate.py': 'backtest gate', 'OPERATIONS.md': 'the operations guide',
  'PROCESS.md': 'the release process guide', 'MONDAY_RUNBOOK.md': 'the Monday runbook', 'settings_registry.yaml': 'settings register',
  'ops.conf': 'operations settings', 'market_rates.yaml': 'interest-rate settings',
};
const ABBR = {ist: 'IST', pct: '%', percent: '%', oi: 'OI', ltp: 'LTP', fo: 'F&O', mis: 'MIS', nrml: 'NRML', rr: 'reward-to-risk',
  atm: 'ATM', iv: 'IV', vix: 'VIX', min: 'minimum', max: 'maximum', pnl: 'P&L', r: 'R', ema: 'EMA', atr: 'ATR', gtt: 'GTT', kite: 'Kite',
  nse: 'NSE', bse: 'BSE', n: 'sample size', sl: 'SL', pdh: 'PDH', pdl: 'PDL', orb: 'ORB', ai: 'AI', id: 'id', url: 'address'};
// container names a key path starts with; the leaf says what it is
const ROOTS = new Set(['day', 'header', 'rules', 'limits', 'alerts', 'pattern', 'facts', 'levels', 'risk_inputs', 'monitoring', 'entry',
  'zerodha', 'personal', 'positions', 'cells', 'idea_gate', 'option_quality', 'backtest_gate', 'early_exit']);
const GENERIC_LEAF = new Set(['state', 'mode', 'status', 'value', 'fo', 'eq', 'enabled']);

const lookup = t => CODES[t] ?? CODES[String(t).toLowerCase()] ?? CODES[String(t).toUpperCase()];
/** Words of one identifier: version suffix dropped, underscores to spaces, the usual abbreviations kept readable. */
function words(id) {
  const hit = lookup(id);
  if (hit) return hit;
  const parts = String(id).replace(/_v\d+$/i, '').split('_').filter(Boolean);
  return parts.map(p => ABBR[p.toLowerCase()] ?? p.toLowerCase()).join(' ');
}
/** T-3080: the one name of the rule's stop that sits on the underlying's price, not on the premium (owner 6 Nov: plain words, not "invalidation"): the chart line, the Trades ladder and the trade file. */
export const ruleStopOn = underlying => `Rule stop on ${underlying ? String(underlying).toUpperCase() : 'the underlying'}`;

/** One code or field name -> its plain phrase. */
export function plainCode(code) {
  if (code === null || code === undefined) return '';
  const s = String(code).trim();
  if (!s) return '';
  return lookup(s) ?? (/[_]/.test(s) || /^[A-Z][A-Z0-9]+$/.test(s) ? words(s) : s);
}
/** plainCode with a capital first letter, for a heading or a name (STAGED_BREAKOUT -> 'Staged breakout'). */
export function plainLabel(code) {
  const w = plainCode(code);
  return w ? w.charAt(0).toUpperCase() + w.slice(1) : w;
}
function pathWords(path) {
  const segs = String(path).split('.').filter(Boolean);
  while (segs.length > 1 && ROOTS.has(segs[0])) segs.shift();
  let leaf = segs[segs.length - 1];
  if (segs.length > 1 && GENERIC_LEAF.has(leaf)) leaf = segs[segs.length - 2];
  return words(leaf);
}
function fileWords(file) {
  const dirs = file.split('/').filter(Boolean);
  const base = dirs.pop();
  if (FILES[base]) return FILES[base];
  if (/^settings\.ya?ml$/i.test(base) && dirs.length) return `${words(dirs[dirs.length - 1])} settings`;
  const [stem, ext] = [base.replace(/\.[a-z]+$/i, ''), (base.match(/\.([a-z]+)$/i) || [])[1] || ''];
  const w = words(stem);
  return /^(yaml|yml|conf)$/i.test(ext) ? `${w} settings` : /^json$/i.test(ext) ? `${w} file` : w;
}

const FILE_RX = /(?:\/?\b[\w-]+\/)*\b[A-Za-z][\w-]*\.(?:yaml|yml|json|py|conf|md)\b(?:\s+([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)*))?/g;
const PATH_RX = /\b[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+\b/g;
const SCREAM_RX = /\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b/g;
const SNAKE_RX = /\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b/g;
const WORD_RX = /\b(?:UNCALIBRATED|UNVALIDATED)\b/g;

// T-2229 (live 29 Oct, Charts and Desk: "... (cache b7a6a1a128cc vs live 20a15a3c6553; previous build b7a6a1a128cc (as
// of 2026-10-28): ...)"): the backtest gate's version-mismatch reason names build hashes. In words: the results are from
// before today's rule change and stay in use, labelled, until they are rebuilt (T-4211); the older figure is "the last backtest before the change".
const HASH = String.raw`[0-9a-f]{7,40}`;
const STALE_RESULTS = "the backtest results are from the previous build, before today's rule change";
export const PHRASES = [
  [/\bmodelled invalidation loss\b/g, 'modelled loss at the stop on the underlying'],   // T-3080: risk_budget.py sized_on
  [/the backtest results were built for an older code version \(the previous build's results stay in use, labelled; they are rebuilt by hand or at the next scheduled slot\)/g, STALE_RESULTS],
  [new RegExp(String.raw`\s*\(cache ${HASH} vs live ${HASH}\)`, 'g'), ''],
  [new RegExp(String.raw`\bcache ${HASH} vs live ${HASH};\s*`, 'g'), ''],
  [new RegExp(String.raw`\bcache ${HASH} vs live ${HASH}\b`, 'g'), STALE_RESULTS],
  [new RegExp(String.raw`\bprevious build ${HASH}\b`, 'g'), 'the last backtest before the change'],
  // T-3404 (owner 12 Nov 2026, Backtest pages): a config-version mismatch's two hashes and a ticket id inside a served
  // sentence ("beats random sessions (T-3237, p 0.005)") are not words for a trader; "N trigger(s)" is counted in words
  [new RegExp(String.raw`\s*\(${HASH} vs ${HASH}\)`, 'g'), ''],
  [/\s*\([TD]-\d{3,}(?:,\s*[TD]-\d{3,})*\)/g, ''],
  [/\b[TD]-\d{3,}(?:\.[A-Z0-9]+)?,\s*/g, ''],
  [/\b(\d[\d,]*)((?: [a-z-]+){0,3}?) ([a-z]+)\(s\)/g, (m, n, between, w) => `${n}${between} ${n === '1' ? w : `${w}s`}`],
];
const HASH_PHRASE_SOURCE = String.raw`\bcache ${HASH} vs live ${HASH}\b|\bprevious build ${HASH}\b`;

/** A sentence with every internal code, file and field name said in words (the rest of the sentence unchanged). */
export function plainText(raw) {
  if (raw === null || raw === undefined) return raw;
  if (typeof raw !== 'string') return raw;
  let s = raw;
  for (const [rx, words] of PHRASES) s = s.replace(/** @type {any} */ (rx), /** @type {any} */ (words));
  if (!/[_.]|UNCALIBRATED|UNVALIDATED|not measured|name match|unversioned/.test(s) && !s.match(STATUS_RX)) return s;
  s = s.replace(FILE_RX, (m, path) => {
    const file = path ? m.slice(0, m.length - path.length).trim() : m;
    const keyed = path && /[_.]/.test(path) ? path : null;
    const tail = path && !keyed ? ` ${path}` : '';
    return `${fileWords(file)}${keyed ? `: ${keyed.split(/,\s*/).map(pathWords).join(', ')}` : ''}${tail}`;
  });
  s = s.replace(/\b([a-z][a-z0-9_]*)\[[^\]\s]*\]/g, '$1');   // families[].n, indices[NIFTY].open: the index is not news
  s = s.replace(PATH_RX, m => (/_/.test(m) || ROOTS.has(m.split('.')[0]) ? pathWords(m) : m));
  s = s.replace(SCREAM_RX, m => words(m));
  s = s.replace(SNAKE_RX, m => words(m));
  s = s.replace(WORD_RX, m => CODES[m]);
  s = s.replace(/\bnot measured( yet)?\b/g, 'not yet tested on past data');
  s = s.replace(/\bunversioned\b/g, 'build not tagged');
  s = s.replace(STATUS_RX, w => STATUS_WORDS[w]);
  return s;
}
/** {text, title}: the words to show, and the raw text for the tooltip when the words differ. */
export function plain(raw) {
  const text = plainText(raw);
  return {text, title: typeof raw === 'string' && text !== raw ? raw : undefined};
}

// What the UI sweeps forbid in visible text (T-1473): SCREAMING_CASE and snake_case codes, the two config-status
// words and the jargon the owner named. Tickers, CE / PE, GTT, LTP, P&L, IST, SHADOW, OI, VIX, F&O have no
// underscore and are not in the list, so they pass.
const FORBIDDEN_RX = /\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b|\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b|\bUNCALIBRATED\b|\bUNVALIDATED\b|\bname match\b|\bnot measured\b|\bunversioned\b/g;
/** The forbidden tokens in a text (empty when the text reads plainly). */
export function internalTokens(text) {
  return String(text || '').match(FORBIDDEN_RX) || [];
}

export const FORBIDDEN_SOURCE = FORBIDDEN_RX.source;

// T-1728: what no page may show (T-1473 + T-1506 in one place, so every page sweep uses the same list): the codes above,
// a ticket or decision id (T-400, T-391.BE4, D-006), an API path (/api/...) and a raw status word (STATUS_WORDS). Ids and
// paths may stay in a title tooltip. The Development board shows ticket ids by design and is swept with FORBIDDEN_SOURCE.
export const ID_SOURCE = String.raw`\b[TD]-\d{3,}(?:\.[A-Z0-9]+)?\b`;
export const SCREEN_FORBIDDEN_SOURCE = `${FORBIDDEN_SOURCE}|${ID_SOURCE}|\/api\/|${RAW_STATUS_SOURCE}|${HASH_PHRASE_SOURCE}`;
const SCREEN_RX = new RegExp(SCREEN_FORBIDDEN_SOURCE, 'g');
/** The tokens no page may show in a text (empty when it reads plainly). */
export function screenTokens(text) {
  return String(text || '').match(SCREEN_RX) || [];
}
