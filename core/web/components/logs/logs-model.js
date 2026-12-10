// T-3414 (owner 12 Nov 2026): the Logs page's words and figures from GET /api/ideas/operations/logs. Pure: no fetch,
// no DOM. The server decides levels, services and windows; this only names them in plain words.
import {plainCode, plainLabel} from '@/lib/ui-core/plain-words.js';
import {withoutCodes} from '@/lib/plain-words';
import {istClock, istDate} from '@/lib/ist-format.js';
import {LAYOUT} from '@/lib/ui-layout.js';
import {PAGE_NAMES} from '@/lib/page-names';

export const WINDOWS = Object.freeze([
  {id: '15m', label: 'Last 15 min'}, {id: '1h', label: 'Last hour'}, {id: 'today', label: 'Today'}, {id: 'custom', label: 'Custom'},
]);
// UI refinement L3 (review of 16 Nov 2026: the list was mostly 7,305 market-data info lines): the page opens on warnings
// and errors; Everything is one choice away
// T-3807 (owner 17 Nov 2026: "(info, warn, alert) levels"): the three owner levels every service logs (the server maps each
// row: shared/observability/levels.py, the row's owner_level): Alert = the owner must act, Warning = degraded and carrying
// on, Info = normal work
export const LEVEL_CHOICES = Object.freeze([
  {id: 'WARN', label: 'Warnings and alerts'}, {id: 'ALERT', label: 'Needs you'}, {id: '', label: 'Everything'},
]);
export const DEFAULT_LEVEL = 'WARN';
const LEVEL_WORDS = {ALERT: 'Alert', WARN: 'Warning', CRITICAL: 'Critical', ERROR: 'Error', WARNING: 'Warning', INFO: 'Info', DEBUG: 'Debug'};
const LEVEL_TONE = {ALERT: 'crit', WARN: 'act', CRITICAL: 'crit', ERROR: 'crit', WARNING: 'act', INFO: 'info', DEBUG: 'info'};

/** The level a row shows: its owner level (T-3807), else the logged level of an older answer. */
export const rowLevel = (row) => row?.owner_level || row?.level;
/** The line list's title for the chosen level. */
export const levelTitle = (level) => {
  const choice = LEVEL_CHOICES.find((c) => c.id === level && c.id);
  return `${choice ? choice.label : 'All lines'}, newest first`;
};
const SERVICE_WORDS = {web: 'Web app', broker: 'Broker', ideas: 'Ideas', trades: 'Trades', 'market-data': 'Market data',
  jobs: 'Jobs', collector: 'Collector', watchdog: 'Watchdog', deploy: 'Deploys', ai: 'AI'};
const PROGRAM_WORDS = {SERVER: 'broker service', ORCHESTRATOR: 'ideas service', TRACKER: 'trades service',
  INSIGHT_DATA: 'market data service', INSIGHT: 'market data service', BATCH_SCHEDULER: 'job scheduler',
  MARKET_EVENTS: 'market events job', INSIGHT_ARCHIVE: 'market data archive job', BACKTEST: 'backtest job',
  SIGNAL_ENGINE: 'collector', CLIENT: 'your browser', WATCHDOG: 'host watchdog', DEPLOY: 'deploy script', PROBE: 'service check',
  AI: 'AI service', WEB_SERVER: 'web server'};

export const levelWord = (level) => LEVEL_WORDS[level] || 'Info';
export const levelTone = (level) => LEVEL_TONE[level] || 'info';
export const serviceWord = (service) => SERVICE_WORDS[service] || String(service || 'Unknown');
export const programWord = (program) => PROGRAM_WORDS[program] || plainCode(String(program || ''));

// T-3640 (owner 15 Nov 2026: raw codes on screen): the plain words of the codes the services log most; the raw text stays
// in the row's detail (rowFacts 'As logged'). A code not listed keeps the general rule (plainLabel / plainCode).
export const KNOWN_CODES = Object.freeze([
  [/\bstatus=SESSION_INVALID\b|\bSESSION_INVALID\b/g, 'Kite login needed'],
  [/\bKITE_MARGINS_UNAVAILABLE\b/g, 'Kite margins not available'],
  [/\bKITE_REAUTH_REQUIRED\b/g, 'Kite login needed'],
  [/\bHttp request: (GET|POST) \/kite\/margins answered 503\b/g, 'Kite margins read refused (Kite login needed)'],
  [/\bSse subscriber (connected|disconnected)\b/gi, (_m, what) => `A page ${what.toLowerCase() === 'connected' ? 'joined' : 'left'} live updates`],
]);

