// T-3477 (owner 13 Nov 2026: "i want entire day log to stay so i can check them as and when i am free"): System › Logs ›
// Whole day. Before there was no way back to a container's lines once a deploy, hotfix or the night rest recreated it.
// Pinned here: the read's query (only what is set; the newest page refreshes, an older page does not), the day / service /
// hour choices in words, the lines with the newest last, "Older lines" paging, the empty and failed states, and the card
// on the Logs page. Fixture bodies of GET /api/ideas/operations/logs/day (core/ideas/tests/test_t3477_day_logs_read.py
// pins the server side); behaviour only, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';

const seen = {options: []};
vi.mock('@tanstack/react-query', async (original) => ({...(await original()), useQuery: (options) => {
  seen.options.push(options);
  return String(options.queryKey?.[1] || '').endsWith('/logs/day') ? (globalThis.__day || {data: undefined, isLoading: true})
    : (globalThis.__logs || {data: undefined, isLoading: true});
}}));

import DayLog from '../components/logs/DayLog';
import LogsPage from '../components/logs/LogsPage';
import {DAY_LOG_PATH, useDayLog} from '../hooks/useDayLog';
import {dayLogQueryString, dayWord, hourWord, sizeWord} from '../components/logs/logs-model.js';

const text = (html) => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const DAY = {generated_at: '2026-11-13T17:30:00+00:00', today: '2026-11-13', available: true,
  days: ['2026-11-13', '2026-11-12'], day: '2026-11-13', services: ['ideas', 'jobs', 'market-data'], service: 'jobs',
  hours: [{hour: '21', bytes: 2048}, {hour: '22', bytes: 3 * 1024 * 1024}], hour: '22',
  lines: ['22:40:00.000 192/224 RELIANCE: 40 trades', '22:41:00.000 193/224 SRF: 51 trades'], before: 1234, q: null, limit: 500};

describe('the read (hooks/useDayLog)', () => {
  it('asks only for what is set; the newest page refreshes every 30 s, an older page never', () => {
    expect(dayLogQueryString({service: 'jobs', hour: '22', q: ' SRF '})).toBe('service=jobs&hour=22&q=SRF&limit=500');
    expect(dayLogQueryString({day: '2026-11-12', before: 1234})).toBe('day=2026-11-12&before=1234&limit=500');
    seen.options = [];
    useDayLog({service: 'jobs'});
    useDayLog({service: 'jobs', before: 1234});
    expect(seen.options[0].queryKey).toEqual(['orchestrator', DAY_LOG_PATH, 'service=jobs&limit=500']);
    expect(DAY_LOG_PATH).toBe('/api/ideas/operations/logs/day');
    expect(seen.options[0].refetchInterval).toBe(30000);
    expect(seen.options[1].refetchInterval).toBe(false);
  });
  it('names days, hours and sizes in words', () => {
    expect(dayWord('2026-11-13', '2026-11-13')).toBe('Today');
    expect(dayWord('2026-11-12', '2026-11-13')).toBe('12 Nov');
    expect(hourWord('22')).toBe('22:00-23:00');
    expect(hourWord('23')).toBe('23:00-00:00');
    expect(sizeWord(2048)).toBe('2 KB');
    expect(sizeWord(300)).toBe('under 1 KB');   // a quiet hour was shown as '1 KB'
    expect(sizeWord(0)).toBe('empty');
    expect(sizeWord(3 * 1024 * 1024)).toBe('3.0 MB');
  });
});

describe('the Whole day card', () => {
  it('shows the chosen day, service and hour in words and the lines with the newest last, and pages back', () => {
    globalThis.__day = {data: DAY, isLoading: false, isError: false};
    const html = render(<DayLog />);
    const words = text(html);
    expect(words).toContain('Today');
    expect(words).toContain('Jobs');
    expect(words).toContain('Market data');
    expect(words).toContain('22:00-23:00 · 3.0 MB');
    // UI refinement L4: plain sentences first (the raw lines behind "Raw lines"), newest last
    const shown = html.slice(html.indexOf('data-testid="day-log-plain"'));
    expect(shown.indexOf('192 of 224 RELIANCE')).toBeLessThan(shown.indexOf('193 of 224 SRF'));
    expect(html).toContain('data-testid="day-log-raw"');
    expect(html).toContain('data-testid="day-log-older"');
    globalThis.__day = {data: {...DAY, before: null}, isLoading: false, isError: false};
    expect(text(render(<DayLog />))).toContain('The start of this hour.');
    globalThis.__day = undefined;
  });
  it('says when there is no copy yet, when the read failed, and when it is reading', () => {
    globalThis.__day = {data: {...DAY, available: false, days: [], lines: []}, isLoading: false};
    expect(render(<DayLog />)).toContain('data-testid="day-log-empty"');
    globalThis.__day = {data: undefined, isLoading: false, isError: true, error: new Error('HTTP 403')};
    expect(text(render(<DayLog />))).toContain('Not read: HTTP 403');
    globalThis.__day = {data: undefined, isLoading: true};
    expect(render(<DayLog />)).toContain('data-testid="day-log-loading"');
    globalThis.__day = undefined;
  });
  it('sits on the Logs page', () => {
    globalThis.__logs = {data: {items: [], matched: 0, pinned: {}, counts: {}, services: [], scanned: 0, not_collected: []},
      isLoading: false, isError: false};
    globalThis.__day = {data: DAY, isLoading: false, isError: false};
    const html = render(<LogsPage />);
    expect(text(html)).toContain('Whole day');
    expect(html).toContain('data-testid="day-log-plain"');
    globalThis.__logs = undefined;
    globalThis.__day = undefined;
  });
});
