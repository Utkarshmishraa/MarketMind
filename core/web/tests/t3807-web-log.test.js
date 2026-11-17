// T-3807 (owner 17 Nov 2026: "web is not showing any logs"; docker logs web printed one line in total): the web server's
// own lines, in the same shape as every Python service (level of three + one plain sentence), quiet when all is well.
// Fixed clock, a fake writer; no server, no network.
import { describe, expect, it } from 'vitest';
import { cleanPath, createWebLog, whatWords } from '../lib/server-log.mjs';
import { DEFAULT_LEVEL, LEVEL_CHOICES, levelTitle, levelWord, rowFacts, rowLevel } from '../components/logs/logs-model.js';

function harness(opts = {}) {
  const lines = [];
  const clock = { t: 1_000_000 };
  const log = createWebLog({ write: (s) => lines.push(s), now: () => clock.t, ...opts });
  return { lines, clock, log };
}

describe('the web server says what it is doing', () => {
  it('start-up names the build and the port', () => {
    const { lines, log } = harness();
    log.started({ build: 'd1f2acbfa9e8', hostname: '0.0.0.0', port: 3000 });
    expect(lines).toEqual(['INFO  Starting: web server (build d1f2acbfa)', 'INFO  Ready: answering pages and reads on 0.0.0.0:3000']);
  });

  it('a normal request prints nothing; a summary per period counts it', () => {
    const { lines, clock, log } = harness();
    for (let i = 0; i < 1234; i += 1) log.request({ method: 'GET', url: '/api/ideas/monitor?x=1', status: 200, ms: 40 });
    expect(lines).toEqual([]);
    clock.t += 300000;
    log.sweep();
    expect(lines).toEqual(['INFO  Working: answered 1,234 pages and reads in the last 5 min (0 slow, 0 failed)']);
  });

  it('a failed proxied read says the route, status, time and what happens next; never the query', () => {
    const { lines, log } = harness();
    log.request({ method: 'GET', url: '/api/ideas/monitor?token=abc&account=ZX1234', status: 503, ms: 120 });
    expect(lines).toEqual(['WARN  A read of the ideas service failed: /api/ideas/monitor answered 503 after 120 ms '
      + '(the service is not answering, it may be restarting; the page retries by itself)']);
    expect(lines.join(' ')).not.toMatch(/token|account|ZX1234/);
  });

  it('a slow page is said once and its repeats are counted; a stream is never slow', () => {
    const { lines, clock, log } = harness();
    log.request({ method: 'GET', url: '/ideas', status: 200, ms: 2400 });
    clock.t += 1000;
    log.request({ method: 'GET', url: '/ideas', status: 200, ms: 3100 });
    log.request({ method: 'GET', url: '/api/shell/stream', status: 200, ms: 600000, stream: true });
    expect(lines).toEqual(['WARN  A page was slow: /ideas took 2.4 s (answered 200)']);
    clock.t += 300000;
    log.sweep();
    expect(lines.slice(1)).toEqual([
      'WARN  A page was slow: /ideas took 2.4 s (answered 200) (1 more time in the last 5 min)',
      'INFO  Working: answered 3 pages and reads in the last 5 min (2 slow, 0 failed)']);
  });

  it('a server error names the page and its kind, not the stack', () => {
    const { lines, log } = harness();
    log.serverError({ path: '/trades/8f14e45fceea167a5a36dedd4bea2543?tab=1', kind: 'render', name: 'TypeError' });
    expect(lines).toEqual(['WARN  The web server could not answer the page /trades/:id (TypeError); the page shows an '
      + 'error card and the details are on the Logs page']);
  });

  it('a quiet server still says it is working every 15 minutes', () => {
    const { lines, clock, log } = harness();
    clock.t += 900000;
    log.sweep();
    expect(lines).toEqual(['INFO  Working: no requests in the last 15 min']);
  });

  it('track(): a request is counted once on finish; a slow request the browser left is said; nothing throws', async () => {
    const { EventEmitter } = await import('node:events');
    const { lines, clock, log } = harness();
    const res = () => Object.assign(new EventEmitter(), { statusCode: 200, writableFinished: false, getHeader: () => 'text/html' });
    let t = 0;
    const timer = () => t;
    const done = res();
    log.track({ method: 'GET', url: '/home' }, done, timer);
    t = 50; done.writableFinished = true; done.emit('finish'); done.emit('close');   // close after finish: still once
    const left = res();
    log.track({ method: 'GET', url: '/api/ideas/monitor' }, left, timer);
    t = 2650; left.emit('close');                                                       // the browser left first
    const broken = Object.defineProperty(new EventEmitter(), 'statusCode', { get() { throw new Error('gone'); } });
    log.track({ method: 'GET', url: '/x' }, broken, timer);
    expect(() => broken.emit('finish')).not.toThrow();
    expect(() => log.track(null, null)).not.toThrow();
    expect(lines).toEqual(['WARN  A read of the ideas service was left before its answer: /api/ideas/monitor had waited 2.6 s']);
    clock.t += 300000;
    log.sweep();
    expect(lines.at(-1)).toBe('INFO  Working: answered 2 pages and reads in the last 5 min (1 slow, 0 failed)');
  });

  it('ids leave the path; words name the service', () => {
    expect(cleanPath('/api/trades/1234567/observations?x=1')).toBe('/api/trades/:id/observations');
    expect(whatWords('POST', '/api/trades/active')).toBe('A write of the trades service');
  });
});

describe('the Logs page filters by the three owner levels', () => {
  it('opens on warnings and alerts; Needs you shows alerts only', () => {
    expect(DEFAULT_LEVEL).toBe('WARN');
    expect(LEVEL_CHOICES.map((c) => c.id)).toEqual(['WARN', 'ALERT', '']);
    expect(levelTitle('ALERT')).toBe('Needs you, newest first');
    expect(levelTitle('')).toBe('All lines, newest first');
  });

  it('a row shows its owner level (an ERROR the owner need not act on is a Warning)', () => {
    const row = { id: 1, service: 'ideas', level: 'ERROR', owner_level: 'WARN', message: 'x', data: {} };
    expect(rowLevel(row)).toBe('WARN');
    expect(levelWord(rowLevel(row))).toBe('Warning');
    expect(rowFacts(row).facts).toContainEqual(['Level', 'Warning']);
    expect(levelWord(rowLevel({ level: 'ERROR', owner_level: 'ALERT' }))).toBe('Alert');
    expect(rowLevel({ level: 'WARNING' })).toBe('WARNING');   // an older answer without owner levels
  });
});