/** The row's text with the known codes in plain words. */
export const plainMessage = (text) => KNOWN_CODES.reduce((s, [rx, words]) => s.replace(rx, words), String(text || ''));

// UI refinement L1 / L2 / L4 (review of 16 Nov 2026: "Slow page or read symbol=read:/api/ideas/config-context error=Config
// context read takes 805 ms (budget 500 ms) ... repeats=counted_until_recovered"; "Http request: GET /health/live answered
// 503"; the whole-day log in raw monospace): ONE formatter turns a logged line into one plain sentence ("Ideas: settings
// read slow, 805 ms against 500 ms, 14 times in 15 min"); the raw text stays in the row's details ("As logged") and
// behind the whole-day log's "Raw lines" switch.
const PATH_WORDS = {'config-context': 'settings', 'desk/idea': 'idea', 'operations/board': 'status board', 'operations/logs': 'logs', 'session/mode': 'session',
  'premarket-plan': 'pre-market plan', 'view/system': 'System page', health: 'health check'};
const STATE_WORDS = {DEGRADED: 'partly working', OK: 'OK', FAILED: 'failed', FAILING: 'failing', DOWN: 'down', UP: 'up', STALE: 'old',
  RECOVERED: 'recovered', TIMEOUT: 'timed out', SUCCESS: 'succeeded', SKIPPED: 'skipped', RUNNING: 'running'};
const FIELD_RX = /\s([a-z_][a-z0-9_]*)=/g;

/** {head, fields}: the words before the first `key=` and every `key=value` (a value runs to the next key). */
export function splitFields(text) {
  const s = String(text || '');
  const marks = [...s.matchAll(FIELD_RX)];
  if (!marks.length) return {head: s.trim(), fields: {}};
  const fields = {};
  marks.forEach((m, i) => {
    const start = m.index + m[0].length;
    const end = i + 1 < marks.length ? marks[i + 1].index : s.length;
    fields[m[1]] = s.slice(start, end).trim();
  });
  return {head: s.slice(0, marks[0].index).trim(), fields};
}

const pathWords = (path) => {
  const p = String(path || '').replace(/^\/+|\/+$/g, '');
  const hit = Object.keys(PATH_WORDS).find((k) => p === k || p.startsWith(`${k}/`) || p.endsWith(`/${k}`));
  // a route's placeholder ("{event_id}") is not a word
  return hit ? PATH_WORDS[hit] : p.split('/').filter((w) => w && !/^\{.*\}$/.test(w)).join(' ').split(/[_-]+/).filter(Boolean).join(' ');
};
// T-3963 (live 17 Nov 2026, Logs warnings: 'api:market data service /api/kite/charges/legs ... (strategy-math 25)',
// 'apiORCHESTRATOR /api/ideas/mood/indices'): a slow-read line names what was slow. Its `symbol` is one of
// "read:<path>" (the browser's read), "api:<PROGRAM> <route>" (the service's own answer) or "page:<page id>".
function slowSubject(symbol) {
  const s = String(symbol || '');
  const read = /^read:\/api\/([a-z-]+)\/(.+)$/.exec(s);
  if (read) return `${serviceWord(read[1])}: ${pathWords(read[2])} read`;
  const api = /^api:([A-Za-z_]+)\s+(\/\S*)$/.exec(s);
  if (api) {
    const who = programWord(api[1]);
    return `${who.charAt(0).toUpperCase()}${who.slice(1)}: its ${pathWords(api[2].replace(/^\/api\/[a-z-]+\//, ''))} answer`;
  }
  const page = /^page:(.+)$/.exec(s);
  if (page) return `${PAGE_NAMES[page[1]] || pathWords(page[1])} page`;
  return null;
}
const secondsWords = (n) => (n >= 120 ? `${Math.round(n / 60)} min` : `${n} s`);
const stateWords = (s) => s.replace(/\b[A-Z]{2,}\b/g, (w) => STATE_WORDS[w] ?? w);

