// T-2589 / T-2554 (owner 1 Nov 2026: "our board still doesn't feel dynamic"; "95 to do" but those tickets could not be
// seen): the Development page shows the releases from the host deploy log (when in IST, the commit, the outcome in plain
// words, what shipped), a Today line (releases today, tickets that moved today), and every count opens the full list of
// its section, paged by the server. Old code: a "tickets closed per day" strip, counts that opened nothing, and "Show
// all N" listed only the rows the summary had sent. SIMULATED rows and releases, fixed clock, mini DOM; behaviour only.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {installMiniDom} from './support/mini-dom.js';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {releaseRows, todayLine, todayTickets, sectionUrl, stateWords, boardView, filterRows, VIEW} from '../lib/dev-board-view.js';

const NOW = Date.parse('2026-11-01T10:00:00+05:30');
const row = (id, state, title, extra = {}) => ({id, state, title, category: 'TASK', owner: 'Claude', reviewer: 'Codex',
  reported_status: state, section: 'SIMULATED board', dates: {}, ...extra});
const TODO = Array.from({length: 250}, (_, i) => row(`T-${7000 + i}`, 'TODO', `P2 · SIMULATED idea ${i}`, {dates: {created: '2026-10-20'}}));
const SUMMARY = {
  source: 'SIMULATED board', updated_at: '2026-11-01T00:00:00Z', lean: true,
  items: TODO.slice(0, 12),   // the summary sends a capped set
  counts: {needs_you: 0, in_progress: 0, todo: 250, built: 0, finished_week: 0},
  releases: [
    {time: '2026-11-01T09:44:38+05:30', sha8: '45b061c4', services: 'all', outcome: 'deployed, check passed', tone: 'ok',
      tickets: [{id: 'T-2584', title: 'P3 S3 · Shell health stops waiting on the operations board', state: 'DONE'}], note: ''},
    {time: '2026-10-31T20:26:02+05:30', sha8: 'd4127a60', services: 'all', outcome: 'rolled back to d4127a60 after 1b0a1e16', tone: 'rollback',
      tickets: [], note: 'every service at d4127a60; no ticket names this commit'},
  ],
  releases_basis: 'One row per deploy, rollback or hotfix, from the host deploy log.',
  today_activity: {day: '2026-11-01', releases: 1, moves: {done: 2, built: 3}, changed_count: 5,
    changed: [{id: 'T-2584', title: 'P3 · Shell health', change: 'done'}]},
};
const reads = vi.hoisted(() => []);
const answers = vi.hoisted(() => new Map());
vi.mock('../components/ui/use-now', async (orig) => ({...(await orig()), useAgeNow: () => NOW}));
vi.mock('@/lib/use-live-query', () => ({useLiveQuery: ({url, enabled = true}) => {
  if (!enabled) return {data: undefined, isFetching: false, updatedAt: NOW, error: null, refetch: () => {}};
  reads.push(url);
  let data;
  if (url.endsWith('?summary=1')) data = SUMMARY;
  const m = /section=(\w+)&offset=(\d+)&limit=(\d+)/.exec(url);
  if (m) {
    const rows = m[1] === 'todo' ? TODO : [];
    if (!answers.has(url)) answers.set(url, {section: m[1], total: rows.length, matched: rows.length, offset: +m[2], limit: +m[3], items: rows.slice(+m[2], +m[2] + +m[3])});
    data = answers.get(url);   // one answer per URL, as the query cache keeps it
  }
  return {data, isFetching: false, updatedAt: NOW, error: null, refetch: () => {}};
}}));

let createRoot;
beforeAll(async () => {
  installMiniDom();
  // the mini DOM has no <select>.options; React's select sets the chosen option through it (the section's filters)
  const make = document.createElement;
  document.createElement = tag => {
    const node = make(tag);
    if (String(tag).toLowerCase() === 'select') Object.defineProperty(node, 'options', {get: () => node.childNodes.filter(c => c.tagName === 'OPTION')});
    return node;
  };
  globalThis.window = globalThis;
  globalThis.location = {search: '', pathname: '/development', origin: 'http://localhost', href: 'http://localhost/development'};
  globalThis.history = {state: null, replaceState: () => {}};
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  ({createRoot} = await import('react-dom/client'));
});
afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

const all = (node, attr) => node.querySelectorAll(`[${attr}]`);
const press = node => { const key = Object.keys(node).find(k => k.startsWith('__reactProps$')); node[key].onClick({preventDefault() {}}); };

