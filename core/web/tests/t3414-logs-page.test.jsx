// T-3414 (owner 12 Nov 2026: "no single source to check entire systems logs at one place"): System › Logs. Before there
// was no page: the logs were per container (docker logs) and the store's rows were read only by the System cards.
// Pinned here: the read's query (filters, 15 s refresh), incidents and errors on top, counts per service, each row
// opening to its data, plain words (no internal codes in the row headline), what is not collected said on the page,
// and the System tab. Fixture bodies of GET /api/ideas/operations/logs (core/ideas/tests/test_t3414_central_logs.py pins
// the server side); a fixed clock; behaviour only, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';

const seen = {options: null};
vi.mock('@tanstack/react-query', async (original) => ({...(await original()), useQuery: (options) => {
  seen.options = options;
  return globalThis.__logs || {data: undefined, isLoading: true};
}}));

import LogsPage from '../components/logs/LogsPage';
import {LOGS_POLL_MS, logsQueryString, useLogs} from '../hooks/useLogs';
import {countRows, customReady, logKpis, rowFacts, rowText, rowTime} from '../components/logs/logs-model.js';
import {pageFor, pageNameFor, pageTabs, testerPageAllowed} from '../components/shell/nav';

const NOW = Date.parse('2026-11-12T21:30:00+05:30');
const text = (html) => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const row = (over) => ({id: 'r', at: '2026-11-12T15:58:00+00:00', kind: 'log', service: 'jobs', program: 'BATCH_SCHEDULER',
  level: 'INFO', event: 'batch_job_start', message: 'batch_job_start', logger: 'batch_scheduler', request_id: null,
  data: {fields: {job: 'bhavcopy', attempt: 1}}, ...over});
const INCIDENT = row({id: 'i1', kind: 'incident', service: 'watchdog', program: 'WATCHDOG', level: 'CRITICAL', event: 'watchdog_incident',
  message: 'collector: handover (stream down)', logger: null, data: {first_seen: '2026-11-12T15:10:00+00:00', times_seen: 4, needs_you: true}});
const ERROR = row({id: 'e1', service: 'ideas', program: 'ORCHESTRATOR', level: 'ERROR', event: 'application_log',
  message: 'desk_build_failed reason=timeout', logger: 'ideas.desk',
  data: {error_type: 'TimeoutError', traceback: 'Traceback (most recent call last):\n  File "x.py"\nTimeoutError'}});
const FAILED = row({id: 'e2', level: 'ERROR', owner_level: 'ALERT', event: 'batch_job_failed', message: 'batch_job_failed', data: {fields: {job: 'bhavcopy', severity: 'INCIDENT'}}});
const START = row({id: 's1'});
const BODY = {generated_at: '2026-11-12T16:00:00+00:00', window: {since: '2026-11-12T15:00:00+00:00', until: '2026-11-12T16:00:00+00:00', label: 'last 1h'},
  items: [INCIDENT, ERROR, FAILED, START], matched: 4,
  // T-3807 (review S7): pinned alerts and counts by the three owner levels
  pinned: {alerts: [FAILED], alerts_total: 1, incidents: [INCIDENT], incidents_total: 1, incidents_need_you: 1},
  counts: {web: {}, broker: {}, ideas: {WARN: 1}, trades: {WARN: 3}, jobs: {ALERT: 1, INFO: 1}, collector: {}, watchdog: {ALERT: 1}, deploy: {}},
  services: ['web', 'broker', 'ideas', 'trades', 'market-data', 'jobs', 'collector', 'watchdog', 'deploy'],
  scanned: 7, truncated: false,
  not_collected: [{service: 'ai', why: 'the AI service writes to its own console only (docker logs ai)'}]};

