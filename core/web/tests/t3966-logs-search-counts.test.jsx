// T-3966: System › Logs, a search narrowed the line list but the count tiles and By service kept the whole window's
// numbers with nothing saying so (the server counts the window before the search). While a search is set the matches
// get their own tile and every whole-window count says it is not filtered. Fixture body, behaviour only.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';

vi.mock('@tanstack/react-query', async (original) => ({...(await original()), useQuery: () => globalThis.__logs3966}));

import LogsPage from '../components/logs/LogsPage';
import {logKpis} from '../components/logs/logs-model.js';

const text = (html) => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const ROW = {id: 'w1', at: '2026-11-17T06:10:00+00:00', kind: 'log', service: 'ideas', level: 'WARNING', owner_level: 'WARN',
  event: 'application_log', message: 'BANKEX quote stale', data: {}};
const body = (q) => ({window: {label: 'last 1h'}, filters: {q}, items: [ROW], matched: 1, pinned: {alerts: [], incidents: []},
  counts: {ideas: {WARN: 234}, web: {WARN: 25}}, services: ['ideas', 'web'], scanned: 9029, truncated: false, not_collected: []});

describe('logs counts and the search', () => {
  it('without a search the tiles are the window, unlabelled', () => {
    const kpis = logKpis(body(null));
    expect(kpis.map((k) => k.id)).not.toContain('matched');
    expect(kpis.find((k) => k.id === 'warnings').label).toBe('Warnings');
  });
  it('with a search: a matches tile, and every whole-window count says it is not filtered', () => {
    const kpis = logKpis(body('bankex'));
    expect(kpis[0]).toMatchObject({id: 'matched', label: 'Search matches', value: '1'});
    for (const k of kpis.slice(1)) {
      expect(k.label).toContain('not filtered');
      expect(k.help).toContain('not filtered by the search');
    }
    expect(kpis.find((k) => k.id === 'warnings').value).toBe('259');
  });
  it('the By service card says not filtered while searching', () => {
    globalThis.__logs3966 = {data: body('bankex'), isLoading: false, isError: false};
    expect(text(render(<LogsPage />))).toContain('not filtered');
    globalThis.__logs3966 = {data: body(null), isLoading: false, isError: false};
    expect(text(render(<LogsPage />))).not.toContain('not filtered');
  });
});
