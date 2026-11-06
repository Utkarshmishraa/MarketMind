// T-3133: a failed chunk reloads once and never twice; any other crash shows the plain card; the record carries no personal
// fields. The boundary files are rendered through a real React error boundary (Next's contract: {error, reset}).
import {Component, act} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {readFileSync} from 'node:fs';
import {afterAll, beforeAll, beforeEach, describe, expect, it, vi} from 'vitest';
import {installMiniDom} from './support/mini-dom.js';

const sent = vi.hoisted(() => ({events: [], flushes: []}));
vi.mock('../lib/telemetry', () => ({
  recordEvent: (event, data) => sent.events.push({event, data}),
  flush: (options) => sent.flushes.push(options),
}));

import {CHUNK_OK_MS, CHUNK_RELOAD_KEY, PAGE_CRASH_EVENT, boundaryOpened, clearChunkFlagWhenHealthy, crashRecord, isChunkError, noteBuilds, plainMessage, reloadOnce} from '../lib/page-crash';
import PageError from '../app/error.jsx';
import GlobalError from '../app/global-error.jsx';

const memoryStorage = () => {
  const kept = new Map();
  return {getItem: (k) => (kept.has(k) ? kept.get(k) : null), setItem: (k, v) => kept.set(k, String(v)), removeItem: (k) => kept.delete(k)};
};
const chunkError = () => Object.assign(new Error('Loading chunk 4512 failed.'), {name: 'ChunkLoadError'});