// T-3963 (live 10 Dec: '/api/ideas/market/quotes was answered 502', 'cache aiad-news', 'api:SERVER /news', 'Database
// orchestrator.sqlite3 was slow', 'Swr refresh failed'): what is left of a route or an internal name anywhere in a line.
// Then (same day): 'error _Unavailable', '[ConnectTimeout]': a program's error class is dropped, or said in words when it
// is the only reason the line gives.
const ERROR_CLASS = /(?:_[A-Za-z]*|[A-Z][A-Za-z]*)(?:Error|Exception|Timeout|Unavailable)/.source;
const classWords = (name) => (/Unavailable$/.test(name) ? 'not available' : /Timeout/.test(name) ? 'timed out' : 'it failed');
const withoutInternals = (s) => s
  .replace(new RegExp(`\\s*\\[${ERROR_CLASS}\\]`, 'g'), '')
  .replace(new RegExp(`(?:\\berror[ =])?\\b(${ERROR_CLASS})\\b`, 'g'), (_m, name) => classWords(name))
  .replace(/: error (?=[a-z])/g, ': ')
  .replace(/\bapi:([A-Za-z_]+)\s+(\/[^\s,;:)]*)/g, (m) => slowSubject(m) ?? m)
  .replace(/(^|[\s(])\/api\/[a-z-]+\/([^\s,;:)]*)/g, (_m, lead, path) => `${lead}the ${pathWords(path.split('?')[0])} read`)
  .replace(/\bDatabase [\w-]+\.(?:sqlite3?|db)\b/gi, 'A database')
  .replace(/\bswr refresh\b/gi, 'Background refresh')
  .replace(/\bcache aiad-([a-z]+)/gi, 'saved $1 answers');

// T-3963 (live 10 Dec: 'Slow page or read: symbol read:/api/ideas/mood/indices'): the service's own sentence
// (console_text) writes the fields as "symbol X, error Y"; read them as the same key=value fields as the raw line.
const asFields = (s) => (/^Slow page or read(?: recovered)?: symbol /i.test(s)
  ? s.replace(': symbol ', ' symbol=').replace(/, (error|failures) /g, ' $1=').replace(/, over s (?=\d)/g, ' over_s=') : s);

/** One logged line as one plain sentence. `service` = the service that logged it (names a health check). */
export function plainLogText(text, service = '') {
  let s = plainMessage(String(text || '').trim());
  s = s.replace(/\bHttp request: (?:GET|HEAD) \/health\/[\w/-]* answered (\d{3})\b/i,
    (_m, code) => `${service ? `${serviceWord(service)} service` : 'A service'} did not answer its health check (${code})`);
  s = s.replace(/\bHttp request: (GET|POST|PUT|DELETE) (\/\S*) answered (\d{3})\b/i, (_m, _v, path, code) => `A ${pathWords(path.replace(/^\/api\/[a-z-]+\//, ''))} request was answered ${code}`);
  // T-4220 (live 10 Dec: 'GET /kite/positions answered 503 ... answered [hidden]'): a service's own request line; the
  // ids and bodies stay in the row's details
  s = s.replace(/^(?:GET|HEAD|POST|PUT|PATCH|DELETE) (\/\S*) answered (\d{3}) in (\d+) ms(?: \((slow: )?budget (\d+) ms\))?.*$/,
    (_m, path, code, ms, slow, budget) => `The ${pathWords(path.split('?')[0].replace(/^\/api\/[a-z-]+\//, ''))} request was answered ${code} after ${ms} ms${slow ? ` (limit ${budget} ms)` : ''}`);
  const {head, fields} = splitFields(asFields(s));
  let sentence = head;
  if (Object.keys(fields).length) {
    const named = slowSubject(fields.symbol);
    const subject = named || [head, fields.symbol].filter(Boolean).join(' · ');
    let what = fields.error || fields.reason || fields.detail || '';
    // "takes 805 ms (budget 500 ms)", "answers in 6.1 s (budget 300 ms)", "takes 6.5 s to finish (budget 2.0 s)"
    const slow = /(?:takes|answers in) (\d[\d,.]* ?(?:ms|s))(?: to finish)? \(budget (\d[\d,.]* ?(?:ms|s))\)/i.exec(what);
    if (slow) what = `slow, ${slow[1]} against ${slow[2]}`;
    // the line that ends an incident carries no reason: it says the read is back, and after how long
    const back = !slow && Boolean(named) && !what && /\brecovered\b/i.test(head);
    if (back) {
      const over = Number(fields.over_s);
      what = `back within its time${Number.isFinite(over) && over > 0 ? ` after ${secondsWords(Math.round(over))}` : ''}`;
    }
    const count = Number(fields.count ?? fields.times ?? fields.occurrences);
    const windowS = Number(fields.window_s ?? fields.window_seconds);
    const times = Number.isFinite(count) && count > 1 ? `${count} times${Number.isFinite(windowS) && windowS > 0 ? ` in ${secondsWords(windowS)}` : ''}` : '';
    sentence = slow || back ? `${subject} ${what}` : [subject, what].filter(Boolean).join(': ');
    if (times) sentence += `, ${times}`;
  }
  sentence = stateWords(sentence)
    .replace(/\b(\d+)\/(\d+) (\w+)/g, '$1 of $2 $3')
    .replace(/\bnext run in (\d+) s\b/g, (_m, n) => `next run in ${secondsWords(Number(n))}`)
    .replace(/\brun (partly working|failed|OK)\b/, 'run $1');
  return withoutCodes(withoutInternals(sentence));
}