describe('the read (hooks/useLogs)', () => {
  it('asks only for the filters that are set and refreshes every 15 s', () => {
    expect(logsQueryString({since: '15m', service: '', level: 'WARNING', q: ' nifty '})).toBe('level=WARNING&since=15m&q=nifty&limit=200');
    expect(logsQueryString({since: '2026-11-12T20:00', until: '2026-11-12T21:00'})).toBe('since=2026-11-12T20%3A00&until=2026-11-12T21%3A00&limit=200');
    useLogs({since: '1h', service: 'jobs'});
    expect(LOGS_POLL_MS).toBe(15000);
    expect(seen.options.refetchInterval).toBe(15000);
    expect(seen.options.queryKey).toEqual(['orchestrator', '/api/ideas/operations/logs', 'service=jobs&since=1h&limit=200']);
  });
  it('a custom window needs both times, the start first', () => {
    expect(customReady('2026-11-12T20:00', '2026-11-12T21:00')).toBe(true);
    expect(customReady('2026-11-12T21:00', '2026-11-12T20:00')).toBe(false);
    expect(customReady('', '2026-11-12T20:00')).toBe(false);
  });
});

describe('row words', () => {
  it('a headline in plain words with the job, a code word turned into words', () => {
    expect(rowText(FAILED)).toBe('Batch job failed · bhavcopy');
    expect(rowText(START)).toBe('Batch job start · bhavcopy');
    expect(rowText(ERROR)).toBe('Desk build failed: timeout');   // UI refinement L1: key=value read as words
    expect(rowText(INCIDENT)).toBe('Watchdog incident: collector: handover (stream down)');
  });
  it('T-3807: the sentence the service wrote is the headline when the row carries one', () => {
    const slow = row({id: 'w1', event: 'application_log', message: 'sqlite_slow database=orchestrator caller=desk_build seconds=1.4',
      words: 'Database orchestrator was slow: desk build took 1.4 s (1.2 s waiting on a lock)'});
    expect(rowText(slow)).toBe('Database orchestrator was slow: desk build took 1.4 s (1.2 s waiting on a lock)');
    expect(rowFacts(slow).facts).toContainEqual(['As logged', 'sqlite_slow database=orchestrator caller=desk_build seconds=1.4']);
    expect(rowText({...slow, words: null})).not.toContain('waiting on a lock');   // no sentence: the web's own reading as before
  });
  it('the service sentence shows no code file, thread, error class or machine state', () => {
    const words = (w) => rowText(row({id: 'w2', event: 'application_log', message: 'x', words: w}));
    const slow = words('Database orchestrator.sqlite3 was slow: inbox.py:429:select took 2.4 s (2.4 s waiting for a free turn, a lock or the disk; write log 6.4 MB) (working s 0.0, in write no, thread ideas-worker_13, threads 27)');
    expect(slow).toContain('took 2.4 s');
    expect(slow).not.toMatch(/inbox|thread|write log|\.py/);
    expect(words('Event loop blocked: event loop lag ms 2118, culprit ideas/batch_health.py:486 _mtime inner')).not.toMatch(/culprit|\.py|event loop lag ms/i);
    expect(words('Job news vectors for 2026-12-09: FAILED, -')).toBe('Job news vectors for 2026-12-09: failed');
    expect(words('Pre-market plan built without outcomes: timed out [TimeoutError]')).not.toContain('TimeoutError');
  });
  it('time in IST, with the date only for another day', () => {
    expect(rowTime('2026-11-12T15:58:07+00:00', NOW)).toBe('21:28:07');
    expect(rowTime('2026-11-11T15:58:07+00:00', NOW)).toBe('11 Nov, 21:28:07');
  });
  it('the opened row: plain facts, every data field, the traceback apart', () => {
    const {facts, fields, traceback} = rowFacts(ERROR);
    expect(facts).toEqual([['Service', 'Ideas'], ['From', 'ideas service'], ['Level', 'Error'], ['Code area', 'ideas.desk'],
      ['As logged', 'desk_build_failed reason=timeout']]);   // T-3640: the raw text on expand
    expect(fields).toEqual([['error type', 'TimeoutError']]);
    expect(traceback).toContain('TimeoutError');
  });
  it('counts: only services that logged, alerts first; KPIs from the window in the owner levels', () => {
    expect(countRows(BODY.counts).map((r) => [r.name, r.alerts, r.warnings, r.info])).toEqual([
      ['Jobs', 1, 0, 1], ['Watchdog', 1, 0, 0], ['Trades', 0, 3, 0], ['Ideas', 0, 1, 0]]);
    expect(Object.fromEntries(logKpis(BODY).map((k) => [k.id, [k.value, k.state]]))).toEqual({
      alerts: ['2', 'crit'], incidents: ['1', 'crit'], warnings: ['4', 'act'], needing: ['2', 'act'], lines: ['7', 'info']});
  });
  it('T-3807: an incident the watchdog dealt with itself is not red and says none needs you (old: red beside Needs you 0)', () => {
    const handled = {...BODY, pinned: {...BODY.pinned, incidents_total: 2, incidents_need_you: 0}};
    const tile = logKpis(handled).find((k) => k.id === 'incidents');
    expect([tile.value, tile.state, tile.change]).toEqual(['2', 'act', 'none need you']);
    const handedOver = logKpis(BODY).find((k) => k.id === 'incidents');
    expect([handedOver.state, handedOver.change]).toEqual(['crit', '1 need you']);
  });
});

