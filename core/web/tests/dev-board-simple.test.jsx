// Owner 30 Oct 2026: "can we simplify the dev board, it's too complex to understand right now", "no pending list?",
// "tickets should be prioritised". The Development page shows one summary sentence and four sections (Needs you, Being
// built now, Still to do, Finished this week); every card says its priority in a plain word and the open sections are
// sorted by it; the old flow strip, "By goal" view and the "What changed for you" / "In the next release" panels are
// gone. SIMULATED board rows and a fixed clock; behaviour only (no layout values). Fails on the old page.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {boardView, priorityOf, priorityWord, plainTitle, stripPrefixes} from '../lib/dev-board-view.js';

const NOW = Date.parse('2026-10-30T06:00:00+05:30');
const row = (id, state, title, extra = {}) => ({id, state, title, category: 'TASK', owner: 'Claude', reviewer: 'Codex',
  reported_status: state, scope: '', section: 'SIMULATED board', dates: {}, ...extra});
const ITEMS = [
  row('T-9301', 'TODO', 'P3 · Tidy the footer words', {dates: {created: '2026-10-01'}}),
  row('T-9302', 'TODO', 'P0 · Desk alerts stop on a stale quote', {dates: {created: '2026-10-29'}}),
  row('T-9303', 'BLOCKED', 'P1 · Charts wait for the cache', {dates: {created: '2026-10-20'}}),
  row('T-9304', 'TODO', 'Untitled cleanup idea', {dates: {created: '2026-10-25'}}),
  row('T-9305', 'IN PROGRESS', 'P2 · Options strike list loads faster', {dates: {started: '2026-10-29'}}),
  row('T-9306', 'IN PROGRESS', 'P0 · Morning readiness check', {dates: {started: '2026-10-30'}}),
  row('T-9307', 'TODO', 'P1 · OWNER DECISION - Raise the paper-cost spread', {owner: 'User', scope: 'Recommend: raise it to the measured value'}),
  row('T-9308', 'DONE', 'P2 · Desk cards stopped shuffling', {dates: {done: '2026-10-29'}}),
  row('T-9309', 'DONE', 'P2 · Old chart fix', {dates: {done: '2026-10-10'}}),
  row('T-9310', 'IN REVIEW', 'P2 · Trades journal import', {dates: {built: '2026-10-28'}}),
  row('T-9311', 'DONE', 'P1 · Backtest replay speed', {dates: {done: '2026-10-30'}}),
];
const ids = list => list.map(r => r.id);

vi.mock('../components/ui/use-now', async (orig) => ({...(await orig()), useAgeNow: () => NOW}));
vi.mock('@/lib/use-live-query', () => ({useLiveQuery: ({url, enabled = true}) => ({
  data: enabled && url.startsWith('/api/development/board') && !url.includes('ticket=') ? {items: ITEMS, source: 'SIMULATED board', updated_at: '2026-10-30T00:00:00Z'} : undefined,
  isFetching: false, updatedAt: NOW, error: null, refetch: () => {}})}));

describe('priority words', () => {
  it('reads the title prefix as a plain word and shows the title without it', () => {
    expect(['P0 · a', 'P1 · a', 'P2 - a', 'P3: a', 'a'].map(priorityWord)).toEqual(['urgent', 'high', 'normal', 'low', 'no priority']);
    expect(priorityOf('**P1 · x')).toBe('P1');
    expect(stripPrefixes('P2 - OWNER DECISION - Keep the spread')).toBe('Keep the spread');
    expect(plainTitle('P2 · Use plain wording on the Desk')).toBe('Use plain wording on the Desk');
  });
});

describe('the simplified board view', () => {
  const view = boardView(ITEMS, NOW);
  it('four sections; open work sorted by priority first, then age', () => {
    expect(ids(view.waiting)).toEqual(['T-9307']);
    expect(view.waiting[0]).toMatchObject({title: 'Raise the paper-cost spread', priorityWord: 'high', recommendation: 'Raise it to the measured value'});
    expect(ids(view.building)).toEqual(['T-9306', 'T-9305']);
    expect(ids(view.todo)).toEqual(['T-9302', 'T-9303', 'T-9301', 'T-9304']);   // urgent, high, low, no priority
    expect(ids(view.finished)).toEqual(['T-9311', 'T-9308']);                    // newest first, last 7 days only
  });
  it('one summary sentence', () => {
    expect(view.summary).toBe('1 needs you · 2 being built · 4 still to do · 1 waiting for a live check · 2 finished this week');
  });
});

describe('the Development page', async () => {
  const {default: DevelopmentBoard} = await import('../components/DevelopmentBoard.jsx');
  const html = renderWithQuery(<DevelopmentBoard />);
  const section = id => { const m = html.match(new RegExp(`data-panel="${id}"[\\s\\S]*?</section>`)); return m ? m[0] : ''; };

  it('shows the summary sentence and the four sections in order, and none of the old parts', () => {
    expect(html).toContain('1 needs you · 2 being built · 4 still to do · 1 waiting for a live check · 2 finished this week');
    const order = ['needs-you', 'building', 'todo', 'finished'].map(id => html.indexOf(`data-panel="${id}"`));
    expect(order.every(i => i >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    for (const gone of ['data-testid="dev-flow"', 'data-testid="dev-goals"', 'data-panel="changed"', 'data-panel="release"', 'data-dev-view-tab="goals"', 'What changed for you', 'In the next release', 'By goal'])
      expect(html).not.toContain(gone);
    expect(html).toContain('data-dev-view-tab="list"');
  });
  it('every card says its priority in a word; titles carry no priority prefix or owner-decision code', () => {
    expect(section('todo')).toMatch(/data-ticket="T-9302"[\s\S]*?data-priority="urgent"/);
    expect(section('todo')).toMatch(/data-ticket="T-9304"[\s\S]*?data-priority="no priority"/);
    expect(section('finished')).toContain('data-priority="high"');
    expect(html).not.toMatch(/>P[0-3] [·-]/);
    expect(html).not.toContain('OWNER DECISION');
    expect(section('needs-you')).toContain('Raise the paper-cost spread');
  });
  it('Finished this week groups by area; an empty section says so plainly', () => {
    expect(section('finished')).toContain('data-group="Backtest"');
    const empty = boardView([], NOW);
    expect(empty.summary).toBe('0 need you · 0 being built · 0 still to do · 0 waiting for a live check · 0 finished this week');
  });
});