describe('the releases and the Today line (view model)', () => {
  it('a release reads its IST time, commit, outcome in words and the tickets it shipped; else the row\'s own words', () => {
    const [first, second] = releaseRows(SUMMARY.releases);
    expect(first.when).toBe('1 Nov, 09:44 IST');
    expect([first.commit, first.outcome]).toEqual(['45b061c4', 'deployed, check passed']);
    expect(first.tickets).toEqual([{id: 'T-2584', title: 'Shell health stops waiting on the operations board'}]);
    expect(second.tickets).toEqual([]);
    expect(second.note).toContain('no ticket names this commit');
  });
  it('the Today line says the releases today and the tickets that moved, in words', () => {
    expect(todayLine(SUMMARY.today_activity)).toBe('Today: 1 release · 5 tickets moved: 2 finished, 3 built');
    expect(todayLine({day: '2026-11-01', releases: 0, moves: {}, changed_count: 0})).toBe('Today: no release yet · no ticket moved yet');
    expect(todayTickets(SUMMARY.today_activity)).toEqual([{id: 'T-2584', title: 'Shell health', move: 'finished'}]);
  });
  it('a section page URL names the section, the page and the words', () => {
    expect(sectionUrl('/api/development/board?summary=1', 'todo', 100, 100, 'chart')).toBe(
      '/api/development/board?summary=1&section=todo&offset=100&limit=100&q=chart');
  });
  it('a section row says its state in plain words and its last recorded change; the filters keep the server order', () => {
    const rows = boardView([row('T-1', 'IN REVIEW', 'P1 · x', {dates: {created: '2026-10-20', built: '2026-10-31'}}),
      row('T-2', 'TODO', 'P3 · y', {owner: 'Codex'})], NOW).rows;
    expect(stateWords(rows[0])).toBe('Built · last change 31 Oct');
    expect(stateWords(rows[1])).toBe('Idea · no change recorded');
    const any = {owner: 'All', category: 'All', stage: 'All', area: 'All', goal: 'All', priority: 'All', severity: 'All', query: ''};
    expect(filterRows(rows, any).map(r => r.id)).toEqual(['T-1', 'T-2']);
    expect(filterRows(rows, {...any, owner: 'Codex'}).map(r => r.id)).toEqual(['T-2']);
  });
});

describe('the Development page', () => {
  it('shows the Releases section and the Today line, and no ticket-count history', async () => {
    const {default: DevelopmentBoard} = await import('../components/DevelopmentBoard.jsx');
    const host = document.createElement('div');
    const root = createRoot(host);
    act(() => root.render(<QueryClientProvider client={new QueryClient()}><DevelopmentBoard /></QueryClientProvider>));
    const text = host.textContent;
    expect(all(host, 'data-release').map(n => n.getAttribute('data-release'))).toEqual(['45b061c4', 'd4127a60']);
    expect(text).toContain('1 Nov, 09:44 IST · deployed, check passed');
    expect(text).toContain('rolled back to d4127a60');
    expect(text).toContain('Today: 1 release · 5 tickets moved: 2 finished, 3 built');
    expect(text).not.toContain('tickets closed');
    act(() => root.unmount());
  });

  it('a count opens the full section from the server, page by page, beyond the rows the summary sent', async () => {
    const {default: DevelopmentBoard} = await import('../components/DevelopmentBoard.jsx');
    const host = document.createElement('div');
    const root = createRoot(host);
    act(() => root.render(<QueryClientProvider client={new QueryClient()}><DevelopmentBoard /></QueryClientProvider>));
    const buttons = all(host, 'data-open-section');
    expect(new Set(buttons.map(b => b.getAttribute('data-open-section')))).toEqual(
      new Set(['needs_you', 'in_progress', 'todo', 'built', 'finished_week']));   // every count opens its list
    reads.length = 0;
    act(() => press(buttons.find(b => b.getAttribute('data-open-section') === 'todo')));
    expect(reads).toContain(`/api/development/board?summary=1&section=todo&offset=0&limit=${VIEW.sectionPage}`);
    expect(all(host, 'data-section')[0].getAttribute('data-section')).toBe('todo');
    expect(all(host, 'data-ticket')).toHaveLength(VIEW.sectionPage);           // the first page, not the 12 sent
    expect(host.textContent).toContain(`${VIEW.sectionPage} of 250 shown`);
    act(() => press(all(host, 'data-testid').find(n => n.getAttribute('data-testid') === 'dev-section-more')));
    expect(reads).toContain(`/api/development/board?summary=1&section=todo&offset=${VIEW.sectionPage}&limit=${VIEW.sectionPage}`);
    expect(all(host, 'data-ticket')).toHaveLength(2 * VIEW.sectionPage);
    act(() => root.unmount());
  });
});