/** T-3640: identical consecutive lines (same service, level and words) as ONE row with a count and its time span; the
 *  newest line of a run stands for it (the list is newest first). Lines further apart stay apart.
 *  UI refinement L3 (review of 16 Nov 2026: "Market data upstream" / "Kite market request" info lines alternating by the
 *  thousand): an info line also joins the same service's same words earlier in the same minute, so a heartbeat is one
 *  counted row per minute however its lines interleave. */
const minuteOf = (at) => String(at || '').slice(0, 16);
export function foldRepeats(rows) {
  const out = [];
  const beat = new Map();
  for (const row of Array.isArray(rows) ? rows : []) {
    const text = rowText(row);
    const last = out[out.length - 1];
    const info = row.level === 'INFO' || row.level === 'DEBUG' || !row.level;
    const key = info ? `${row.service}|${row.level}|${text}|${minuteOf(row.at)}` : null;
    const same = key && beat.get(key);
    if (same && same !== last) {
      same.count += 1;
      same.firstAt = row.at;
      same.rows.push(row);
      continue;
    }
    if (last && last.row.service === row.service && last.row.level === row.level && last.text === text) {
      last.count += 1;
      last.firstAt = row.at;   // older (the list is newest first)
    } else {
      out.push({row, text, count: 1, firstAt: row.at, lastAt: row.at, rows: []});
      if (key) beat.set(key, out[out.length - 1]);
    }
    out[out.length - 1].rows.push(row);
  }
  // a run shorter than the layout config's fold (lists.logFold) stays as its single lines
  return out.flatMap(g => (g.count >= LAYOUT.lists.logFold ? [g] : g.rows.map(r => ({row: r, text: g.text, count: 1, firstAt: r.at, lastAt: r.at, rows: [r]}))));
}

/** "×12 · 21:30:01-21:32:05" for a folded run; '' for a single line. */
export function repeatWords(group, now = Date.now()) {
  if (!group || group.count < 2) return '';
  return `×${group.count} · ${rowTime(group.firstAt, now)}-${istClock(group.lastAt, true)}`;
}

/** The service's own sentence for a trader: no code file or line, thread, error class or machine state words ("inbox.py:429:select
 *  took 2.4 s (..., thread ideas-worker_13, threads 27)", "culprit ideas/batch_health.py:486 _mtime ...", "[TimeoutError]",
 *  "FAILED, -"). The full raw line stays in the row's details ("As logged"). */