describe('a chunk error', () => {
  it.each([
    [chunkError()],
    [new Error('Loading CSS chunk 77 failed.')],
    [new TypeError('Failed to fetch dynamically imported module: https://x/_next/a.js')],
    [new TypeError('error loading dynamically imported module')],
    [new TypeError('Importing a module script failed.')],
  ])('is recognised: %s', (error) => { expect(isChunkError(error)).toBe(true); });

  it('is not any other error', () => {
    expect(isChunkError(new TypeError("Cannot read properties of undefined (reading 'x')"))).toBe(false);
    expect(isChunkError(undefined)).toBe(false);
  });

  it('reloads once and not twice', () => {
    const storage = memoryStorage(), reload = vi.fn();
    expect(reloadOnce(storage, reload)).toBe(true);
    expect(reloadOnce(storage, reload)).toBe(false);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('never reloads when the flag cannot be kept: blocked storage could otherwise loop', () => {
    const reload = vi.fn(), blocked = {getItem: () => null, setItem: () => { throw new Error('denied'); }};
    expect(reloadOnce(blocked, reload)).toBe(false);
    expect(reloadOnce(null, reload)).toBe(false);
    expect(reload).not.toHaveBeenCalled();
  });
});

describe('the flag is cleared on success only', () => {
  beforeEach(() => { vi.useFakeTimers(); return () => vi.useRealTimers(); });

  it('goes after a healthy stretch, and a later release gets its own one reload', () => {
    const storage = memoryStorage(), reload = vi.fn();
    reloadOnce(storage, reload);
    clearChunkFlagWhenHealthy(storage);
    vi.advanceTimersByTime(CHUNK_OK_MS - 1);
    expect(storage.getItem(CHUNK_RELOAD_KEY)).toBe('1');
    vi.advanceTimersByTime(1);
    expect(storage.getItem(CHUNK_RELOAD_KEY)).toBe(null);
    expect(reloadOnce(storage, reload)).toBe(true);
  });

  it('outlasts the 120 s a chunk may take to fail, so a slow failure cannot loop', () => {
    expect(CHUNK_OK_MS).toBeGreaterThan(120000);
  });

  it('stays while a crash is showing, then goes once it is gone', () => {
    const storage = memoryStorage();
    reloadOnce(storage, vi.fn());
    const close = boundaryOpened();
    clearChunkFlagWhenHealthy(storage);
    vi.advanceTimersByTime(CHUNK_OK_MS * 3);
    expect(storage.getItem(CHUNK_RELOAD_KEY)).toBe('1');
    close();
    vi.advanceTimersByTime(CHUNK_OK_MS);
    expect(storage.getItem(CHUNK_RELOAD_KEY)).toBe(null);
  });

  it('a page unload cancels the wait', () => {
    const storage = memoryStorage();
    reloadOnce(storage, vi.fn());
    clearChunkFlagWhenHealthy(storage)();
    vi.advanceTimersByTime(CHUNK_OK_MS * 2);
    expect(storage.getItem(CHUNK_RELOAD_KEY)).toBe('1');
  });
});

describe('what is recorded', () => {
  it('is the fixed list of fields, with no personal data', () => {
    const error = Object.assign(new Error('failed for trader@example.com at https://x/a?token=abc&user=9 phone 9876543210 key abcdefghijklmnopqrstuvwxyz0123456789'), {digest: '123abc', stack: 'at secret.js'});
    const record = crashRecord(error, 'page', '/personal-trades?account=AB1234#row', {build: 'aaaa', serverBuild: 'bbbb'});
    expect(Object.keys(record).sort()).toEqual(['build', 'digest', 'kind', 'message', 'page', 'server_build', 'where']);
    expect(record).toMatchObject({kind: 'render', where: 'page', digest: '123abc', page: '/personal-trades', build: 'aaaa', server_build: 'bbbb'});
    const text = JSON.stringify(record);
    for (const word of ['trader', 'example.com', 'token=', 'user=9', '9876543210', 'abcdefghijklmnopqrstuvwxyz', 'AB1234', 'account', 'secret.js']) expect(text).not.toContain(word);
  });

  it('keeps the words that say what failed, and cuts a long message', () => {
    expect(plainMessage(chunkError())).toBe('Loading chunk 4512 failed.');
    expect(plainMessage(new Error('x'.repeat(31).replace(/x/g, 'x ').repeat(40))).length).toBe(300);
  });

  it('says unknown, never a blank, before the shell has read a build', () => {
    expect(crashRecord(new Error('x'), 'root', '/news', {build: '', serverBuild: ''})).toMatchObject({build: 'unknown', server_build: 'unknown'});
  });
});

describe('the boundary files (Next.js contract)', () => {
  let createRoot, reload, restoreConsole;

  beforeAll(async () => {
    installMiniDom();
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    ({createRoot} = await import('react-dom/client'));
    restoreConsole = vi.spyOn(console, 'error').mockImplementation(() => {});   // React reports the caught throw
  });
  afterAll(() => { restoreConsole.mockRestore(); delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

  beforeEach(() => {
    sent.events.length = 0; sent.flushes.length = 0;
    reload = vi.fn();
    window.sessionStorage = memoryStorage();
    window.location = {pathname: '/news', search: '?symbol=X', reload};
    noteBuilds('aaaa', 'bbbb');
  });

  class Boundary extends Component {
    state = {error: null};
    static getDerivedStateFromError(error) { return {error}; }
    render() {
      const {error} = this.state;
      return error ? <PageError error={error} reset={this.props.reset} /> : this.props.children;
    }
  }
  const Throws = ({error}) => { throw error; };

  function renderCrash(error, reset = () => {}) {
    const host = document.createElement('div');
    act(() => createRoot(host).render(<Boundary reset={reset}><Throws error={error} /></Boundary>));
    return host;
  }

  it('a render error shows the card, records it once and does not reload', () => {
    const text = renderCrash(new TypeError('boom')).textContent;
    expect(text).toContain('This page stopped working');
    expect(text).toContain('Try again');
    expect(text).toContain('Reload');
    expect(text).toContain('The header, alerts and sound keep running.');
    expect(text).not.toContain('boom');   // plain words on screen: the raw error goes to the record only
    expect(reload).not.toHaveBeenCalled();
    expect(sent.events).toEqual([{event: PAGE_CRASH_EVENT, data: {kind: 'render', where: 'page', message: 'boom', digest: '', page: '/news', build: 'aaaa', server_build: 'bbbb'}}]);
    expect(sent.flushes).toEqual([{keepalive: true}]);
  });

  it('a chunk error reloads, then the same crash after that reload shows the card', () => {
    const first = renderCrash(chunkError());
    expect(reload).toHaveBeenCalledTimes(1);
    expect(first.textContent).toContain('Loading the new version');
    expect(first.textContent).not.toContain('Try again');
    expect(window.sessionStorage.getItem(CHUNK_RELOAD_KEY)).toBe('1');

    const second = renderCrash(chunkError());   // the page after the reload: sessionStorage survives it
    expect(reload).toHaveBeenCalledTimes(1);
    expect(second.textContent).toContain('This page could not load');
    expect(second.textContent).toContain('Try again');
    expect(sent.events.map(e => e.data.kind)).toEqual(['chunk', 'chunk']);
  });

  it('the root boundary brings its own html and body and says alerts have stopped', () => {
    const html = renderToStaticMarkup(<GlobalError error={new Error('boom')} reset={() => {}} />);
    expect(html).toMatch(/^<html/);
    expect(html).toContain('<body');
    expect(html).toContain('Alerts and sound are stopped on this tab');
    expect(html).not.toContain('keep running');
  });

  it('a backtest crash reaches the same boundary: no route keeps its own that skips the reload', () => {
    expect(() => readFileSync(new URL('../app/backtesting/error.jsx', import.meta.url))).toThrow();
  });

  it('the shell clears the flag and hands over the builds', () => {
    const shell = readFileSync(new URL('../components/shell/Shell.jsx', import.meta.url), 'utf8');
    expect(shell).toMatch(/clearChunkFlagWhenHealthy\(\)/);
    expect(shell).toMatch(/noteBuilds\(firstBuild\.current, /);
  });
});
