// T-1283 (the Development page moved 463 KB in its first 10 s; 1.1 of the board's 1.7 MB were the tickets' details):
// the board read sends lean rows (lib/dev-board-view.js leanItem) from app/api/development/board, and the page draws the
// SAME panels, groups, ages and recommendations from them; a ticket's details come per ticket (?ticket=) and the search
// over them from ?q=. Fixed clock; SIMULATED rows whose area, goal, recommendation or age come only from their details.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {gunzipSync} from 'node:zlib';
import {boardView, leanItem, searchText} from '../lib/dev-board-view.js';

const NOW = Date.parse('2026-10-24T12:00:00+05:30');
const row = (id, state, title, extra = {}) => ({id, state, title, category: 'TASK', owner: 'Claude', reviewer: 'Codex',
  reported_status: state, scope: '', section: 'SIMULATED board', dates: {}, ...extra});
const ITEMS = [
  row('T-9101', 'IN PROGRESS', 'Make it quicker', {scope: 'The candle cache of the charts. Owner 20 Oct asked.'}),   // area + age from details
  row('T-9102', 'TODO', 'Decide: the paper spread', {owner: 'User', scope: 'Recommend: raise it to the measured value. ' + 'x'.repeat(4000)}),
  row('T-9103', 'DONE', 'Fix the strike list', {reported_status: 'DONE; verified 23 Oct live', scope: 'Options page, expiry picker'}),
  row('T-9104', 'IN REVIEW', 'Delete the old copies', {scope: 'duplicate news rows removed', dates: {built: '2026-10-22'}}),
  {id: 'D-91', state: 'UNKNOWN', category: 'DECISION', title: 'Renew Kite Connect', owner: 'User', reviewer: '', section: 'Decisions',
    reported_status: 'PENDING since 18 Oct', scope: 'Options: renew now or let it lapse.'},
];
const summary = view => ({
  rows: view.rows.map(r => [r.id, r.stage, r.area, r.goal, r.days, r.age, r.dateNote, r.stuck, r.title, r.status]),
  waiting: view.waiting.map(w => [w.id, w.kind, w.recommendation]),
  flow: view.flow.map(s => [s.id, s.count, s.stuck, s.oldest]),
  goals: view.goals.map(g => [g.name, g.total, g.open.length, g.stuck, g.recent]),
  changed: view.changed.map(g => [g.name, g.items.map(i => i.id)]),
  release: view.release.map(g => [g.name, g.items.map(i => i.id)]),
});

describe('lean board rows', () => {
  it('leave out the details and give the same view as the full rows', () => {
    const lean = ITEMS.map(r => leanItem(r, NOW));
    expect(lean.every(r => !('scope' in r))).toBe(true);
    expect(lean.find(r => r.id === 'T-9102').has_details).toBe(true);
    expect(JSON.stringify(lean).length).toBeLessThan(JSON.stringify(ITEMS).length / 2);
    expect(summary(boardView(lean, NOW))).toEqual(summary(boardView(ITEMS, NOW)));
    // what came only from the details is still there
    const view = boardView(lean, NOW);
    expect(view.rows.find(r => r.id === 'T-9101')).toMatchObject({area: 'Charts', days: 4});
    expect(view.waiting.find(w => w.id === 'T-9102').recommendation).toMatch(/^Raise it to the measured value/);
    expect(view.waiting.find(w => w.id === 'D-91').recommendation).toMatch(/^Options: Renew now or let it lapse/);
  });

  it('the search words are the same rule for the page and the board read', () => {
    expect(searchText(ITEMS[3])).toContain('duplicate news rows removed');
    expect(searchText(leanItem(ITEMS[3], NOW))).not.toContain('duplicate news');   // the page then asks the board read
  });
});

describe('GET /api/development/board (the route handler)', () => {
  afterEach(() => vi.unstubAllGlobals());
  const BOARD = {items: ITEMS, revision: 'rev1', task_count: 4, source: 'SIMULATED board', updated_at: '2026-10-24T06:00:00Z'};
  const call = async (query = '', headers = {}) => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(BOARD), {status: 200, headers: {'content-type': 'application/json'}})));
    const {GET} = await import('../app/api/development/board/route.js');
    return GET(new Request(`http://127.0.0.1:3000/api/development/board${query}`, {headers}));
  };
  const body = async res => JSON.parse(res.headers.get('content-encoding') === 'gzip' ? gunzipSync(Buffer.from(await res.arrayBuffer())).toString() : await res.text());

  it('answers lean rows, gzipped, with an ETag; the same ETag is a 304', async () => {
    const res = await call('', {'accept-encoding': 'gzip, br'});
    expect(res.status).toBe(200);
    expect(res.headers.get('content-encoding')).toBe('gzip');
    const etag = res.headers.get('etag');
    expect(etag).toMatch(/^"rev1-2026-\d\d-\d\d"$/);
    const out = await body(res);
    expect(out.lean).toBe(true);
    expect(out.items.map(r => r.id)).toEqual(ITEMS.map(r => r.id));
    expect(out.items.some(r => 'scope' in r)).toBe(false);
    const again = await call('', {'if-none-match': etag});
    expect(again.status).toBe(304);
  });

  it('?ticket= gives one full row; ?q= finds tickets by words only their details hold', async () => {
    const one = await body(await call('?ticket=T-9104'));
    expect(one.item.scope).toBe('duplicate news rows removed');
    expect((await call('?ticket=T-0')).status).toBe(404);
    expect((await body(await call('?q=NEWS%20ROWS'))).ids).toEqual(['T-9104']);
  });

  it('a board the server refuses says why, never an empty board', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({detail: 'Shared task sheet unavailable'}), {status: 503})));
    const {GET} = await import('../app/api/development/board/route.js');
    const res = await GET(new Request('http://127.0.0.1:3000/api/development/board'));
    expect(res.status).toBe(503);
    expect((await res.json()).detail).toBe('Shared task sheet unavailable');
  });
});