export function serverWords(text) {
  const s = String(text || '').trim()
    .replace(/\b[\w-]+\.py:\d+:\w+ took\b/g, 'a read took')
    .replace(/,\s*culprit\s.*$/i, '')
    .replace(/\s*\((?:working s [\d.]+, )?in write (?:yes|no), thread [^,)]+, threads \d+\)/g, '')
    .replace(/;\s*write log [\d.]+ MB\)/g, ')').replace(/,\s*write log [\d.]+ MB\)/g, ')').replace(/\s*\(write log [\d.]+ MB\)/g, '')
    .replace(/event loop lag ms (\d+), threshold ms (\d+), gc pause ms \d+/i, 'held up $1 ms (limit $2 ms)')
    .replace(/event loop lag ms (\d+)/i, 'held up $1 ms')
    .replace(/,\s*-\s*$/, '')
    .replace(/\bstudy\.json\b/g, 'a study file');
  return plainLogText(s.replace(/^(Event loop) (blocked|unblocked|lag):/i, (_m, _e, what) => `Service ${what.toLowerCase() === 'lag' ? 'slow' : what.toLowerCase()}:`));
}

/** "21:32:05" today, "11 Nov, 21:32:05" on another IST day. */
export function rowTime(at, now = Date.now()) {
  const day = istDate(at);
  return day && day !== istDate(now) ? `${day}, ${istClock(at, true)}` : istClock(at, true);
}

/** The row's headline in words: a leading code word ("tracker_login_sync_failed error=...") reads as words, the event
 *  name leads when the message says something else, and a job's name follows ("Batch job failed · bhavcopy"). */