describe('the page', () => {
  it('pins incidents and what needs you first, lists every line openable, counts per service and says what is not here', () => {
    globalThis.__logs = {data: BODY, isLoading: false, isError: false, dataUpdatedAt: NOW};
    const html = render(<LogsPage />);
    const words = text(html);
    // UI refinement L5: what is not collected is the line list's page help, not a card
    const order = ['logs-incidents', 'logs-alerts', 'logs-counts', 'logs-lines'].map((t) => html.indexOf(`data-testid="${t}"`));
    expect(order.every((i) => i >= 0)).toBe(true);
    expect(order).toEqual([...order].sort((a, b) => a - b));
    expect(html).toMatch(/data-testid="logs-incidents"[\s\S]*Collector: handover|data-testid="logs-incidents"[\s\S]*collector: handover/);
    expect((html.match(/data-testid="log-row"/g) || []).length).toBe(1 + 1 + 4);   // incidents + needs you + all lines
    expect((html.match(/<details>/g) || []).length).toBe(6);
    expect(html).toContain('data-testid="logs-counts"');
    expect(words).toContain('Refreshes every 15 s');
    expect(words).toContain('Last 15 min');
    expect(words).toContain('Today');
    expect(words).toContain('Custom');
    // UI refinement L5: what is not collected is the page help line (notCollectedHelp), not a card on the face
    expect(words).not.toContain('docker logs ai');
    // headlines and service names in words: no ALL_CAPS service ids or snake_case events in a row's summary
    const summaries = (html.match(/<summary[\s\S]*?<\/summary>/g) || []).map(text).join(' ');
    expect(summaries).not.toMatch(/\b[A-Z]+_[A-Z_]+\b|\bbatch_job|\bapplication_log\b/);
    globalThis.__logs = undefined;
  });
  it('a failed read says so; nothing yet says it is reading', () => {
    globalThis.__logs = {data: undefined, isLoading: false, isError: true, error: new Error('HTTP 403')};
    expect(text(render(<LogsPage />))).toContain('Not read: HTTP 403');
    globalThis.__logs = {data: undefined, isLoading: true};
    expect(render(<LogsPage />)).toContain('data-testid="logs-loading"');
    globalThis.__logs = undefined;
  });
});

describe('where it lives', () => {
  it('a System tab for the owner, never for a tester', () => {
    expect(pageFor('/logs').id).toBe('system');
    expect(pageNameFor('/logs')).toBe('System · Logs');
    expect(pageTabs('/logs').find((t) => t.active).label).toBe('Logs');
    expect(testerPageAllowed('/logs')).toBe(false);
  });
});
