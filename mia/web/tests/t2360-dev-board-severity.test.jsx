// T-2360 (owner 30 Oct 2026: "tickets should be priorities and assigned severity"): the Development board shows a
// ticket's severity (its impact, read by the server from the title marker "P2 · S2 · ...") as a chip next to the
// priority word, only when set, and the All tickets list filters by it. SIMULATED rows, fixed clock; behaviour only.
// Fails on the old page: no severity chip, no Severity filter, the "S2 ·" marker left in the shown title.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {boardView, listRows, NO_SEVERITY, plainTitle, severityOptions} from '../lib/dev-board-view.js';

const NOW = Date.parse('2026-10-30T06:00:00+05:30');
const row = (id, title, severity, extra = {}) => ({id, state: 'TODO', title, category: 'TASK', owner: 'Claude', reviewer: 'Codex',
  reported_status: 'TODO', scope: '', section: 'SIMULATED board', dates: {created: '2026-10-29'},
  severity, severity_word: {S1: 'trading data, money or safety', S2: 'page or feature broken', S3: 'slow, cosmetic or tooling'}[severity] || null,
  ...extra});
const ITEMS = [
  row('T-9401', 'P1 · S1 · Desk shows a stale quote as live', 'S1'),
  row('T-9402', 'P2 · S3 · Footer words', 'S3'),
  row('T-9403', 'P2 · Charts wait for the cache', null),
  row('T-9404', 'P0 · S2 · Trades page does not open', 'S2'),
];
const ALL = {owner: 'All', category: 'Tasks', stage: 'All', area: 'All', goal: 'All', priority: 'All', severity: 'All', query: ''};

vi.mock('../components/ui/use-now', async (orig) => ({...(await orig()), useAgeNow: () => NOW}));
vi.mock('@/lib/use-live-query', () => ({useLiveQuery: ({url, enabled = true}) => ({
  data: enabled && url.startsWith('/api/development/board') && !url.includes('ticket=') ? {items: ITEMS, source: 'SIMULATED board', updated_at: '2026-10-30T00:00:00Z'} : undefined,
  isFetching: false, updatedAt: NOW, error: null, refetch: () => {}})}));

describe('severity in the board view', () => {
  const view = boardView(ITEMS, NOW);
  const byId = Object.fromEntries(view.rows.map(r => [r.id, r]));
  it('each row carries the server severity in words; a ticket without one says so', () => {
    expect(byId['T-9401']).toMatchObject({severity: 'S1', severityWord: 'trading data, money or safety', priorityWord: 'high'});
    expect(byId['T-9403']).toMatchObject({severity: null, severityWord: NO_SEVERITY});
    expect(plainTitle('P2 · S3 · Footer words')).toBe('Footer words');
  });
  it('the filter keeps only the chosen severity; its choices come from the rows, S1 first, not set last', () => {
    expect(severityOptions(view.rows)).toEqual(['trading data, money or safety', 'page or feature broken', 'slow, cosmetic or tooling', NO_SEVERITY]);
    expect(listRows(view.rows, {...ALL, severity: 'page or feature broken'}).map(r => r.id)).toEqual(['T-9404']);
    expect(listRows(view.rows, {...ALL, severity: NO_SEVERITY}).map(r => r.id)).toEqual(['T-9403']);
    expect(listRows(view.rows, ALL)).toHaveLength(4);
  });
});

describe('the Development page', async () => {
  const {default: DevelopmentBoard} = await import('../components/DevelopmentBoard.jsx');
  it('shows a severity chip beside the priority word only when the ticket has one', () => {
    const html = renderWithQuery(<DevelopmentBoard />);
    expect(html).toMatch(/data-ticket="T-9401"[\s\S]*?data-priority="high"[\s\S]*?data-severity="S1"[^>]*>trading data, money or safety</);
    expect(html).not.toMatch(/data-ticket="T-9403"(?:(?!data-ticket=)[\s\S])*data-severity=/);
    expect(html).not.toMatch(/>S[1-3] ·/);
  });
  it('the All tickets list has a Severity filter with the board\'s words', () => {
    const html = renderWithQuery(<DevelopmentBoard initialView="list" />);
    expect(html).toMatch(/Severity <select[\s\S]*?<option value="All"[^>]*>All<\/option><option[^>]*>trading data, money or safety<\/option>/);
    expect(html).toContain(`>${NO_SEVERITY}</option>`);
  });
});