export function rowText(row) {
  // T-3807 (live 19 Nov 2026: 'Sqlite slow', 'Monitor build slow', 'Watchdog incident' with no detail): the service's own sentence
  // (ideas/operations_logs words_of: shared.observability.console_text, the line `docker logs` shows) is the headline
  if (typeof row?.words === 'string' && row.words.trim()) return serverWords(row.words);
  const event = String(row?.event || '');
  const message = String(row?.message || '').trim().replace(CODE_HEAD, (code) => plainLabel(code));
  const named = event && event !== 'application_log' ? plainLabel(event) : '';
  const fields = row?.data?.fields && typeof row.data.fields === 'object' ? row.data.fields : {};
  const job = fields.job || row?.data?.job;
  const head = !message || message.toLowerCase() === named.toLowerCase() ? (named || 'Log line')
    : named && !message.toLowerCase().startsWith(named.toLowerCase()) ? `${named}: ${message}` : message;
  return plainLogText(job && !head.includes(String(job)) ? `${head} · ${job}` : head, row?.service);   // UI refinement L1 / L2
}
const CODE_HEAD = /^[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b/;

/** The expanded row: plain facts first, then every data field as it was stored (already redacted by the server). */
export function rowFacts(row) {
  const facts = [
    ['Service', serviceWord(row.service)],
    ['From', programWord(row.program)],
    ['Level', levelWord(rowLevel(row))],
    ...(row.logger ? [['Code area', row.logger]] : []),
    ...(row.request_id ? [['Request', row.request_id]] : []),
    ...(row.message ? [['As logged', String(row.message)]] : []),   // T-3640: the raw text, as the service wrote it
  ];
  const data = row.data && typeof row.data === 'object' ? row.data : {};
  const fields = Object.entries(data).filter(([k]) => k !== 'traceback').map(([k, v]) => [plainCode(k), typeof v === 'object' && v !== null ? JSON.stringify(v, null, 1) : String(v)]);
  return {facts, fields, traceback: typeof data.traceback === 'string' ? data.traceback : null};
}

/** Counts per service x owner level as table rows (only services that logged something, most alerts first). Review 17 Nov
 *  (S7): one vocabulary: the server counts by the three owner levels (ALERT / WARN / INFO), the same words each row shows. */
export function countRows(counts) {
  return Object.entries(counts || {}).map(([service, per]) => ({
    service, name: serviceWord(service), alerts: per.ALERT || 0, warnings: per.WARN || 0, info: per.INFO || 0,
  })).filter((r) => r.alerts + r.warnings + r.info > 0)
    .sort((a, b) => b.alerts - a.alerts || b.warnings - a.warnings || a.name.localeCompare(b.name));
}

/** The KPI strip: alerts (needs you), incidents, warnings, services needing you, lines in the window. */
/** T-3966: the server counts the whole window before the search (core/ideas/operations_logs.py `counts`), so while a
 *  search is set the count tiles and By service say they are not filtered, and the matches get their own tile. */
export function searchWord(body) {
  const q = String(body?.filters?.q || '').trim();
  return q ? `Whole window, not filtered by the search “${q}”` : '';
}

export function logKpis(body) {
  if (!body) return [];
  const rows = countRows(body.counts);
  const sum = (key) => rows.reduce((n, r) => n + r[key], 0);
  const alerts = sum('alerts'), warnings = sum('warnings');
  const incidents = Number(body.pinned?.incidents_total) || 0;
  // T-3807 (live 19 Nov: 'Needs you 0' beside 'Incidents 2' in red): only an incident the watchdog handed to a human needs you
  const incidentsNeeding = Number(body.pinned?.incidents_need_you) || 0;
  const needing = rows.filter((r) => r.alerts > 0);
  const searched = searchWord(body);
  const tag = (label) => (searched ? `${label} (not filtered)` : label);
  const say = (help) => (searched ? `${searched}. ${help}` : help);
  const matched = Number(body.matched ?? (Array.isArray(body.items) ? body.items.length : 0)) || 0;
  return [
    ...(searched ? [{id: 'matched', label: 'Search matches', value: String(matched), state: 'info', help: `Lines in the window that match “${String(body.filters.q).trim()}” at the level shown`}] : []),
    {id: 'alerts', label: tag('Needs you'), value: String(alerts), state: alerts ? 'crit' : 'ok', help: say('Alert lines in the window: something you must do, every service')},
    {id: 'incidents', label: tag('Incidents'), value: String(incidents), change: incidents ? (incidentsNeeding ? `${incidentsNeeding} need you` : 'none need you') : '',
      state: incidentsNeeding ? 'crit' : incidents ? 'act' : 'ok',
      help: say(incidents ? `Problems the host watchdog found in the window; ${incidentsNeeding ? `${incidentsNeeding} handed over to you` : 'it dealt with each itself, none needs you'}` : 'Problems the host watchdog found in the window')},
    {id: 'warnings', label: tag('Warnings'), value: String(warnings), state: warnings ? 'act' : 'ok', help: say('Warning lines in the window: degraded, carrying on, every service')},
    {id: 'needing', label: tag('Services needing you'), value: String(needing.length), state: needing.length ? 'act' : 'ok', help: say(needing.map((r) => r.name).join(', ') || 'none')},
    {id: 'lines', label: tag('Lines'), value: String(Number(body.scanned) || 0), state: 'info', help: say(body.truncated ? 'Only the newest lines of a busy window were read: narrow the window' : 'Every line in the window')},
  ];
}

// T-3477 (owner 13 Nov 2026: "i want entire day log to stay so i can check them as and when i am free"): the Whole day
// card reads GET /api/ideas/operations/logs/day (the host watchdog's copy of every container's docker log).
export const DAY_LINES = 500;

/** The whole-day read's query string: only what is set (a page of older lines: `before`). */
export function dayLogQueryString(f) {
  const params = new URLSearchParams();
  for (const key of ['day', 'service', 'hour', 'before', 'q']) {
    const value = String(f?.[key] ?? '').trim();
    if (value) params.set(key, value);
  }
  params.set('limit', String(f?.limit ?? DAY_LINES));
  return params.toString();
}

/** "14:00-15:00" for the hour part "14" (IST). */
export function hourWord(hour) {
  const h = Number(hour);
  if (!Number.isInteger(h) || h < 0 || h > 23) return String(hour || '');
  return `${String(h).padStart(2, '0')}:00-${String((h + 1) % 24).padStart(2, '0')}:00`;
}

/** "820 KB", "2.1 MB" for a byte count; a quiet hour says "under 1 KB", an hour with nothing "empty". */
export function sizeWord(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  if (n <= 0) return 'empty';
  return n < 1024 ? 'under 1 KB' : `${Math.round(n / 1024)} KB`;
}

/** "Today" or "12 Nov" for an IST date "2026-11-12". */
export function dayWord(day, today) {
  if (!day) return '';
  if (day === today) return 'Today';
  const [, m, d] = String(day).split('-').map(Number);
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return m >= 1 && m <= 12 ? `${d} ${months[m - 1]}` : String(day);
}

/** Whether the custom window is complete enough to ask for (both ends, start before end). */
export function customReady(from, to) {
  return Boolean(from && to && String(from) < String(to));
}
