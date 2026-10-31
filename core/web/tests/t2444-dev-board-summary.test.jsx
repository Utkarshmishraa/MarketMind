// T-2444 (owner 30 Oct 2026: the Dev board gets a fast summary first): the first view is read from the summary read
// (the few rows it draws + the true counts + tickets closed per day), never the whole list; the owner's items come first
// (act now), then what is being built, what shipped, a short release history; the full list sits behind its filters and
// is read only when All tickets is open. SIMULATED rows, fixed clock; behaviour only (no layout values).
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {boardView, historyRows, listRows, truncationNote} from '../lib/dev-board-view.js';

const NOW = Date.parse('2026-10-30T06:00:00+05:30');
const row = (id, state, title, extra = {}) => ({id, state, title, category: 'TASK', owner: 'Claude', reviewer: 'Codex',
  reported_status: state, section: 'SIMULATED board', dates: {}, ...extra});
const SUMMARY = {
  source: 'SIMULATED board', updated_at: '2026-10-30T00:00:00Z', lean: true,
  items: [
    row('T-9501', 'TODO', 'P1 · Raise the paper spread', {owner: 'User'}),
    row('T-9502', 'IN PROGRESS', 'P0 · Morning check', {dates: {started: '2026-10-30'}}),
    row('T-9503', 'TODO', 'P2 · Tidy the footer', {dates: {created: '2026-10-29'}}),
    row('T-9504', 'DONE', 'P2 · Desk cards stop shuffling', {dates: {done: '2026-10-29'}}),
  ],
  // the true numbers of the whole board: far more than the few rows sent
  counts: {needs_you: 1, in_progress: 3, todo: 250, built: 40},
  closed_per_day: [{day: '2026-10-28', closed: 0}, {day: '2026-10-29', closed: 3}, {day: '2026-10-30', closed: 1}],
  history_basis: 'Tickets closed per day, from the days the task database recorded.',
};
const reads = [];
vi.mock('../components/ui/use-now', async (orig) => ({...(await orig()), useAgeNow: () => NOW}));
vi.mock('@/lib/use-live-query', () => ({useLiveQuery: ({url, enabled = true}) => {
  if (enabled) reads.push(url);
  return {data: enabled && url.endsWith('?summary=1') ? SUMMARY : undefined, isFetching: false, updatedAt: NOW, error: null, refetch: () => {}};
}}));

describe('the summary view model', () => {
  it('the sentence says the true counts of the whole board, not of the rows sent', () => {
    const view = boardView(SUMMARY.items, NOW, SUMMARY.counts);
    expect(view.summary).toBe('1 needs you · 3 being built · 250 still to do · 40 waiting for a live check · 1 finished this week');
    expect(view.todo).toHaveLength(1);
  });
  it('without counts the sentence counts the rows (the full list)', () => {
    expect(boardView(SUMMARY.items, NOW).summary).toBe('1 needs you · 1 being built · 1 still to do · 0 waiting for a live check · 1 finished this week');
  });
  it('T-2476: a capped section keeps its true count and says how many rows it shows', () => {
    const items = Array.from({length: 40}, (_, i) => row(`T-${9600 + i}`, 'DONE', `P2 · done ${i}`, {dates: {done: '2026-10-29'}}));
    const view = boardView(items, NOW, {needs_you: 0, in_progress: 0, todo: 0, built: 0, finished_week: 1000, finished_recent: 1000});
    expect(view.finished).toHaveLength(40);
    expect(view.counts.finished).toBe(1000);
    expect(view.summary).toContain('1000 finished this week');
    expect(truncationNote(40, 1000)).toBe('Showing the newest 40 of 1000. The rest is under All tickets.');
    expect(truncationNote(12, 12)).toBe('');
  });
  it('the release history lists the days that closed tickets, newest first, in words', () => {
    expect(historyRows(SUMMARY.closed_per_day).map(r => [r.text, r.words])).toEqual([
      ['Fri 30 Oct', '1 ticket closed'], ['Thu 29 Oct', '3 tickets closed']]);
    expect(historyRows([])).toEqual([]);
  });
  it('the full list filters by state, owner, priority, severity and search', () => {
    const view = boardView(SUMMARY.items, NOW);
    const all = {owner: 'All', category: 'Tasks', stage: 'All', area: 'All', goal: 'All', priority: 'All', severity: 'All', query: ''};
    expect(listRows(view.rows, {...all, owner: 'User'}).map(r => r.id)).toEqual(['T-9501']);
    expect(listRows(view.rows, {...all, priority: 'urgent'}).map(r => r.id)).toEqual(['T-9502']);
    expect(listRows(view.rows, {...all, stage: 'live'}).map(r => r.id)).toEqual(['T-9504']);
    expect(listRows(view.rows, {...all, query: 'footer'}).map(r => r.id)).toEqual(['T-9503']);
  });
});

describe('the Development page', async () => {
  const {default: DevelopmentBoard} = await import('../components/DevelopmentBoard.jsx');
  const html = renderWithQuery(<DevelopmentBoard />);
  it('reads only the summary for its first view, not the full list', () => {
    expect(reads.every(url => url.endsWith('?summary=1'))).toBe(true);
    expect(reads.length).toBeGreaterThan(0);
  });
  it('orders what needs you first, then building, to do, shipped and the release history', () => {
    const order = ['needs-you', 'building', 'todo', 'finished', 'history'].map(id => html.indexOf(`data-panel="${id}"`));
    expect(order.every(i => i >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    expect(html).toContain('250 still to do');
    expect(html).toContain('Thu 29 Oct: 3 tickets closed');
    expect(html).toContain('Tickets closed per day');
  });
  it('the list view reads the full board only when All tickets is open', () => {
    reads.length = 0;
    renderWithQuery(<DevelopmentBoard initialView="list" />);
    expect(reads).toContain('/api/development/board');
  });
});
