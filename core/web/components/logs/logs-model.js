// T-3414 (owner 12 Nov 2026): the Logs page's words and figures from GET /api/ideas/operations/logs. Pure: no fetch,
// no DOM. The server decides levels, services and windows; this only names them in plain words.
import {plainCode, plainLabel} from '@/lib/ui-core/plain-words.js';
import {istClock, istDate} from '@/lib/ist-format.js';
import {LAYOUT} from '@/lib/ui-layout.js';

export const WINDOWS = Object.freeze([
  {id: '15m', label: 'Last 15 min'}, {id: '1h', label: 'Last hour'}, {id: 'today', label: 'Today'}, {id: 'custom', label: 'Custom'},
]);
export const LEVEL_CHOICES = Object.freeze([
  {id: '', label: 'Everything'}, {id: 'WARNING', label: 'Warnings and errors'}, {id: 'ERROR', label: 'Errors only'},
]);
const LEVEL_WORDS = {CRITICAL: 'Critical', ERROR: 'Error', WARNING: 'Warning', INFO: 'Info', DEBUG: 'Debug'};
const LEVEL_TONE = {CRITICAL: 'crit', ERROR: 'crit', WARNING: 'act', INFO: 'info', DEBUG: 'info'};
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

/** T-3640: identical consecutive lines (same service, level and words) as ONE row with a count and its time span; the
 *  newest line of a run stands for it (the list is newest first). Lines further apart stay apart. */
export function foldRepeats(rows) {
  const out = [];
  for (const row of Array.isArray(rows) ? rows : []) {
    const text = rowText(row);
    const last = out[out.length - 1];
    if (last && last.row.service === row.service && last.row.level === row.level && last.text === text) {
      last.count += 1;
      last.firstAt = row.at;   // older (the list is newest first)
    } else out.push({row, text, count: 1, firstAt: row.at, lastAt: row.at, rows: []});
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

/** "21:32:05" today, "11 Nov, 21:32:05" on another IST day. */
export function rowTime(at, now = Date.now()) {
  const day = istDate(at);
  return day && day !== istDate(now) ? `${day}, ${istClock(at, true)}` : istClock(at, true);
}

/** The row's headline in words: a leading code word ("tracker_login_sync_failed error=...") reads as words, the event
 *  name leads when the message says something else, and a job's name follows ("Batch job failed · bhavcopy"). */
export function rowText(row) {
  const event = String(row?.event || '');
  const message = String(row?.message || '').trim().replace(CODE_HEAD, (code) => plainLabel(code));
  const named = event && event !== 'application_log' ? plainLabel(event) : '';
  const fields = row?.data?.fields && typeof row.data.fields === 'object' ? row.data.fields : {};
  const job = fields.job || row?.data?.job;
  const head = !message || message.toLowerCase() === named.toLowerCase() ? (named || 'Log line')
    : named && !message.toLowerCase().startsWith(named.toLowerCase()) ? `${named}: ${message}` : message;
  return plainMessage(job && !head.includes(String(job)) ? `${head} · ${job}` : head);
}
const CODE_HEAD = /^[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b/;

/** The expanded row: plain facts first, then every data field as it was stored (already redacted by the server). */
export function rowFacts(row) {
  const facts = [
    ['Service', serviceWord(row.service)],
    ['From', programWord(row.program)],
    ['Level', levelWord(row.level)],
    ...(row.logger ? [['Code area', row.logger]] : []),
    ...(row.request_id ? [['Request', row.request_id]] : []),
    ...(row.message ? [['As logged', String(row.message)]] : []),   // T-3640: the raw text, as the service wrote it
  ];
  const data = row.data && typeof row.data === 'object' ? row.data : {};
  const fields = Object.entries(data).filter(([k]) => k !== 'traceback').map(([k, v]) => [plainCode(k), typeof v === 'object' && v !== null ? JSON.stringify(v, null, 1) : String(v)]);
  return {facts, fields, traceback: typeof data.traceback === 'string' ? data.traceback : null};
}

/** Counts per service x level as table rows (only services that logged something, busiest errors first). */
export function countRows(counts) {
  return Object.entries(counts || {}).map(([service, per]) => ({
    service, name: serviceWord(service),
    errors: (per.ERROR || 0) + (per.CRITICAL || 0), warnings: per.WARNING || 0, info: (per.INFO || 0) + (per.DEBUG || 0),
  })).filter((r) => r.errors + r.warnings + r.info > 0)
    .sort((a, b) => b.errors - a.errors || b.warnings - a.warnings || a.name.localeCompare(b.name));
}

/** The KPI strip: errors, warnings, incidents, services with errors, lines in the window. */
export function logKpis(body) {
  if (!body) return [];
  const rows = countRows(body.counts);
  const sum = (key) => rows.reduce((n, r) => n + r[key], 0);
  const errors = sum('errors'), warnings = sum('warnings');
  const incidents = Number(body.pinned?.incidents_total) || 0;
  const failing = rows.filter((r) => r.errors > 0).length;
  return [
    {id: 'errors', label: 'Errors', value: String(errors), state: errors ? 'crit' : 'ok', help: 'Error and critical lines in the window, every service'},
    {id: 'incidents', label: 'Incidents', value: String(incidents), state: incidents ? 'crit' : 'ok', help: 'Problems the host watchdog found in the window'},
    {id: 'warnings', label: 'Warnings', value: String(warnings), state: warnings ? 'act' : 'ok', help: 'Warning lines in the window, every service'},
    {id: 'failing', label: 'Services with errors', value: String(failing), state: failing ? 'act' : 'ok', help: rows.filter((r) => r.errors).map((r) => r.name).join(', ') || 'none'},
    {id: 'lines', label: 'Lines', value: String(Number(body.scanned) || 0), state: 'info', help: body.truncated ? 'Only the newest lines of a busy window were read: narrow the window' : 'Every line in the window'},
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

/** "820 KB", "2.1 MB" for a byte count. */
export function sizeWord(bytes) {
  const n = Number(bytes) || 0;
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(n / 1024))} KB`;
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
